"""Detect Vietnamese vs English in meeting/report text and normalize tokens for matching."""

from __future__ import annotations

import re
import unicodedata
from typing import Callable, Iterable, List, Set, TypeVar

T = TypeVar("T")

LANGUAGE_NAMES = {"en": "English", "vi": "Vietnamese (Tiếng Việt)"}

# Deaccented function words. Kept as plain ASCII so they match after strip_diacritics().
EN_STOPWORDS = frozenset(
    """
    a an the and or but of to in on at by for with from into over under about
    is are was were be been being am do does did done have has had will would can could may might
    must should shall not no only any all each every some such than then when while after before
    during within between this that these those it its their they them we you your our us i he she
    who whom which what where how there here also as if so up out more most other
    """.split()
)

VI_STOPWORDS = frozenset(
    """
    va voi cua cho trong khi neu thi mot cac nhung de tu den tren duoi ra vao se phai can duoc boi
    nay nguoi dung khong hien cung nhu lam sau truoc giua tai theo bang ve
    moi chung toi ban anh chi em ho no rat qua cai viec day kia vay
    """.split()
)

# Words too generic to prove that a graph entity names a concept in a statement.
GENERIC_TOKENS = frozenset(
    """
    requirement requirements req yeu cau system systems he thong application app ung dung platform
    nen tang shall must should phai allow allows cho phep provide provides support ho tro user users
    nguoi dung khach hang customer customers feature tinh nang process quy trinh
    service dich vu data du lieu new moi general chung main chinh
    """.split()
)

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_TRAILING_PUNCT = re.compile(r"[\s.…:;,]+$")
_LEADING_SUBJECT = re.compile(
    r"^(?:the\s+(?:system|application|app|platform)"
    r"|hệ\s+thống|he\s+thong|ứng\s+dụng|ung\s+dung|nền\s+tảng|nen\s+tang)\s+"
    r"(?:shall|must|should|will|can|phải|phai|cần|can|sẽ|se)?\s*",
    re.IGNORECASE,
)
# Specifications often open with a label ("Mục đích: …", "Purpose: …") that is not part of the capability name.
_LEADING_LABEL = re.compile(
    r"^(?:mục\s+đích|mục\s+tiêu|purpose|goal|objective|aim)\s*[:：\-]\s*", re.IGNORECASE
)


def strip_diacritics(text: str) -> str:
    """Lowercase ASCII form with Vietnamese/French combining marks removed (đ -> d)."""
    text = (text or "").replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn").lower()


def normalize_text(text: str) -> str:
    """Deaccented, lowercase, camelCase-split text with punctuation collapsed to single spaces."""
    spaced = _CAMEL_BOUNDARY.sub(" ", text or "")
    return " ".join(_NON_ALNUM.sub(" ", strip_diacritics(spaced)).split())


def words(text: str) -> List[str]:
    return normalize_text(text).split()


def content_tokens(text: str, *, drop_generic: bool = True) -> Set[str]:
    """Meaningful tokens (stopwords removed); `drop_generic` also removes words that prove nothing."""
    tokens = {word for word in words(text) if len(word) > 1 and word not in EN_STOPWORDS and word not in VI_STOPWORDS}
    if drop_generic:
        tokens -= GENERIC_TOKENS
    return tokens


def _word_hits(words: Set[str], text: str) -> int:
    """How many query words the text contains, a word matching its plural or longer form (refund ~ refunds)."""
    tokens = content_tokens(text, drop_generic=False)
    return sum(
        1 for w in words
        if any(t == w or (len(w) >= 4 and t.startswith(w)) or (len(t) >= 4 and w.startswith(t)) for t in tokens)
    )


def rank_by_words(query: str, records: List[T], text_of: Callable[[T], str]) -> List[T]:
    """Records sharing any word with the query, most shared words first, original order among equals."""
    # Generic words ("system", "user") still count when they are all the query has.
    words = content_tokens(query) or content_tokens(query, drop_generic=False)
    if not words:
        return list(records)
    scored = [(_word_hits(words, text_of(r)), i, r) for i, r in enumerate(records)]
    return [r for score, _, r in sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1]))]


def _signals(text: str) -> tuple[int, int]:
    """(Vietnamese signal, English signal) for one block of text."""
    raw_words = _WORD.findall((text or "").lower())
    diacritics = 0
    vi_stops = 0
    en_stops = 0
    for word in raw_words:
        plain = strip_diacritics(word)
        if plain != word:
            diacritics += 1
        if plain in VI_STOPWORDS:
            vi_stops += 1
        elif plain in EN_STOPWORDS:
            en_stops += 1
    return 2 * diacritics + vi_stops, en_stops


def detect_language(text: str) -> str:
    """Best-effort `"vi"` or `"en"` for one statement or block; empty text reads as English."""
    raw_words = _WORD.findall((text or "").lower())
    diacritics = sum(1 for word in raw_words if strip_diacritics(word) != word)
    if diacritics >= 2:
        return "vi"
    plain = [strip_diacritics(word) for word in raw_words]
    vi_stops = sum(1 for word in plain if word in VI_STOPWORDS)
    en_stops = sum(1 for word in plain if word in EN_STOPWORDS)
    if diacritics == 1 and vi_stops >= 1 and 2 * diacritics + vi_stops >= en_stops:
        return "vi"
    return "en"


def detect_document_language(primary: str, samples: Iterable[str] = ()) -> str:
    """Document language: the brief dominates, requirement statements break ties."""
    vi_signal, en_signal = _signals(primary)
    vi_signal *= 2
    en_signal *= 2
    for sample in samples:
        sample_vi, sample_en = _signals(sample)
        vi_signal += sample_vi
        en_signal += sample_en
    return "vi" if vi_signal > en_signal else "en"


def project_language(document_text: str, brief: str = "") -> str:
    """The one language of a project's meeting and SRS: the uploaded documents decide, the brief only without them."""
    source = (document_text or "").strip() or (brief or "").strip()
    # Word-share signals, not detect_language: a few Vietnamese names must not flip an English document.
    return detect_document_language(source[:20000]) if source else "en"


def short_title(text: str, max_words: int = 6) -> str:
    """A short heading from a statement: no label, leading subject/modal, or ellipsis."""
    cleaned = " ".join((text or "").split())
    cleaned = _LEADING_LABEL.sub("", cleaned)
    cleaned = _LEADING_SUBJECT.sub("", cleaned)
    cleaned = _TRAILING_PUNCT.sub("", cleaned)
    if not cleaned:
        return ""
    return " ".join(cleaned.split()[:max_words])
