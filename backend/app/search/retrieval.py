from __future__ import annotations

import re
from dataclasses import replace
from typing import Iterable

from ..models import Candidate

_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")
_TATWEEL_RE = re.compile(r"\u0640+")
_NON_WORD_RE = re.compile(r"[^\w\s]+", flags=re.UNICODE)
_SPACES_RE = re.compile(r"\s+")
_AR_STOPWORDS = {"في", "من", "الى", "إلى", "على", "عن", "مع", "او", "أو", "و", "ثم", "هذا", "هذه", "ذلك", "تلك"}


def _normalize_text(text: str | None) -> str:
    if not text:
        return ""
    s = text.lower()
    s = _DIACRITICS_RE.sub("", s)
    s = _TATWEEL_RE.sub("", s)
    s = re.sub(r"[إأآاٱ]", "ا", s)
    s = s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    s = _NON_WORD_RE.sub(" ", s)
    s = _SPACES_RE.sub(" ", s).strip()
    return s


def _candidate_title(candidate: Candidate) -> str:
    opp = candidate.opportunity
    title_val = opp.value("title") if hasattr(opp, "value") else None
    if isinstance(title_val, str) and title_val.strip():
        return title_val
    return getattr(opp, "title", None) or getattr(opp, "summary", None) or ""


def _candidate_body(candidate: Candidate) -> str:
    opp = candidate.opportunity
    parts: list[str] = []
    for ann in getattr(opp, "announcements", None) or []:
        raw_text = getattr(ann, "raw_text", None)
        if isinstance(raw_text, str) and raw_text.strip():
            parts.append(raw_text)
    facts = getattr(opp, "facts", None)
    if isinstance(facts, dict):
        for k, v in facts.items():
            if k == "title":
                continue
            val = getattr(v, "value", v)
            if isinstance(val, str) and val.strip():
                parts.append(val)
    return " ".join(parts)


def _meaningful_tokens(norm_text: str) -> list[str]:
    tokens = []
    for tok in norm_text.split():
        if tok in _AR_STOPWORDS:
            continue
        if tok.isascii() or len(tok) >= 2:
            tokens.append(tok)
    return tokens


def _token_matches_word(tok: str, word: str) -> bool:
    if tok == word:
        return True
    if tok.isascii() or word.isascii():
        return False
    if len(tok) >= 3 and len(word) >= 3:
        return tok in word or word in tok
    return False


def _score_candidate(query_norm: str, query_tokens: list[str], candidate: Candidate) -> float:
    if not query_norm or not query_tokens:
        return 0.0

    title_norm = _normalize_text(_candidate_title(candidate))
    body_norm = _normalize_text(_candidate_body(candidate))

    if not title_norm and not body_norm:
        return 0.0

    score = 0.0

    if title_norm == query_norm:
        score += 100.0
    elif len(query_norm) >= 2 and query_norm in title_norm:
        score += 60.0 + (len(query_norm) / max(len(title_norm), 1)) * 20.0

    title_words = title_norm.split()
    body_words = body_norm.split()

    matched_title = sum(
        1 for tok in query_tokens if any(_token_matches_word(tok, w) for w in title_words)
    )
    matched_body = sum(
        1 for tok in query_tokens if any(_token_matches_word(tok, w) for w in body_words)
    )

    if matched_title == len(query_tokens):
        score += 35.0
    elif matched_title > 0:
        score += (matched_title / len(query_tokens)) * 20.0

    if matched_title == 0 and not (len(query_norm) >= 2 and query_norm in title_norm):
        if len(query_norm) >= 2 and query_norm in body_norm:
            score += 15.0
        elif matched_body == len(query_tokens) and len(query_tokens) > 1:
            score += 10.0

    return round(score, 4)


def search(query: str, candidates: Iterable[Candidate], top_k: int = 10) -> list[Candidate]:
    cand_list = list(candidates)
    if not cand_list or top_k <= 0:
        return []

    query_norm = _normalize_text(query)
    if not query_norm:
        return []

    query_tokens = _meaningful_tokens(query_norm)
    if not query_tokens:
        return []

    scored: list[tuple[float, int, Candidate]] = []
    for idx, cand in enumerate(cand_list):
        sc = _score_candidate(query_norm, query_tokens, cand)
        if sc > 0.0:
            scored.append((sc, idx, replace(cand, score=sc)))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored[:top_k]]
