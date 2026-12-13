"""읽기 결과 후처리 보강 (LLM 호출 없음). 선생님이 자주 고친 모양을 코드로 먼저 바로잡는다. 순수 함수이고 제자리에서 고친다.
- split_letter_lists: 변수만 쉼표로 나열한 math 하나(`A, B`)를 낱개 math와 쉼표 text로 나눈다.
- promote_names: text 안의 도형 이름(삼각형 ABC, 사각형 OABC)과 조사·단위가 붙은 숫자(3의 배수)를 math로 올린다.
- join_symbol_names: `$\\triangle$`+text `ABC`처럼 기호와 이름이 갈라진 것을 `$\\triangle ABC$` 한 math로 합친다.
- join_stem_leaf: 줄기와 잎 `1|`+`$0$`을 `$1|0$` 한 math로 합친다.
- merge_adjacent_math: 글 없이 바로 이어진 math 조각(`$3$$\\text{kg}$`)을 한 math로 합친다.
- fix_blank_labels: 줄 맨 앞에 홀로 읽힌 □·빈칸을 이웃 줄의 (가)·(나) 표식으로 이어 글 표식으로 바꾼다.
- fix_punct_math: `,` `.` `;`뿐인 math 조각을 쉼표·마침표 text로 돌린다(선택지 `ㄱ$,$ ㄴ`).
- merge_paren_relation: `(`·math·`)`로 쪼개 읽힌 `(k<0)`을 괄호까지 한 math로 합친다.
- drop_dup_tail: 문단 끝이 바로 다음 문단 전체와 같으면(6자 이상) 앞의 중복을 지운다.
- axis_hint: `x`가 빠진 것 같은 `축, y축` 모양이면 확인 안내를 돌려준다.
- fix_punct_math: `,` `.` `;`뿐인 math 조각을 쉼표·마침표 text로 돌린다(선택지 `ㄱ$,$ ㄴ`).
- merge_paren_relation: `(`·math·`)`로 쪼개 읽힌 `(k<0)`을 괄호까지 한 math로 합친다.
- drop_dup_tail: 문단 끝이 바로 다음 문단 전체와 같으면(6자 이상) 앞의 중복을 지운다.
- axis_hint: `x`가 빠진 것 같은 `축, y축` 모양이면 확인 안내를 돌려준다.
- fix_sentence_blanks: 같은 문제에 (가)·(나) 빈칸이 따로 있을 때 "위의 □, □에 알맞은"의 □를 그 이름으로 바꾼다."""
import re

from .blocks import is_para, iter_inlines
from .styles import carry, same_style, styled

_BOX_LATEX = {"\\Box", "\\square", "\\Square", "□"}
_LABELS = "가나다라마바사아자차카타파하"
_LETTER_LIST = re.compile(r"^\s*[A-Za-z](?:\s*,\s*[A-Za-z])+\s*$")
_COMMA = re.compile(r"(\s*,\s*)")
_SHAPES = ("평행사변형", "직사각형", "정사각형", "삼각기둥", "사각기둥", "삼각뿔", "사각뿔", "삼각형", "사각형", "오각형", "육각형",
           "사다리꼴", "마름모", "부채꼴", "반직선", "선분", "직선", "호", "각")
# 이름 뒤에 쉼표·와·과로 이어진 이름도 함께("삼각형 ABC, AOC의")
_SHAPE_NAME = re.compile(r"(?<![가-힣])(" + "|".join(_SHAPES) + r")(\s*)([A-Z]{2,6}(?:(?:\s*[,，]\s*|\s*[와과]\s*)[A-Z]{2,6})*)(?![A-Za-z])")
# 숫자 바로 뒤에 조사·단위가 붙은 것만 올린다("3점"·"2학년"·"1." 같은 건 건드리지 않는다). "제2사분면"·"9브릭스"·"1회전"·"10건"도 올린다
_NUMBER = re.compile(r"(?<![A-Za-z0-9._\-])(\d[\d,]*(?:\.\d+)?)(?=(?:으로|이다|이상|이하|초과|미만|만원|일\s*때|보다|씩|의|이|가|은|는|을|를|로|와|과|도|만|에|배|개|명|원|회|건|권|마리|가지|층|브릭스|사분면))")
_REF_BEFORE = re.compile(r"(그림|표|보기)\s*$")   # "[그림 1]" 같은 이름표의 번호는 글로 둔다
_LABEL_AT_START = re.compile(r"^\s*\(\s*([가-하])\s*\)")
_NAMED = re.compile(r"^\s*\(\s*([가-하])\s*\)\s*$")
_ASK = re.compile(r"^\s*에\s*(?:알맞|들어갈)")
_SEP = re.compile(r"^\s*[,，]?\s*$")


