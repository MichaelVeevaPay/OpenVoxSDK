"""Smart text chunking for long-form synthesis.

Ported verbatim from OpenVox's bundled backend.py (`smart_chunk_text`,
lines 34-102 of /Applications/OpenVox.app/Contents/Resources/backend.py).
The behavior is matched to the native app so the SDK doesn't surprise
the user with different pacing when a long reply is chunked server-side.
"""

from __future__ import annotations

import re

from .constants import DEFAULT_MAX_WORDS_PER_CHUNK

_CJK_RE = re.compile(r"[一-鿿぀-ゟ゠-ヿ가-힯]")

# Sentence boundaries: Latin ".!?", CJK "。！？", Devanagari "।", Arabic "؟".
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？।؟])\s*|\n+")

# Within-sentence splits used when a single sentence exceeds max_words.
_SUB_SPLIT_RE = re.compile(r"[,;،、；،]\s*")


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def smart_chunk_text(text: str, max_words: int = DEFAULT_MAX_WORDS_PER_CHUNK) -> list[str]:
    """Split *text* into chunks of at most *max_words* (CJK = characters).

    The algorithm accumulates sentences, splitting when adding the next
    sentence would exceed the cap. Single sentences longer than the cap
    are further split on commas/semicolons.

    Returns a list of chunk strings — never empty for non-empty input.
    """
    if not text or not text.strip():
        return []

    is_cjk = _has_cjk(text)
    sentences = _SENTENCE_SPLIT_RE.split(text)

    chunks: list[str] = []
    current_chunk: list[str] = []
    current_count = 0

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue

        if is_cjk:
            sentence_count = len(re.sub(r"\s+", "", sentence))
        else:
            sentence_count = len(sentence.split())

        if current_count + sentence_count > max_words:
            if current_chunk:
                _flush(current_chunk, chunks, is_cjk)
                current_chunk = []
                current_count = 0

            if sentence_count > max_words:
                sub_parts = _SUB_SPLIT_RE.split(sentence)
                for part in sub_parts:
                    part = part.strip()
                    if not part:
                        continue

                    if is_cjk:
                        part_count = len(re.sub(r"\s+", "", part))
                    else:
                        part_count = len(part.split())

                    if current_count + part_count > max_words and current_chunk:
                        _flush(current_chunk, chunks, is_cjk)
                        current_chunk = [part]
                        current_count = part_count
                    else:
                        current_chunk.append(part)
                        current_count += part_count
            else:
                current_chunk.append(sentence)
                current_count += sentence_count
        else:
            current_chunk.append(sentence)
            current_count += sentence_count

    if current_chunk:
        _flush(current_chunk, chunks, is_cjk)

    return chunks


def _flush(buf: list[str], out: list[str], is_cjk: bool) -> None:
    out.append(" ".join(buf) if not is_cjk else "".join(buf))