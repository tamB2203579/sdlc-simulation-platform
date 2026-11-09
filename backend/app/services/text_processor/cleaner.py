"""Raw-text cleaning that keeps case and punctuation, since the text feeds an LLM stage."""

import re
import unicodedata

# Collapse runs of spaces/tabs.
_SPACES_RE = re.compile(r"[ \t ]+")
# Collapse 3+ blank lines to a single blank line.
_BLANK_LINES_RE = re.compile(r"\n{3,}")
# Trim surrounding spaces on each line.
_LINE_EDGES_RE = re.compile(r"[ \t]*\n[ \t]*")
# A word split across a line break by a hyphen: "require-\nment" -> "requirement".
_HYPHEN_WRAP_RE = re.compile(r"(\w)-\n(\w)")


def _strip_control_chars(text: str) -> str:
    """Remove Unicode control/format characters by category, keeping newlines and tabs."""
    return "".join(
        ch
        for ch in text
        if ch in ("\n", "\t") or not unicodedata.category(ch).startswith("C")
    )


def clean_text(text: str) -> str:
    """Normalize raw text: NFC, unify newlines, strip control chars, join hyphenated wraps, collapse whitespace. Idempotent."""
    if not text:
        return ""

    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _strip_control_chars(text)
    text = _HYPHEN_WRAP_RE.sub(r"\1\2", text)
    text = _SPACES_RE.sub(" ", text)
    text = _LINE_EDGES_RE.sub("\n", text)
    text = _BLANK_LINES_RE.sub("\n\n", text)
    return text.strip()