def _t(v): return {"t": "text", "v": v, "latex": None}
def _m(s): return {"t": "math", "v": None, "latex": s}


def split_letter_lists(inl: list):
    """(새 목록, 고쳤는가)."""
    out, changed = [], False
    for it in inl:
        if it.get("t") == "math" and _LETTER_LIST.match(it.get("latex") or ""):
            for part in _COMMA.split(it["latex"].strip()):
                if _COMMA.fullmatch(part):
                    out.append(_t(", " if part.endswith((" ", "\t")) else ","))
                elif part:
                    out.append(_m(part.strip()))
            changed = True
        else:
            out.append(it)
    return out, changed


def _promote_text(v: str):
    pieces, pos = [], 0
    spans = []
    for m in _SHAPE_NAME.finditer(v):
        for name in re.finditer(r"[A-Z]{2,6}", m.group(3)):
            spans.append((m.start(3) + name.start(), m.start(3) + name.end()))
    for m in _NUMBER.finditer(v):
        if _REF_BEFORE.search(v[:m.start()]) or v[m.end():m.end() + 1] == "]":
            continue
        spans.append(m.span(1))
    for a, b in sorted(spans):
        if a < pos:
            continue
        if a > pos:
            pieces.append(_t(v[pos:a]))
        pieces.append(_m(v[a:b]))
        pos = b
    if not spans:
        return None
    if pos < len(v):
        pieces.append(_t(v[pos:]))
    return pieces


def promote_names(inl: list):
    out, changed = [], False
    for it in inl:
        if it.get("t") == "text" and it.get("v"):
            pieces = _promote_text(it["v"])
            if pieces:
                pieces = carry(it, pieces)
            if pieces:
                out += pieces
                changed = True
                continue
        out.append(it)
    return out, changed


# 기호 뒤 이름이 text로 남은 것(`\\triangle` + "ABC")을 기호와 한 math로 합친다. 기호별로 이름 길이를 제한해 \\Box(빈칸) 뒤 글자와 헷갈리지 않게 한다
_SYMBOL_NAME = {"\\triangle": (3, 6), "\\angle": (1, 4), "\\square": (3, 6), "\\Box": (3, 6)}
_NAME_AT_START = re.compile(r"^\s*([A-Z]+)(?![A-Za-z])")
_LEAF_HEAD = re.compile(r"(?<![\d.])(\d+)\|$")   # 줄기와 잎 그림의 `1|` 
_CMD_END = re.compile(r"\\[A-Za-z]+$")


def join_symbol_names(inl: list):
    """(새 목록, 고쳤는가). `$\\triangle$`+`ABC가` → `$\\triangle ABC$`+`가`."""
    out, changed, i = [], False, 0
    while i < len(inl):
        it = inl[i]
        nxt = inl[i + 1] if i + 1 < len(inl) else None
        sym = (it.get("latex") or "").strip() if it.get("t") == "math" else ""
        if sym in _SYMBOL_NAME and nxt and nxt.get("t") == "text" and nxt.get("v"):
            m = _NAME_AT_START.match(nxt["v"])
            lo, hi = _SYMBOL_NAME[sym]
            if m and lo <= len(m.group(1)) <= hi:
                out.append(_m(f"{sym} {m.group(1)}"))
                rest = nxt["v"][m.end():]
                if rest:
                    out.extend(carry(nxt, [_t(rest)]))
                changed = True
                i += 2
                continue
        out.append(it)
        i += 1
    return out, changed


def join_stem_leaf(inl: list):
    """줄기와 잎 표기가 `1|`(text)와 `0`(math)로 갈라진 것을 `1|0` 한 math로 합친다."""
    out, changed, i = [], False, 0
    while i < len(inl):
        it = inl[i]
        nxt = inl[i + 1] if i + 1 < len(inl) else None
        if it.get("t") == "text" and nxt and nxt.get("t") == "math" and re.match(r"\s*\d", nxt.get("latex") or ""):
            m = _LEAF_HEAD.search(it.get("v") or "")
            if m:
                head = it["v"][:m.start()]
                if head:
                    out.extend(carry(it, [_t(head)]))
                out.append(_m(f"{m.group(1)}|{nxt['latex'].lstrip()}"))
                changed = True
                i += 2
                continue
        out.append(it)
        i += 1
    return out, changed


