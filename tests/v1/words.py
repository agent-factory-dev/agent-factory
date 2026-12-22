"""What the factory says to people while the v1 tests run: the fake GitHub hands over every comment, the fake Discords every message.
At the end of each World (tests/v1/stubs.py) none of them may hold a word of the code's own. FACTORY_SAID=<file> also writes them there."""

import json
import os
import re

JARGON = re.compile(r"\b(ticks?|loop|let go of|passed the Ready gate|lease|run id|stage)\b", re.IGNORECASE)
_HIDDEN = re.compile(r"<!--.*?-->", re.DOTALL)
_said = []


def heard(where, text):
    text = _HIDDEN.sub("", text).strip()
    _said.append(text)
    if os.environ.get("FACTORY_SAID"):
        with open(os.environ["FACTORY_SAID"], "a", encoding="utf-8") as f:
            f.write(json.dumps([where, text]) + "\n")


def forget():
    _said.clear()


def jargon():
    """[(word, text)] of what was said since `forget`."""
    return [(m[0], text) for text in _said if (m := JARGON.search(text))]
