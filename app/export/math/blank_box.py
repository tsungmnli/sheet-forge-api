"""수식 안 빈칸 상자: `\\boxed{\\text{(가)}}` ↔ 한글 `BOX{~(가)~}` (순수 함수, 외부 의존 없음).

저장 모양: 분수·첨자 안의 빈칸은 수식 하나 안에 `\\boxed{\\text{(가)}}`로 둔다. 문단 맨 위 단독 빈칸은 blank 조각이다.
- merge_split_math: 빈칸 자리에서 쪼개져 괄호가 열린 채 끊긴 수식 조각들을 한 수식으로 합친다(AI 읽기 결과·옛 데이터 치유).
- to_marks / fill_marks: 변환기가 `\\boxed`를 자리표시 기호로 바꿔 지나간 뒤, 깊이를 보고 BOX{~ ~}(분수 안)·BOX{~~ ~~}(그 밖)로 채운다.
"""
import re

MARK = "§BOX§"
_BOXED = re.compile(r"\\boxed\s*\{\s*(?:\\text\s*\{([^{}\\]{1,12})\}|(\(\s*[가-하]\s*\)))\s*\}")
_TOK = re.compile(r"\\([A-Za-z]+)|\\.|([{}])")


def label(v: str) -> str:
    v = (v or "").strip()
    return "(" + re.sub(r"[\s()]", "", v) + ")" if re.fullmatch(r"\(\s*[가-하]\s*\)", v) else v


def box_latex(name: str) -> str:
    return "\\boxed{\\text{" + label(name) + "}}"


def box_script(name: str, narrow: bool) -> str:
    pad = "~" if narrow else "~~"
    return "BOX{" + pad + re.sub(r"[{}\\]", "", name) + pad + "}"


def latex_depth(s: str) -> int:
    """열린 { · \\left · \\begin 수 - 닫힌 수. 0이면 짝이 맞는다(\\{ \\} 는 세지 않는다)."""
    d = 0
    for m in _TOK.finditer(s or ""):
        name, br = m.group(1), m.group(2)
        if br == "{" or name in ("left", "begin"):
            d += 1
        elif br == "}" or name in ("right", "end"):
            d -= 1
    return d


def to_marks(latex: str):
    names: list = []

    def sub(m):
        names.append(label(m.group(1) or m.group(2)))
        return "\\blankbox "

    return _BOXED.sub(sub, latex), names


def fill_marks(script: str, names: list) -> str:
    if not names:
        return script
    out, last = [], 0
    for k, m in enumerate(re.finditer(re.escape(MARK), script)):
        if k >= len(names):
            break
        pre = script[:m.start()]
        out.append(script[last:m.start()])
        out.append(box_script(names[k], pre.count("{") > pre.count("}")))
        last = m.end()
    out.append(script[last:])
    return "".join(out)


def _plain_math(it: dict) -> bool:
    return it.get("t") == "math" and not it.get("hwp_fix")


def merge_split_math(items) -> list:
    """수식 - 빈칸 - 수식으로 쪼개져 앞 조각이 열린 채 끝나면, 짝이 맞을 때까지 한 수식으로 합친다. 못 맞추면 그대로 둔다."""
    items = list(items or [])
    out, i, n = [], 0, len(items)
    while i < n:
        it = items[i]
        if _plain_math(it) and latex_depth(it.get("latex") or "") > 0:
            latex, j, saw, done = it.get("latex") or "", i + 1, False, False
            while j < n:
                nx = items[j]
                if nx.get("t") == "blank" and (nx.get("v") or "").strip():
                    latex += box_latex(nx["v"])
                    saw = True
                elif _plain_math(nx):
                    latex += nx.get("latex") or ""
                    d = latex_depth(latex)
                    if d == 0:
                        j, done = j + 1, True
                        break
                    if d < 0:
                        break
                else:
                    break
                j += 1
            if done and saw:
                merged = {**it, "latex": latex}
                if "breaks" in merged:
                    merged["breaks"] = None
                out.append(merged)
                i = j
                continue
        out.append(it)
        i += 1
    return out
