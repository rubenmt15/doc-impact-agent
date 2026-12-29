import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import httpx
from dotenv import dotenv_values

from .data import load_chunks, load_docs, load_questions
from .evaluate import evaluate_change, markdown_table, rerun_all
from .graph import analyse
from .llm import LLM, Gemini
from .trace import Trace

COLOURS = {"BROKEN": "31", "STALE": "33", "OK": "32", "ALREADY FAILING": "90"}


def paint(status: str) -> str:
    text = f"{status:<16}"
    return f"\033[{COLOURS[status]}m{text}\033[0m" if sys.stdout.isatty() else text


def check(args, make_llm) -> int:
    change = Path(args.change)
    if not list(change.glob("*.md")):
        sys.exit(f"No .md files in {change}")
    questions = load_questions(args.questions or args.data / "questions.json")
    llm, trace = make_llm(0), Trace()
    llm.on_call = trace.model_call
    old, new = load_chunks(args.data / "docs"), load_chunks(args.data / "docs", change)
    state = analyse(old, new, questions, llm, [trace])
    if args.trace:
        trace.save(args.trace)
    for old, new in state["diff"]:
        print(f"{(new or old).id}\n  - {old.text if old else '(new section)'}\n  + {new.text if new else '(deleted)'}\n")
    for o in state["outdated"]:
        print(f"OUTDATED DOCUMENT  {o['chunk_id']}: \"{o['quote']}\"")
    if state["outdated"]:
        print()
    for r in state["results"]:
        if r["status"] != "OK":
            source = f"  (from {r['source']})" if r["source"] else ""
            print(f"{paint(r['status'])} {r['id']}  {r['question']}\n{'':17}-> {r['answer']}{source}")
    ok = sum(r["status"] == "OK" for r in state["results"])
    print(f"{paint('OK')} {ok} checked and fine, {len(questions) - len(state['results'])} not affected")
    print(f"\nModel calls: {state['llm_calls']} (rerunning every test: {len(questions)})")
    # With updated questions, a test that fails before and after is a wrong update, not an old problem.
    bad = {"BROKEN", "STALE"} | ({"ALREADY FAILING"} if args.questions else set())
    return int(any(r["status"] in bad for r in state["results"]))


