# Design notes

Why the project works the way it does. For what it does and how to run it, see the [README](../README.md).

## The problem

A document change can damage a RAG chatbot in two ways:

1. **Broken.** A question now retrieves different text and its answer no longer matches the test.
2. **Stale.** A question retrieves a second document that nobody updated. The answer does not change and its test still passes, but it is now false.

A regression run finds the first kind only. Finding the second means starting from the change, not from the test results.

## Decisions

**Compare contexts before calling the model.** The prompt depends only on the question and the retrieved text. If both versions of the documents give a question the same context, there is nothing to run again.

**Check answers with code.** Each question lists regular expressions for the facts its answer must contain. This is cheaper and easier to audit than a second model acting as judge. The model is used only where meaning matters: contradictions and stale answers.

**Name the fact before the verdict.** The first stale check asked for a yes or no and raised a false alarm on Gold members, who keep a 60-day window. It now has to write the replaced value and the values in the answer before deciding.

**Keep document fixes and test updates apart.** Making a test pass by editing the test is the easiest way to hide a problem. The two are listed separately and can be approved separately.

**Never fit a test to the chatbot.** New expected answers come from the documentation. If the chatbot does not match one, the mismatch is reported and not retried.

**Use plain data in the graph state.** A review can be approved by another process, so checkpoints hold only dictionaries and lists.

**Name branches after their content.** Retrying an approval updates the same pull request, and a different approval cannot mix with it. Publishing stops if a file changed on the main branch after the analysis.

**Record every model response.** Recordings make the demo, the tests and the metrics reproducible without a key. They are JSON so that they can be versioned.

**Default to numpy.** With about 80 sections, a matrix product is enough. pgvector sits behind the same interface for larger collections.

## How it was measured

- Impact labels were committed before the first run on each set of changes.
- Prompts were tuned on 5 changes. The other 10 were run once, with the prompts frozen.
- The baseline reruns all 100 questions and reports the ones that fail.
- There is one run per change, because of the free tier's request limit. Model output varies, so another run could differ.

## Next steps

- Repeat the measurement several times and report the variation.
- Try it on real documents, which are longer and less tidy.
- Support deleting a whole document.
- Add authentication to the API and deploy it.
