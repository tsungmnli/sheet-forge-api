"""목록 번호 감지: 문단 맨 앞의 (i) 1. 가. 같은 표식을 찾아 한글 문단 번호로 바꿀 후보를 만든다.

저장된 문항은 그대로 두고 내보낼 때만 본다. 오인식을 줄이려고 후보 한 개로는 목록으로 보지 않고,
바로 이어진 문단들이 1, 2, 3… 순서로 이어질 때만 목록으로 확정한다(resolve_lists).
`(i), (ii)에 의하여`·`(가)에 알맞은`처럼 표식 바로 뒤에 글자·쉼표가 붙은 것은 후보가 아니다.
"""
import re
from dataclasses import dataclass

from .text_style import style_mask

from .numbering import BULLET_PREFIX

_ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]
_HANGUL = "가나다라마바사아자차카타파하"
_JAMO = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"
_JAMO_CHO = "\u1100\u1102\u1103\u1105\u1106\u1107\u1109\u110b\u110c\u110e\u110f\u1110\u1111\u1112"   # 사진 인식이 자모 대신 내는 초성 글자(ᄀ ᄂ ᄃ…)
# 글머리표: 기호가 분명한 것만. □ ○ ◯ ■는 문제의 빈칸·정답 표시로 쓰여 뺀다. ※ · - 도 주석·기호·빼기와 헷갈려 뺀다.
_BULLETS = "•●◦▪◆◇▶▷❍"
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_LATIN = "abcdefghijklmnopqrstuvwxyz"


def _roman(t: str) -> int:
    return _ROMAN.index(t) + 1 if t in _ROMAN else 0


def _seq(chars: str):
    return lambda t: chars.index(t) + 1 if len(t) == 1 and t in chars else 0


def _jamo(t: str) -> int:
    return _JAMO.index(t) + 1 if len(t) == 1 and t in _JAMO else _JAMO_CHO.index(t) + 1 if len(t) == 1 and t in _JAMO_CHO else 0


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
    ("jamo_dot", r"([ㄱ-ㅎ\u1100-\u1112])\.", _jamo),
    ("jamo_close", r"([ㄱ-ㅎ\u1100-\u1112])\)", _jamo),
    ("jamo_paren", r"\(\s*([ㄱ-ㅎ\u1100-\u1112])\s*\)", _jamo),
    ("circled", r"([①-⑳])", _seq(_CIRCLED)),
]
_COMPILED = [(k, re.compile(p), f) for k, p, f in _KINDS]
_TEXT_HEAD = [(k, re.compile(r"\s*" + p + r"(?=\s|$)"), f) for k, p, f in _KINDS]
_MATH_ALL = [(k, re.compile(p + r"$"), f) for k, p, f in _KINDS]
_BULLET_HEAD = re.compile(r"\s*([" + _BULLETS + r"])(?=\s|$)")   # 기호 바로 뒤가 공백이어야 한다
_BULLET_HEAD_BOX = re.compile(r"\s*([" + _BULLETS + r"○])(?=\s|$)")   # 상자 안에서는 ○도 글머리표(사진의 ○ 항목). 본문에서는 빈칸·정답 표시와 헷갈려 뺀다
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


def _split_paren_marker(inlines):
    """`(` 글 + 로마자 수식 + `)` 글로 쪼개진 표식을 찾는다(사진 인식이 변수 i를 수식으로 읽을 때 생긴다).
    `)` 바로 뒤가 공백이거나 끝일 때만 표식이다. 맞으면 (kind, value, 표식 글자, 표식 뒤 남은 inlines)."""
    if len(inlines) < 3:
        return None
    a, b, c = inlines[:3]
    if not all(isinstance(x, dict) for x in (a, b, c)):
        return None
    if (a.get("t"), b.get("t"), c.get("t")) != ("text", "math", "text"):
        return None
    if str(a.get("v") or "").strip() != "(" or not isinstance(c.get("v"), str) or c["v"][:1] != ")":
        return None
    after = c["v"][1:]
    if after[:1] and not after[:1].isspace():
        return None   # (i)의 · (i), 처럼 표식 뒤에 바로 붙은 글
    token = re.sub(r"[{}\s\\]", "", _CMD.sub("", str(b.get("latex") or "")))
    hit = _marker_of_latex("(" + token + ")")
    if not hit:
        return None
    kind, value, _ = hit
    rest = after.lstrip()
    new = ([{**c, "v": rest}] if rest else []) + list(inlines[3:])
    if not new:
        return None
    return kind, value, "(" + token + ") ", new


_FOLD_ROMAN = {"i", "ii", "iii", "iv"}   # v·x는 변수일 수 있어 접지 않는다


def _open_paren_at_boundary(a, out) -> bool:
    """text 조각 a가 `(`로 끝나고, 그 `(`가 문단 맨 앞이거나 공백 바로 뒤인가(f( 처럼 수식에 붙은 것은 아니다)."""
    if not (isinstance(a, dict) and a.get("t") == "text" and isinstance(a.get("v"), str) and a["v"].endswith("(")):
        return False
    if len(a["v"]) > 1:
        return a["v"][-2].isspace()
    if not out:
        return True
    prev = out[-1]
    return isinstance(prev, dict) and prev.get("t") == "text" and str(prev.get("v") or "")[-1:].isspace()


