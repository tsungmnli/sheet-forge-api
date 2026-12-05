"""목록 번호 감지: 문단 맨 앞의 (i) 1. 가. 같은 표식을 찾아 한글 문단 번호로 바꿀 후보를 만든다.

저장된 문항은 그대로 두고 내보낼 때만 본다. 오인식을 줄이려고 후보 한 개로는 목록으로 보지 않고,
바로 이어진 문단들이 1, 2, 3… 순서로 이어질 때만 목록으로 확정한다(resolve_lists).
`(i), (ii)에 의하여`·`(가)에 알맞은`처럼 표식 바로 뒤에 글자·쉼표가 붙은 것은 후보가 아니다.
"""
import re
from dataclasses import dataclass

_ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]
_HANGUL = "가나다라마바사아자차카타파하"
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_LATIN = "abcdefghijklmnopqrstuvwxyz"


def _roman(t: str) -> int:
    return _ROMAN.index(t) + 1 if t in _ROMAN else 0


def _seq(chars: str):
    return lambda t: chars.index(t) + 1 if len(t) == 1 and t in chars else 0


def _digit(t: str) -> int:
    return int(t) if t.isdigit() and len(t) <= 2 else 0


# (종류, 표식 모양 정규식(토큰은 1번 묶음), 토큰 → 번호(0이면 아님)). 앞의 것이 먼저 맞는다: (i)는 로마자 1로 본다.
_KINDS = [
    ("roman_paren", r"\(\s*([ivx]{1,4})\s*\)", _roman),
    ("hangul_paren", r"\(\s*([가-하])\s*\)", _seq(_HANGUL)),
    ("latin_paren", r"\(\s*([a-z])\s*\)", _seq(_LATIN)),
    ("digit_dot", r"(\d{1,2})\.", _digit),
    ("digit_close", r"(\d{1,2})\)", _digit),
    ("hangul_dot", r"([가-하])\.", _seq(_HANGUL)),
    ("hangul_close", r"([가-하])\)", _seq(_HANGUL)),
    ("circled", r"([①-⑳])", _seq(_CIRCLED)),
]
_COMPILED = [(k, re.compile(p), f) for k, p, f in _KINDS]
_TEXT_HEAD = [(k, re.compile(r"\s*" + p + r"(?=\s|$)"), f) for k, p, f in _KINDS]
_MATH_ALL = [(k, re.compile(p + r"$"), f) for k, p, f in _KINDS]
_BAD_AFTER = re.compile(r"[,.;:)\]、]")   # 수식 표식 바로 뒤에 붙으면 목록이 아니다
_CMD = re.compile(r"\\(?:mathrm|text|rm|mathbf|textbf|operatorname)(?![A-Za-z])")


@dataclass
class ListCandidate:
    kind: str
    value: int
    prefix: str    # 목록으로 확정되지 않을 때 본문에 되돌려 넣을 표식 글자(예: "(i) ")
    inlines: list  # 표식을 뺀 문단 inlines


def _marker_of_latex(latex: str):
    s = re.sub(r"[{}\s\\]", "", _CMD.sub("", str(latex or "")))
    for kind, rx, fn in _MATH_ALL:
        m = rx.match(s)
        if m and fn(m.group(1)):
            return kind, fn(m.group(1)), s
    return None


def detect_list_item(inlines):
    """문단 inlines가 목록 표식으로 시작하면 ListCandidate, 아니면 None. 표식은 글이거나 수식일 수 있다."""
    if not inlines:
        return None
    first = inlines[0]
    if not isinstance(first, dict):
        return None
    if first.get("t") == "text" and isinstance(first.get("v"), str):
        v = first["v"]
        for kind, rx, fn in _TEXT_HEAD:
            m = rx.match(v)
            if not m or not fn(m.group(1)):
                continue
            rest = v[m.end():].lstrip()
            if not rest and len(inlines) < 2:
                return None   # 표식만 있는 문단
            token = v[:m.end()].strip()
            new = ([{**first, "v": rest}] if rest else []) + list(inlines[1:])
            return ListCandidate(kind, fn(m.group(1)), token + " ", new)
        return None
    if first.get("t") == "math" and len(inlines) >= 2:
        hit = _marker_of_latex(first.get("latex"))
        if not hit:
            return None
        kind, value, token = hit
        nxt = inlines[1]
        if isinstance(nxt, dict) and nxt.get("t") == "text" and isinstance(nxt.get("v"), str):
            v = nxt["v"]
            if v[:1] and not v[:1].isspace():
                return None   # (i)의 · (i), 처럼 표식 뒤에 바로 붙은 글
            rest = v.lstrip()
            if _BAD_AFTER.match(rest[:1] or " "):
                return None
            new = ([{**nxt, "v": rest}] if rest else []) + list(inlines[2:])
            if not new:
                return None
        else:
            new = list(inlines[1:])
        return ListCandidate(kind, value, token + " ", new)
    return None


def resolve_lists(specs: list, problem_id) -> None:
    """바로 이어진 본문 문단들 중 같은 종류 표식이 1부터 차례로 이어진 것(2개 이상)만 목록으로 확정한다.
    확정되면 표식을 뺀 조각으로 바꾸고 list_group을 붙인다. 나머지는 표식을 글자로 되돌린다."""
    n, group, i = len(specs), 0, 0
    while i < n:
        s = specs[i]
        if s.list_kind and s.role == "body" and s.list_value == 1:
            j = i + 1
            while (j < n and specs[j].role == "body" and specs[j].list_kind == s.list_kind
                   and specs[j].list_value == specs[j - 1].list_value + 1):
                j += 1
            if j - i >= 2:
                group += 1
                for t in specs[i:j]:
                    t.parts = t.list_parts
                    t.list_group = f"{problem_id}:{group}"
                i = j
                continue
        i += 1
    for s in specs:
        if s.list_kind and not s.list_group:
            s.list_kind = ""
        s.list_parts = None