def _paren_relation(lx: str) -> bool:
    """`(k<0)`처럼 괄호 하나로 통째로 감싼 부등식·등식인가."""
    lx = lx.strip()
    return lx.startswith("(") and lx.endswith(")") and bool(_RELATION.search(lx)) and lx.count("(") == lx.count(")")


def merge_adjacent_math(inl: list):
    """사이에 글이 없이 바로 이어진 math 조각(`$3$`+`$\\text{kg}$`)을 한 math로 합친다."""
    out, changed = [], False
    for it in inl:
        prev = out[-1] if out else None
        a = (prev.get("latex") or "").rstrip() if prev and prev.get("t") == "math" else ""
        b = (it.get("latex") or "").lstrip() if it.get("t") == "math" else ""
        if a and b and not _paren_relation(b):   # `(k<0)`은 앞 식에 붙이지 않고 따로 둔다
            sep = " " if _CMD_END.search(a) and re.match(r"[A-Za-z]", b) else ""   # `\\alpha`+`x`가 `\\alphax`가 되지 않게
            out[-1] = _m(a + sep + b)
            changed = True
        else:
            out.append(it)
    return out, changed


def _boxlike(it: dict) -> bool:
    t = it.get("t")
    if t == "blank":
        return True
    if t == "math":
        return (it.get("latex") or "").strip() in _BOX_LATEX
    return t == "text" and (it.get("v") or "").strip() == "□"


def _runs(obj: dict):
    """이웃한 문단 묶음: stem의 연속한 문단들, 그리고 상자 하나의 줄들."""
    run = []
    for blk in obj.get("stem") or []:
        if is_para(blk):
            run.append(blk)
            continue
        if run:
            yield run
            run = []
        if blk.get("type") == "box" and blk.get("paragraphs"):
            yield list(blk["paragraphs"])
    if run:
        yield run


def _label_of(p: dict):
    inl = p.get("inlines") or []
    if inl and inl[0].get("t") == "text":
        m = _LABEL_AT_START.match(inl[0].get("v") or "")
        return m.group(1) if m else None
    return None


def fix_blank_labels(obj: dict) -> int:
    """줄 맨 앞의 □·빈칸(뒤에 내용이 이어짐)이 이웃 줄의 (나)·(가) 표식 바로 곁이면 글 표식으로 바꾼다. 바꾼 개수."""
    n = 0
    for run in _runs(obj):
        for _ in range(len(run)):
            changed = False
            for i, p in enumerate(run):
                inl = p.get("inlines") or []
                if len(inl) < 2 or not _boxlike(inl[0]):
                    continue
                cand = None
                nxt = _label_of(run[i + 1]) if i + 1 < len(run) else None
                prv = _label_of(run[i - 1]) if i > 0 else None
                if nxt and _LABELS.index(nxt) > 0:
                    cand = _LABELS[_LABELS.index(nxt) - 1]
                elif prv and _LABELS.index(prv) < len(_LABELS) - 1:
                    cand = _LABELS[_LABELS.index(prv) + 1]
                if cand:
                    p["inlines"] = [_t(f"({cand})")] + inl[1:]
                    changed = True
                    n += 1
            if not changed:
                break
    return n


def fix_sentence_blanks(obj: dict) -> int:
    """문장 속 '□, □에 알맞은'은 같은 문제의 (가)·(나) 이름이 따로 있을 때만 그 이름으로 바꾼다. 바꾼 개수."""
    named = []
    for _, cont, key in iter_inlines(obj):
        for it in (cont.get(key) if isinstance(cont, dict) else cont[key]) or []:
            if it.get("t") == "blank" and _NAMED.match(it.get("v") or ""):
                name = "(" + _NAMED.match(it["v"]).group(1) + ")"
                if name not in named:
                    named.append(name)
    if not named:
        return 0
    n = 0
    for _, cont, key in iter_inlines(obj):
        inl = (cont.get(key) if isinstance(cont, dict) else cont[key]) or []
        i = 0
        while i < len(inl):
            if not _boxlike(inl[i]):
                i += 1
                continue
            j, run = i, [i]   # 쉼표 글만 사이에 둔 □ 줄
            while j + 2 < len(inl) and inl[j + 1].get("t") == "text" and _SEP.match(inl[j + 1].get("v") or "") \
                    and _boxlike(inl[j + 2]):
                j += 2
                run.append(j)
            end = run[-1] + 1
            if end < len(inl) and inl[end].get("t") == "text" and _ASK.match(inl[end].get("v") or "") \
                    and len(run) <= len(named):
                for k, idx in enumerate(run):
                    own = inl[idx].get("v") if inl[idx].get("t") == "blank" else None
                    nm = _NAMED.match(own or "")
                    inl[idx] = _t("(" + nm.group(1) + ")" if nm else named[k])
                    n += 1
            i = end
    return n


