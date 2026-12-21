"""Normalisation that keeps Russian voice/text commands predictable."""

from __future__ import annotations

import re
from collections.abc import Iterable
from difflib import SequenceMatcher

_WHITESPACE = re.compile(r"\s+")
_STRIP = re.compile(r"[^0-9a-zа-яё\s:/.+\-]")
_WAKE_SPLIT = re.compile(r"^[\s,!.?—–-]*")
# Vosk's small Russian model often splits "стим" into "с тим" and "дипсик"
# into "дип сик". These are ASR artifacts, not separate words.
_ASR_SPLIT = re.compile(r"\bс\s+(тим|тем)\b")
_ASR_DIP = re.compile(r"\bдип\s+сик\b")
_ASR_YOUTUBE = re.compile(r"\bю\s*туп\b|\bютуп\b")
_ASR_GOOGLE = re.compile(r"\bгуголь\b|\bгу\s+гель\b")
_ASR_TELEGRAM = re.compile(r"\bтилиграм\b|\bтелеграмм\b")
_ASR_STEAM = re.compile(r"\bстеам\b|\bстиам\b|\bстем\b")


def normalize(text: str) -> str:
    text = (text or "").lower().replace("ё", "е")
    text = text.replace("_", " ")
    text = _STRIP.sub(" ", text)
    text = _WHITESPACE.sub(" ", text).strip()
    text = _ASR_SPLIT.sub(lambda match: "стим" if match.group(1) == "тим" else "стем", text)
    text = _ASR_DIP.sub("дипсик", text)
    text = _ASR_YOUTUBE.sub("ютуб", text)
    text = _ASR_GOOGLE.sub("гугл", text)
    text = _ASR_TELEGRAM.sub("телеграм", text)
    text = _ASR_STEAM.sub("стим", text)
    return text


def contains_wake_word(text: str, wake_words: Iterable[str]) -> bool:
    normalized = f" {normalize(text)} "
    for word in wake_words:
        candidate = normalize(word)
        if candidate and f" {candidate} " in normalized:
            return True
    return False


def strip_wake_word(text: str, wake_words: Iterable[str]) -> tuple[str, bool]:
    """Remove a leading wake word. Returns ``(text_without_wake, was_present)``."""
    normalized = normalize(text)
    for word in sorted((normalize(w) for w in wake_words if w), key=len, reverse=True):
        if not word:
            continue
        match = re.match(rf"^(?:{re.escape(word)})\b[\s,!.?—–-]*", normalized)
        if match:
            return normalized[match.end() :].strip(), True
    # A wake word may be spoken in the middle ("декстор, открой ютуб").
    if contains_wake_word(normalized, wake_words):
        head = re.split(r"\b(?:%s)\b" % "|".join(re.escape(normalize(w)) for w in wake_words if w), normalized, maxsplit=1)
        if len(head) > 1 and head[1].strip():
            return head[1].strip(" ,.!?—-"), True
        return "", True
    return normalized, False


def split_triggers(value: str) -> list[str]:
    """Allow several spoken phrases in one trigger: ``танки; открой танки``."""
    parts = re.split(r"[;|\n]+", value or "")
    return [normalize(part) for part in parts if normalize(part)]


def phrase_matches(text: str, phrase: str) -> bool:
    """Match an exact trigger phrase, allowing trailing command arguments."""
    left = normalize(text)
    right = normalize(phrase)
    if not right:
        return False
    return left == right or left.startswith(right + " ")


_CASE_SUFFIXES = (
    "ами",
    "ями",
    "ого",
    "ему",
    "ой",
    "ей",
    "ах",
    "ях",
    "ом",
    "ем",
    "у",
    "ю",
    "а",
    "я",
    "ы",
    "и",
    "е",
    "о",
)


def _stem(value: str) -> str:
    for suffix in _CASE_SUFFIXES:
        if len(value) - len(suffix) >= 3 and value.endswith(suffix):
            return value[: -len(suffix)]
    return value


def similarity_name(word: str, alias: str) -> bool:
    """Loose Russian morphology match: ютубе/ютуб, музыку/музыка, стиме/стим."""
    word = normalize(word)
    alias = normalize(alias)
    if not word or not alias:
        return False
    if word == alias:
        return True
    if word.startswith(alias):
        # Only a real case ending may follow, so "ютубе" matches "ютуб", but
        # "работает" does not match "работа" and "телеграм веб" does not
        # match the Telegram desktop alias.
        return word[len(alias) :] in _CASE_SUFFIXES
    if alias.startswith(word):
        return alias[len(word) :] in _CASE_SUFFIXES
    # Compare stems of both phrases so "яндекс музыку" matches "яндекс музыка".
    if _stem(word) == _stem(alias) and len(_stem(word)) >= 3:
        return True
    # Vosk often replaces one or two letters in English app names. Keep the
    # fallback conservative so ordinary Russian words do not collide.
    if len(word) >= 4 and len(alias) >= 4 and word[0] == alias[0]:
        return SequenceMatcher(None, word, alias).ratio() >= 0.82
    return False
