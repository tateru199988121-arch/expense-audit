"""G5 文字正規化。"""

import re
import unicodedata


WHITE_SPACE = ("\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680"
               "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
               "\u2028\u2029\u202f\u205f\u3000")
_SPACE_RUN = re.compile("[" + WHITE_SPACE + "]+")
_ASCII_UPPER = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def is_blank(s: str) -> bool:
    """Test physical-line whitespace, before any normalization."""
    return all(char in WHITE_SPACE for char in s)


def t_norm(s: str) -> str:
    return _SPACE_RUN.sub(" ", unicodedata.normalize("NFKC", s).strip(WHITE_SPACE))


def id_norm(s: str) -> str:
    return t_norm(s).translate(_ASCII_UPPER)
