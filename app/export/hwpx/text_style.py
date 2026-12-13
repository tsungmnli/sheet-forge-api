"""글자 서식(굵게·기울임·밑줄·취소선) 표시.

조립 단계의 글 조각은 그냥 str이라, 서식은 "여기부터 이 모양"이라는 보이지 않는 표시 글자(사용자 영역)를
글 안에 넣어 나른다. 문자열을 잇고 잘라도 따라가며, section._runs가 run을 나누면서 지운다.
"""
import re

BOLD, ITALIC, UNDERLINE, STRIKE = 1, 2, 4, 8
_KEYS = (("bold", BOLD), ("italic", ITALIC), ("underline", UNDERLINE), ("strike", STRIKE))
_BASE = 0xE100   # _BASE + mask. _BASE 자체는 "서식 끝"
MARK_RE = re.compile("([-])")


def style_mask(il: dict) -> int:
    return sum(bit for key, bit in _KEYS if il.get(key) is True)


def mark(mask: int) -> str:
    return chr(_BASE + mask)


def mask_of(ch: str) -> int:
    return ord(ch) - _BASE


def wrap(text: str, mask: int) -> str:
    return f"{mark(mask)}{text}{mark(0)}" if mask and text else text


def strip_marks(s: str) -> str:
    return MARK_RE.sub("", s)
