"""A fake model and a tiny dataset shared by the tests. Nothing here is a real Gemini response."""

import re
import zlib

from doc_impact.data import Question
from doc_impact.llm import DIMENSIONS

RETURNS = "# Returns\n\n## Return window\nReturn items within {} days.\n\n## Label\nThe label is free.\n"
GIFTS = "# Gifts\n\n## Returning a gift\nReturn a gift within 30 days.\n"
QUESTIONS = [
    Question("q1", "Return items how many days?", (r"\b30\b",)),
    Question("q2", "Return a gift how many days?", (r"\b30\b",)),
    Question("q3", "Is the label free?", ("free",)),
]


class FakeGemini:
    """Embeds by counting words, answers with the first section, flags any section that says '30 days'."""

    def __init__(self):
        self.prompts = []

    def embed(self, text):
        vector = [0.001] * DIMENSIONS
        for word in re.findall(r"[a-z]+", text.split(":", 2)[-1].lower()):
            vector[zlib.crc32(word.encode()) % DIMENSIONS] += 1
        return vector

    def generate(self, prompt, schema):
        self.prompts.append(prompt)
        if schema is None:
            return re.search(r"Information:\n\[.*?\]\n(.*)", prompt).group(1)
        if schema.__name__ == "Contradictions":
            sections = re.findall(r"^(\d+)\. \[.*?\]\n(.*)", prompt, re.MULTILINE)
            found = [{"section": int(n), "quote": t, "reason": "old window"} for n, t in sections if "30 days" in t]
            return schema(outdated=found if "14" in prompt else []).model_dump_json()
        stale = "30" in prompt.split("It answered:")[1]
        return schema(replaced_fact="", facts_in_answer=[], repeats_outdated_information=stale).model_dump_json()