_PUNCT_ONLY = re.compile(r"^\s*[,.;]+\s*$")
_RELATION = re.compile(r"[<>=]|\\(?:le|ge|leq|geq|lt|gt|neq|ne)(?![A-Za-z])")


def _join_text(items: list) -> list:
    out = []
    for it in items:
        if it.get("t") == "text":
            if not it.get("v"):
                continue
            if out and out[-1].get("t") == "text" and same_style(out[-1], it):
                out[-1] = {**out[-1], "v": out[-1]["v"] + it["v"]}
                continue
        out.append(it)
    return out


def fix_punct_math(inl: list):
    """쉼표·마침표·쌍반점뿐인 math는 text로 돌린다. (새 목록, 고쳤는가)."""
    if not any(it.get("t") == "math" and _PUNCT_ONLY.match(it.get("latex") or "") for it in inl):
        return inl, False
    return _join_text([_t(it["latex"].strip()) if it.get("t") == "math" and _PUNCT_ONLY.match(it.get("latex") or "") else it
                       for it in inl]), True


def merge_paren_relation(inl: list):
    """text `(`, math(부등식·등식 하나), text `)` → math `(…)`. `f(x=1)`처럼 글자에 붙은 괄호는 건드리지 않는다."""
    out, i, changed = [], 0, False
    while i < len(inl):
        if i + 2 < len(inl):
            a, b, c = inl[i], inl[i + 1], inl[i + 2]
            lx = (b.get("latex") or "").strip()
            av, cv = a.get("v") or "", c.get("v") or ""
            if (a.get("t") == "text" and av.endswith("(") and b.get("t") == "math" and c.get("t") == "text"
                    and cv.startswith(")") and _RELATION.search(lx) and "," not in lx
                    and lx.count("(") == lx.count(")")
                    and not re.search(r"[A-Za-z0-9]$", av[:-1])
                    and not (len(av) == 1 and i > 0 and inl[i - 1].get("t") == "math"
                             and re.search(r"[A-Za-z]$", (inl[i - 1].get("latex") or "").strip()))):
                out += [styled(_t(av[:-1]), a), _m("(" + lx + ")"), styled(_t(cv[1:]), c)]
                i += 3
                changed = True
                continue
        out.append(inl[i])
        i += 1
    return (_join_text(out), True) if changed else (inl, False)


def drop_dup_tail(paras: list) -> int:
    """앞 문단 끝이 바로 다음 문단 전체(글만, 6자 이상)와 같으면 앞 문단 끝의 중복을 지운다. 지운 개수."""
    n = 0
    for prev, cur in zip(paras, paras[1:]):
        if not (is_para(prev) and is_para(cur)):
            continue
        pi, ci = prev.get("inlines") or [], cur.get("inlines") or []
        if not pi or not ci or any(x.get("t") != "text" for x in ci) or pi[-1].get("t") != "text":
            continue
        tail = "".join(x.get("v") or "" for x in ci).strip()
        last = pi[-1].get("v") or ""
        if len(tail) >= 6 and last.rstrip().endswith(tail) and len(last.rstrip()) > len(tail):
            pi[-1] = {**pi[-1], "v": last.rstrip()[:-len(tail)]}
            n += 1
    return n


_AXIS_START = re.compile(r"(?:^|\s)축\s*[,，]\s*$")
_AXIS_Y = re.compile(r"^\s*축")


def axis_hint(obj: dict):
    """`축, y축`처럼 x가 빠진 것 같은 곳이 있으면 안내 항목을 돌려준다(없으면 None). 내용은 고치지 않는다."""
    for _, cont, key in iter_inlines(obj):
        inl = (cont.get(key) if isinstance(cont, dict) else cont[key]) or []
        for i in range(len(inl) - 2):
            a, b, c = inl[i], inl[i + 1], inl[i + 2]
            m = _AXIS_START.search(a.get("v") or "") if a.get("t") == "text" else None
            if (m and (m.start() > 0 or i == 0 or inl[i - 1].get("t") != "math")
                    and b.get("t") == "math" and (b.get("latex") or "").strip() == "y"
                    and c.get("t") == "text" and _AXIS_Y.match(c.get("v") or "")):
                return {"where": "본문", "reason": "'x축, y축' 앞의 x가 빠진 것 같습니다. 확인하세요"}
    return None