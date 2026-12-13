"""빈칸 네모 조각화: 사진의 (가)·(나) 네모를 모델이 □ 기호와 글로 따로 읽었을 때 blank 조각 하나로 합친다. 순수 함수, LLM 호출 없음.
- 네모 기호(수식 \\Box·\\square, 글 □) 바로 뒤에 (가)~(하) 이름 글이 오면 blank 조각으로 바꾼다. 이름 뒤에 이어진 글은 그대로 둔다.
- \\boxed{(가)}·\\boxed{\\text{(가)}} 수식도 blank 조각으로 바꾼다.
- 네모 바로 앞의 "(" 글과 바로 뒤의 ")" 글이 수식 조각 곁에 있으면 그 수식 쪽으로 붙인다(\"3(\", blank, \")+1\").
- 이름 없는 네모(□ABCD 등)와 문장 속 "(가)에 알맞은"처럼 네모 뒤가 아닌 이름은 건드리지 않는다.
- 입력은 바꾸지 않는다. nulls=True는 읽기 결과 모양({"t","v","latex"} 모두 있음), False는 저장된 content 모양이다."""
import re

from ...export.math.blank_box import merge_split_math
from .styles import styled

_NAME = r"\(\s*[가-하]\s*\)"
_BOX_LATEX = {"\\Box", "\\square", "\\Square", "□"}
_AFTER_BOX = re.compile(r"^\s*(" + _NAME + ")")
_IN_TEXT = re.compile(r"□\s*(" + _NAME + ")")
_BOXED = (re.compile(r"^\\boxed\{\s*\\text\{\s*(" + _NAME + r")\s*\}\s*\}$"),
          re.compile(r"^\\boxed\{\s*(" + _NAME + r")\s*\}$"))
_OPEN, _CLOSE = ("(", "["), (")", "]")


def _label(s: str) -> str:
    return "(" + re.sub(r"[\s()]", "", s) + ")"


def _is_box(it: dict) -> bool:
    s = ((it.get("latex") if it.get("t") == "math" else it.get("v")) or "").strip()
    return s in _BOX_LATEX if it.get("t") == "math" else s == "□"


def _boxed_label(latex: str):
    for rx in _BOXED:
        m = rx.match(latex.strip())
        if m:
            return m.group(1)
    return None


def _glue_brackets(items: list) -> list:
    res = list(items)
    k = 0
    while k < len(res):
        if res[k].get("t") == "blank":
            if k >= 2 and res[k - 1].get("t") == "text" and res[k - 2].get("t") == "math":
                s = (res[k - 1].get("v") or "").strip()
                if s in _OPEN:
                    res[k - 2] = {**res[k - 2], "latex": (res[k - 2].get("latex") or "") + s}
                    del res[k - 1]
                    k -= 1
            if k + 2 < len(res) and res[k + 1].get("t") == "text" and res[k + 2].get("t") == "math":
                s = (res[k + 1].get("v") or "").strip()
                if s in _CLOSE:
                    res[k + 2] = {**res[k + 2], "latex": s + (res[k + 2].get("latex") or "")}
                    del res[k + 1]
        k += 1
    return res


def fix_blanks(inlines: list, nulls: bool = True) -> list:
    def text(v, src=None):
        d = {"t": "text", "v": v, "latex": None} if nulls else {"t": "text", "v": v}
        return styled(d, src) if src else d

    def blank(name):
        return {"t": "blank", "v": _label(name), "latex": None} if nulls else {"t": "blank", "v": _label(name)}

    items = list(inlines or [])
    out: list = []
    i = 0
    while i < len(items):
        it = items[i]
        t = it.get("t")
        if t == "math":
            name = _boxed_label(it.get("latex") or "")
            if name:
                out.append(blank(name))
                i += 1
                continue
        if t in ("math", "text") and _is_box(it) and i + 1 < len(items) and items[i + 1].get("t") == "text":
            nxt = items[i + 1].get("v") or ""
            m = _AFTER_BOX.match(nxt)
            if m:
                out.append(blank(m.group(1)))
                if nxt[m.end():]:
                    out.append(text(nxt[m.end():], items[i + 1]))
                i += 2
                continue
        if t == "text" and "□" in (it.get("v") or ""):
            v, pos, hit = it["v"], 0, False
            for m in _IN_TEXT.finditer(v):
                hit = True
                if v[pos:m.start()]:
                    out.append(text(v[pos:m.start()], it))
                out.append(blank(m.group(1)))
                pos = m.end()
            if hit:
                if v[pos:]:
                    out.append(text(v[pos:], it))
                i += 1
                continue
        out.append(it)
        i += 1
    return merge_split_math(_glue_brackets(out))   # 빈칸 자리에서 쪼개진 수식은 \boxed 한 수식으로
