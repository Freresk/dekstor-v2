"""Russian command normalisation and local intent parsing (no AI required)."""

from .normalizer import contains_wake_word, normalize, strip_wake_word
from .parser import BuiltinIntent, match_builtin

__all__ = ["BuiltinIntent", "contains_wake_word", "match_builtin", "normalize", "strip_wake_word"]
