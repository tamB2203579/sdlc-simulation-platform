"""Raw-text cleaning.

Borrows CatRAG's idea of stripping junk characters and normalizing text, but
preserves case and punctuation (the cleaned text feeds an LLM/ontology stage,
not a bag-of-words embedder, so meaning and structure must survive).
"""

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
    """Remove Unicode control/format characters, keeping newlines and tabs.

    Uses the Unicode category so it is language-agnostic (Vietnamese and other
    scripts are preserved); only genuine non-text 'junk' is dropped.
    """
    return "".join(
        ch
        for ch in text
        if ch in ("\n", "\t") or not unicodedata.category(ch).startswith("C")
    )


def clean_text(text: str) -> str:
    """Normalize and de-noise raw extracted text.

    Steps: Unicode NFC normalization → unify newlines → strip control chars →
    join hyphenated line-wraps → collapse whitespace. Idempotent.
    """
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
