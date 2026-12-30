# doc-impact-agent

**Change a document and see which chatbot answers you just broke. Then approve the fix.**

[![Tests](https://github.com/rubenmt15/doc-impact-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/rubenmt15/doc-impact-agent/actions/workflows/tests.yml) ![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB) ![LangGraph](https://img.shields.io/badge/LangGraph-1.3-1C3C3C) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

![Demo: a change to the return policy breaks five answers, and after approving the fix they all pass](docs/demo.svg)

RAG chatbots answer from your documents. Edit one, and some answers break. Others go wrong silently, because a second document still says the old thing. This tool finds both, proposes the fixes, checks them and waits for a person before publishing.

| | doc-impact | Rerun every test |
|---|---|---|
| Affected answers found | **29 of 29** | 12 of 29 |
| Model calls per change | **12** | 100 |

<sub>15 changes to 20 invented documents, 100 questions, one run each. [Full results, including what went wrong](#results).</sub>

**Contents:** [The problem](#the-problem) · [Quick start](#quick-start) · [Use your own documents](#use-your-own-documents) · [How it works](#how-it-works) · [Results](#results) · [Limits](#limits)

## The problem

A shop cuts its return window from 30 to 14 days and updates `returns.md`. Two things happen to its chatbot:

- **BROKEN**: some questions read the new text, and their answers no longer pass their tests.
- **STALE**: other questions read `gifts.md`, which nobody updated. The chatbot still says "30 days" and the test still passes, but the answer is now false.

Rerunning your tests shows the first kind. It cannot show the second.

## Quick start

```bash
git clone https://github.com/rubenmt15/doc-impact-agent.git
cd doc-impact-agent
```

No API key needed: every model response behind the demo is recorded in the repository.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

```bash
doc-impact --offline check data/changes/returns-14-days   # what did this change break?
doc-impact --offline fix data/changes/returns-14-days     # propose fixes, then stop
doc-impact --offline approve returns-14-days              # write the approved files to out/
```

`approve --docs-only` accepts the document fixes without touching the tests, and `reject` discards everything. Your original documents are never modified.

<details>
<summary>Full output of <code>check</code></summary>

```text
$ doc-impact check data/changes/returns-14-days
returns.md#Return window
  - You can return most items within 30 days of delivery. Returns sent after that date are not accepted.
  + You can return most items within 14 days of delivery. Returns sent after that date are not accepted.

OUTDATED DOCUMENT  gifts.md#Returning a gift: "Gift recipients can return a gift within 30 days of delivery."
OUTDATED DOCUMENT  stores.md#Returning online orders in store: "Bring the item and your order number to any store within 30 days of delivery."
OUTDATED DOCUMENT  loyalty.md#Extended returns for Gold: "Gold members can return items within 60 days of delivery, instead of the usual 30 days."

STALE            q01  How many days do I have to return something I bought online?
                 -> You can return most items within 14 days of delivery, or within 30 days if you bring an online order to a store.  (from stores.md)
BROKEN           q05  My sofa was delivered three weeks ago and I changed my mind. Can I still return it?
                 -> No. You can only return most items within 14 days of delivery.
STALE            q10  I received a gift I don't like. How long do I have to return it?
                 -> Gift recipients can return a gift within 30 days of delivery.  (from gifts.md)
STALE            q28  How long do I have to return an online order at a store?
                 -> Yes, you have 30 days from delivery to return an online order at any store.  (from stores.md)
STALE            q31  Can I still return an unused lamp 20 days after delivery?
                 -> Yes, you can return it to any store within 30 days of delivery if you bring the item and your order number.  (from stores.md)
OK               10 checked and fine, 85 not affected

Model calls: 30 (rerunning every test: 100)
```

</details>

<details>
<summary>Output of <code>fix</code> and <code>approve</code></summary>

```text
$ doc-impact fix data/changes/returns-14-days
**gifts.md#Returning a gift** (It mentions the old 30-day return window instead of the new 14-day limit.)
- Before: Gift recipients can return a gift within 30 days of delivery. They receive store credit.
- After: Gift recipients can return a gift within 14 days of delivery. They receive store credit.
**stores.md#Returning online orders in store** (It references the outdated 30-day delivery return window.)
- Before: Bring the item and your order number to any store within 30 days of delivery.
- After: Bring the item and your order number to any store within 14 days of delivery.
- **q01** How many days do I have to return something I bought online? `['\\b30\\b']` -> `['\\b14\\b']` (The standard return window was updated from 3...
- **q05** My sofa was delivered three weeks ago and I changed my mind. Can I still return it? `['^yes\\b']` -> `['^no\\b']` (The standard return windo...
(shortened)

$ doc-impact approve returns-14-days
OK               q01
OK               q05
OK               q10
OK               q28
OK               q31

Published: out/returns-14-days
```

</details>

## Use your own documents

1. Copy `.env.example` to `.env` and add a [Gemini API key](https://aistudio.google.com/apikey). The free tier works; the client waits when it reaches the limit of 15 requests per minute.
2. Create a folder with your documents and questions:

   ```text
   my-data/
     docs/returns.md        a title, then ## sections with different names
     questions.json         [{"id": "q01", "question": "...", "expected": ["\\b30\\b"]}]
   my-change/
     returns.md             the new version of the document
   ```

   `expected` holds regular expressions that must all match the answer.
3. Run `doc-impact --data my-data check my-change`. The exit code is 1 if any answer is affected, so it can block a merge.

## How it works

```mermaid
flowchart LR
  subgraph Detect
    A[read_diff] --> B[find_changed_contexts]
    A --> C[find_contradictions]
    B --> D[select_questions]
    C --> D
    D -->|one per question| E[check_question]
    E --> F[report]
  end
  subgraph Fix
    G[propose_doc_fixes] --> H[propose_test_updates]
    H --> I[verify]
    I -->|outdated documents, max 3 rounds| G
    I --> J{{approve: a person decides}}
    J --> K[publish]
  end
  F --> G
```

- **Changed contexts.** Each question is searched against the old and the new documents. If it retrieves the same text, its prompt is identical and it is not run again. This needs embeddings but no model calls.
- **Contradictions.** Sections close in meaning to the edited one go to the model, which says which of them still state the replaced fact.
- **Parallel checks.** LangGraph's `Send` starts one check per affected question, and a reducer merges the results.
- **Loop.** After proposing fixes, the graph answers the questions again and looks for leftover contradictions. It retries the document fixes up to three times, then shows what it could not solve.
- **Approval.** `interrupt` stops the graph and a SQLite checkpoint keeps its state, so another process can approve it later.

Two rules keep the loop honest:

1. A document fix and a change to an expected answer are separate proposals. `approve --docs-only` accepts the first without the second.
2. A new expected answer is written from the documentation. The model does not see the chatbot's answer, and a mismatch is shown to the person instead of being retried, so a wrong answer cannot approve itself.

### Project layout

```text
src/doc_impact/
  graph.py       detection workflow
  fix.py         fix, verify and approval workflow
  rag.py         the chatbot under test
  llm.py         Gemini client, recordings and quota handling
  evaluate.py    metrics
  cli.py, api.py, github.py, pgvector.py, trace.py
data/            documents, questions and labelled changes
recordings/      recorded model responses
results/         raw measurements
```

The reasons behind the design are in [docs/design.md](docs/design.md).

## Results

Measured with `gemini-3.5-flash-lite` on 20 invented documents, 100 questions and 15 labelled changes (29 affected answers). One run per change.

**Finding the affected answers**

| | doc-impact | Rerun every test |
|---|---|---|
| Affected answers found | **29/29** | 12/29 |
| False alarms | 0 | 0 |
| Model calls per change | **12.1** | 100 |

Prompts were tuned on 5 of the changes. On the other 10, labelled and committed before they were run, the tool found 16/16 and the baseline 6/16.

**Proposing the fixes**

| | Result |
|---|---|
| Affected answers that pass again after approval | 27/29 |
| Correct document fixes | 11/12 |

What went wrong:

- **One wrong document fix.** When the stores closed on Sundays, the tool also wanted to close the online chat on Sundays. This is what the approval step is for.
- **Two answers stayed red** (q25 and q58). The tool listed both as "Not solved".
- **First version:** it raised a false alarm on a question about Gold members, who keep their own 60-day window. That run is in [results/phase1-v1.json](results/phase1-v1.json).
- **The retry loop was never needed** on these changes. Only the tests with a fake model exercise it.

Perfect detection on a small, clean dataset is not a promise about yours: see [Limits](#limits). Raw data: [results/phase3.json](results/phase3.json) and [every proposed fix](results/phase3-fixes.md).

To recompute the table: `doc-impact --offline eval`. To run the tests: `pytest`.

## Integrations

| What | How | Status |
|---|---|---|
| HTTP API | `uvicorn --factory doc_impact.api:from_environment`, then open `/docs` | Tested. It has no authentication, so keep it on localhost |
| Pull request | `doc-impact approve NAME --github OWNER/REPO` with `GITHUB_TOKEN` in `.env` | Tested against a simulated GitHub only |
| Trace | `doc-impact check CHANGE --trace trace.jsonl` | Tested. One line per graph node and model call |
| pgvector | Set `DOC_IMPACT_DATABASE_URL` | Tested in CI |
| Docker | `docker compose up` starts the API and Postgres on `localhost:8000` | Tested in CI with recorded answers |
| Pull request check | [Workflow](.github/workflows/doc-impact.yml) that reviews each document change. It needs a `GEMINI_API_KEY` secret | Not run yet |

## Limits

- The company and its documents are invented, short and clean. The documents, questions and labels were prepared together, which makes the dataset friendlier than a real one.
- There is one run per change, and model output varies.
- An answer that gives both the old and the new number can pass its test. The stale check is there to catch it.
- The tool only covers the questions you give it.
- It compares each edited section with the 8 closest ones. A contradiction further away is missed.

## Related work

[RECTIFY](https://arxiv.org/abs/2609.16764) diagnoses and repairs RAG cases that have already been evaluated, with editable repairs that people approve. [STACKFEED](https://arxiv.org/abs/2410.10584) edits a knowledge base from expert feedback. This project starts earlier, from the document change itself.

## License

[MIT](LICENSE)
