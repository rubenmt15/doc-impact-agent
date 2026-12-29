import argparse
import json
import sys
from pathlib import Path

from .data import load_chunks, load_questions
from .evaluate import evaluate_change, markdown_table, rerun_all
from .graph import analyse
from .llm import LLM, Gemini

COLOURS = {"BROKEN": "31", "STALE": "33", "OK": "32", "ALREADY FAILING": "90"}


def paint(status: str) -> str:
    text = f"{status:<16}"
    return f"\033[{COLOURS[status]}m{text}\033[0m" if sys.stdout.isatty() else text


def check(args, make_llm) -> int:
    change = Path(args.change)
    if not list(change.glob("*.md")):
        sys.exit(f"No .md files in {change}")
    questions = load_questions(args.data / "questions.json")
    state = analyse(load_chunks(args.data / "docs"), load_chunks(args.data / "docs", change), questions, make_llm(0))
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
    return int(any(r["status"] in ("BROKEN", "STALE") for r in state["results"]))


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
            missed = sorted(row["expected"].keys() - row["tool"].keys())
            extra = sorted(row["tool"].keys() - row["expected"].keys())
            print(f"  {change.name:<18} found {sorted(row['tool'])}  missed {missed}  false alarms {extra}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, indent=2) + "\n", "utf-8")
    print("\n" + markdown_table(rows))
    return 0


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
    p.set_defaults(run=check)
    p = commands.add_parser("eval", help="measure the tool on every labelled change")
    p.add_argument("--trials", type=int, default=1, help="independent repetitions")
    p.add_argument("--output", type=Path, default=Path("results/phase1.json"))
    p.set_defaults(run=evaluate)
    args = parser.parse_args(argv)

    def make_llm(trial: int) -> LLM:
        backend = None if args.offline else lambda: Gemini(Path(".env"), args.rpm)
        return LLM(args.recordings, backend, trial)

    return args.run(args, make_llm)


if __name__ == "__main__":
    sys.exit(main())