def evaluate(args, make_llm) -> int:
    questions = load_questions(args.data / "questions.json")
    rows = []
    for trial in range(args.trials):
        llm = make_llm(trial)
        failing = rerun_all(load_chunks(args.data / "docs"), questions, llm)
        print(f"Trial {trial + 1}: {len(questions) - len(failing)}/{len(questions)} tests pass before any change",
              f"(failing: {', '.join(sorted(failing))})" if failing else "")
        for change in sorted(p for p in (args.data / "changes").iterdir() if p.is_dir()):
            row = evaluate_change(args.data, change, llm, failing)
            rows.append(row | {"failing_before": sorted(failing)})
            missed = sorted(set(row["expected"]) - row["tool"].keys())
            extra = sorted(row["tool"].keys() - set(row["expected"]))
            print(f"  {change.name:<18} found {sorted(row['tool'])}  missed {missed}  false alarms {extra}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, indent=2) + "\n", "utf-8")
    for split in sorted({r["split"] for r in rows}):
        part = [r for r in rows if r["split"] == split]
        print(f"\n{split} ({len({r['change'] for r in part})} changes)\n\n{markdown_table(part)}")
    return 0


def open_fix_graph(args, db, llm):
    from langgraph.checkpoint.sqlite import SqliteSaver

    from .fix import FolderPublisher, build_fix_graph

    publisher = FolderPublisher(args.output)
    if repository := getattr(args, "github", None):
        from .github import GitHubPublisher

        token = dotenv_values(".env").get("GITHUB_TOKEN")
        if not token:
            sys.exit("--github needs a GITHUB_TOKEN in .env")
        publisher = GitHubPublisher(repository, token)
    return build_fix_graph(llm, publisher, SqliteSaver(db))


def connect(args) -> sqlite3.Connection:
    args.checkpoints.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(args.checkpoints, check_same_thread=False)


def fix(args, make_llm) -> int:
    from .fix import start_state

    change = Path(args.change)
    thread = args.thread or change.name
    config = {"configurable": {"thread_id": thread}}
    with closing(connect(args)) as db:
        graph = open_fix_graph(args, db, make_llm(0))
        graph.checkpointer.delete_thread(thread)  # start again if this change was analysed before
        docs = args.data / "docs"
        state = start_state(
            change.name, load_docs(docs), load_docs(docs, change), load_questions(args.data / "questions.json")
        )
        result = graph.invoke(state, config, version="v2")
        for i, status in sorted(result.value["affected"].items()):
            print(f"{paint(status)} {i}")
        print(f"\n{result.interrupts[0].value['summary']}")
        print(f"Checked in {result.value['rounds']} round(s). Nothing has been written yet. Next:")
        print(f"  doc-impact approve {thread}              documents and expected answers")
        print(f"  doc-impact approve {thread} --docs-only  documents only")
        print(f"  doc-impact reject {thread}")
    return 0


def decide(args, make_llm) -> int:
    from .fix import resume

    with closing(connect(args)) as db:
        graph = open_fix_graph(args, db, make_llm(0))
        try:
            final = resume(graph, args.thread, args.decision(args))
        except LookupError as error:
            sys.exit(str(error))
        except (httpx.HTTPError, RuntimeError, OSError) as error:
            sys.exit(f"Approved, but publishing failed: {error}\nRun the same command to try again.")
    if final["decision"] == "reject":
        print("Rejected. Nothing was written.")
        return 0
    for i in sorted(final["affected"]):
        print(f"{paint('BROKEN' if i in final['still_red'] else 'OK')} {i}")
    print(f"\nPublished: {final['published']}")
    return int(bool(final["still_red"]))


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="doc-impact", description="Find the chatbot answers a document change breaks.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--recordings", type=Path, default=Path("recordings/gemini.json"))
    parser.add_argument("--offline", action="store_true", help="use recorded responses only")
    parser.add_argument("--rpm", type=float, default=14, help="maximum requests per minute (free tier: 15)")
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("check", help="analyse one change (exit code 1 if any answer is affected)")
    p.add_argument("change", help="folder with the new version of the documents")
    p.add_argument("--questions", type=Path, help="updated questions, to check a pull request that also edits them")
    p.add_argument("--trace", type=Path, help="write one JSON line per graph node and model call")
    p.set_defaults(run=check)
    p = commands.add_parser("eval", help="measure the tool on every labelled change")
    p.add_argument("--trials", type=int, default=1, help="independent repetitions")
    p.add_argument("--output", type=Path, default=Path("results/phase1.json"))
    p.set_defaults(run=evaluate)
    p = commands.add_parser("fix", help="propose fixes for a change and wait for approval")
    p.add_argument("change")
    p.add_argument("--thread", help="name of this review (default: the change's folder name)")
    p.set_defaults(run=fix)
    approve = commands.add_parser("approve", help="accept the proposed fixes and write them")
    approve.add_argument("--docs-only", action="store_true", help="leave the expected answers as they are")
    approve.add_argument("--github", metavar="OWNER/REPO", help="open a pull request instead of writing files")
    approve.set_defaults(run=decide, decision=lambda a: "docs" if a.docs_only else "all")
    reject = commands.add_parser("reject", help="discard the proposed fixes")
    reject.set_defaults(run=decide, decision=lambda a: "reject")
    for p in (approve, reject):
        p.add_argument("thread")
    for p in (commands.choices["fix"], approve, reject):
        p.add_argument("--checkpoints", type=Path, default=Path(".doc-impact/checkpoints.sqlite"))
        p.add_argument("--output", type=Path, default=Path("out"), help="folder for the approved files")
    args = parser.parse_args(argv)

    def make_llm(trial: int) -> LLM:
        backend = None if args.offline else lambda: Gemini(Path(".env"), args.rpm)
        return LLM(args.recordings, backend, trial)

    return args.run(args, make_llm)


if __name__ == "__main__":
    sys.exit(main())