def fold_paren_roman(inlines):
    """문장 속 `(` + 수식 i·ii·iii·iv + `)…`를 글 `(i)…`로 합친다. (i), (ii)에 의하여 처럼 번호를 가리키는 말이
    `i`만 수식이고 `ii`는 글인 식으로 어긋나는 것을 막는다. `(`가 문단 맨 앞이거나 공백 바로 뒤일 때만 접는다
    (f(i)처럼 수식에 바로 붙은 괄호는 그대로 둔다)."""
    out, i, n = [], 0, len(inlines or [])
    while i < n:
        a = inlines[i]
        if i + 2 < n and _open_paren_at_boundary(a, out):
            b, c = inlines[i + 1], inlines[i + 2]
            if (isinstance(b, dict) and b.get("t") == "math" and isinstance(c, dict) and c.get("t") == "text"
                    and isinstance(c.get("v"), str) and c["v"][:1] == ")" and style_mask(a) == style_mask(c)):
                tok = re.sub(r"[{}\s\\]", "", _CMD.sub("", str(b.get("latex") or "")))
                if tok in _FOLD_ROMAN:
                    out.append({**a, "v": a["v"] + tok + c["v"]})
                    i += 3
                    continue
        out.append(a)
        i += 1
    return out


def detect_list_item(inlines, box: bool = False):
    """문단 inlines가 목록 표식으로 시작하면 ListCandidate, 아니면 None. 표식은 글이거나 수식일 수 있다.
    box=True는 상자 안 줄: 글머리표로 ○도 인정한다."""
    if not inlines:
        return None
    first = inlines[0]
    if not isinstance(first, dict):
        return None
    split = _split_paren_marker(inlines)
    if split:
        kind, value, token, new = split
        return ListCandidate(kind, value, token, new)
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
        m = (_BULLET_HEAD_BOX if box else _BULLET_HEAD).match(v)
        if m:   # 글머리표: 번호가 없어 값은 늘 1이고, 같은 기호가 이어질 때만 목록이 된다(resolve_lists)
            rest = v[m.end():].lstrip()
            if not rest and len(inlines) < 2:
                return None
            new = ([{**first, "v": rest}] if rest else []) + list(inlines[1:])
            return ListCandidate(BULLET_PREFIX + m.group(1), 1, m.group(1) + " ", new)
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


_MAX_CONT = 2   # 항목 사이에 끼어도 같은 목록으로 보는 표식 없는 문단(이어지는 줄)의 최대 개수


def _plain_body(sp) -> bool:
    return sp.role == "body" and not sp.list_kind


def _next_item(specs, j, kind, last, bullet):
    """j부터 표식 없는 이어지는 문단을 최대 _MAX_CONT개 건너뛰어 같은 종류의 다음 항목을 찾는다.
    (항목 위치, 번호 이음 여부)를 돌려준다. 번호가 이어지면 True, 건너뛴(앞서 가는) 번호면 False, 없으면 None."""
    k = j
    while k < len(specs) and k - j <= _MAX_CONT:
        sp = specs[k]
        if sp.role == "body" and sp.list_kind == kind:
            if bullet or sp.list_value == last + 1:
                return k, True
            if sp.list_value > last + 1:
                return k, False
            return None
        if not _plain_body(sp):
            return None
        k += 1
    return None


def resolve_lists(specs: list, problem_id) -> None:
    """바로 이어진 본문 문단들 중 같은 종류 표식이 1부터 차례로 이어진 것(2개 이상)만(글머리표는 같은 기호가 2줄 이상 이어진 것만) 목록으로 확정한다.
    확정되면 표식을 뺀 조각으로 바꾸고 list_group을 붙인다. 나머지는 표식을 글자로 되돌린다.
    확정된 목록은 뒤로 더 이어진다:
    - 항목 사이에 표식 없는 문단(이어지는 줄)이 최대 _MAX_CONT개 끼어도, 그 뒤에 다음 번호(글머리표는 같은 기호)가 오면 같은 목록이다.
      끼어든 문단은 번호 없는 일반 문단 그대로 두고, 번호는 한글이 이어서 센다.
    - 번호가 건너뛰면((i), (ii), (iv)) 그 항목부터 원래 번호로 새로 시작한다(list_group 이름 뒤에 `@번호`)."""
    n, group, i = len(specs), 0, 0
    while i < n:
        s = specs[i]
        if s.list_kind and s.role == "body" and s.list_value == 1:
            bullet = s.list_kind.startswith(BULLET_PREFIX)   # 글머리표는 같은 기호가 이어지면 되고 순서는 보지 않는다
            j = i + 1
            while (j < n and specs[j].role == "body" and specs[j].list_kind == s.list_kind
                   and (bullet or specs[j].list_value == specs[j - 1].list_value + 1)):
                j += 1
            if j - i >= 2:
                group += 1
                name, restarts = f"{problem_id}:{group}", 0
                for t in specs[i:j]:
                    t.parts = t.list_parts
                    t.list_group = name
                last = specs[j - 1].list_value
                while True:   # 이어지는 줄을 건너뛴 다음 항목, 또는 번호가 건너뛴 항목
                    hit = _next_item(specs, j, s.list_kind, last, bullet)
                    if hit is None:
                        break
                    k, follows = hit
                    if not follows:
                        restarts += 1
                        name = f"{problem_id}:{group}.{restarts}@{specs[k].list_value}"
                    specs[k].parts = specs[k].list_parts
                    specs[k].list_group = name
                    last, j = specs[k].list_value, k + 1
                i = j
                continue
        i += 1
    for s in specs:
        if s.list_kind and not s.list_group:
            s.list_kind = ""
        s.list_parts = None
