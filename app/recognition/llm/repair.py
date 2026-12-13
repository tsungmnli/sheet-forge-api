"""B5-3a-1: 읽기 결과 후처리 (설계 6.4의 0번, LLM 호출 없음). 키트 normalize.py를 이식했고 이스케이프 복구를 더했다.
0) math 조각의 latex에서 제어문자(탭·폼피드·백스페이스·CR·LF)를 역슬래시 명령으로 되돌린다(모델이 JSON에서 역슬래시를 한 번만 써서 text 명령이 탭+ext로 풀리는 식의 경우).
1) text 조각 안의 독립된 영문 한 글자(변수)를 math 조각으로 뺀다. 단 사람 이름의 이니셜(`G. J.`, `Mendel, G.`)은 글로 둔다(수식으로 읽히지 않게).
2) math 조각 안의 한글을 text 조각으로 뺀다. 단, 분수·근호·첨자처럼 { } 안에 한글이 들면(예: \frac{(거리)}{(시간)}) 쪼개면 식이 깨지므로 통째로 둔다.
3) 이웃한 같은 종류의 조각을 합치고 빈 조각을 지운다. 줄 끝에서 쪼개진 문단을 합친다(수식만 있는 줄과 (가)·(1) 항목 줄은 합치지 않는다).
상자·표 안의 조각도 같은 방식으로 고친다(문단 합치기는 stem 문단과 상자 줄에만 적용하고, 상자·표를 넘어 합치지 않는다).
입력은 {"stem":[{"inlines":[...]}], "choices":[{"inlines":[...]}]|None, ...} 이고 제자리에서 고친다. 고친 조각 수를 돌려준다(내용 없이 숫자만 ocr_meta에 남긴다)."""
import re

from ...sub_questions import split_sub_questions, starts_with_sub_head
from .blocks import inlines_of, is_para, iter_inlines
from .styles import carry, same_style
from .fixups import (axis_hint, drop_dup_tail, fix_blank_labels, fix_punct_math, fix_sentence_blanks, join_stem_leaf,
                     join_symbol_names, merge_adjacent_math, merge_paren_relation, promote_names, split_letter_lists)

_HANGUL = re.compile(r"([가-힣ㄱ-ㅎㅏ-ㅣ]+(?:[ \t]+[가-힣ㄱ-ㅎㅏ-ㅣ]+)*)")
_VAR = re.compile(r"(?<![A-Za-z\\])([A-Za-z])(?![A-Za-z])")
_PEEL_L, _PEEL_R = {"(": ")", "[": "]"}, {")": "(", "]": "["}


def _t(v): return {"t": "text", "v": v, "latex": None}
def _m(s): return {"t": "math", "v": None, "latex": s}


# 호: 모델이 \\widehat{DC}·\\overarc{DC}로 쓰면 변환기가 막거나 웹 수식 편집기(MathLive)가 모르는 명령으로 보여 준다.
# 편집기에서 호를 고르면 나오는 \\stackrel{\\frown}{AB}(변환기는 arch{rm AB}로 바꾼다)로 통일한다. widehat은 대문자 두 글자일 때만 호로 본다(세 글자는 각일 수 있다).
_ARC = re.compile(r"\\widehat\s*\{\s*(?:\\mathrm\s*\{\s*)?([A-Z]{2})\s*\}?\s*\}")
_STACK = r"\\stackrel{\\frown}{\1}"
_ARC_NAMES = re.compile(r"\\(?:overarc|overparen|wideparen|overgroup)\s*\{([^{}]*)\}")
# 동그라미 숫자·한글(① ❶ ㉠ ㈠)은 수식이 아니라 글자다. math 조각이 이것뿐이면 text 조각으로 돌린다.
_CIRCLED = re.compile(r"^\s*([\u2460-\u2473\u2776-\u277f\u24eb-\u24f4\u3200-\u321e\u3260-\u327e]+)\s*$")


_CTRL = {"\t": "\\t", "\x0c": "\\f", "\x08": "\\b", "\r": "\\r", "\n": "\\n"}
_CTRL_RE = re.compile("[\t\x0c\x08\r\n]")


def _fix_escapes(inl):
    """latex에는 제어문자가 없으므로 되돌려도 손실이 없다. 고친 조각 수를 돌려준다."""
    n = 0
    for it in inl:
        if it.get("t") == "math" and it.get("latex") and _CTRL_RE.search(it["latex"]):
            it["latex"] = _CTRL_RE.sub(lambda m: _CTRL[m.group()], it["latex"])
            n += 1
    return n


_INITIALS = re.compile(r"(?<![A-Za-z\\])(?P<name>[A-Z][a-z]+,[ \t]+)?(?P<ini>(?:[A-Z]\.[ \t]?)+)(?![A-Za-z])")
_NAME_COMMA = re.compile(r"[A-Z][a-z]+,[ \t]*$")
_SURNAME_AHEAD = re.compile(r"\s*[A-Z][a-z]{2,}")           # `J. Mendel`: 이니셜 하나라도 바로 뒤에 영문 성이 이어지면 이름
_SURNAME_AFTER_DOT = re.compile(r"\.\s*[A-Z][a-z]{2,}")
_CAP_MATH = re.compile(r"^\s*(?:\\mathrm\s*\{\s*)?([A-Z])\s*\}?\s*$")


def _initial_spans(text):
    """사람 이름의 이니셜 자리: 이니셜이 둘 이상(G. J.)이거나 `Mendel, G.`처럼 이름 뒤 쉼표가 있거나 `J. Mendel`처럼 바로 뒤에 성이 오는 경우."""
    spans = []
    for m in _INITIALS.finditer(text):
        if m.group("name") or len(re.findall(r"[A-Z]\.", m.group("ini"))) >= 2 \
                or _SURNAME_AHEAD.match(text, m.end("ini")):
            spans.append(m.span("ini"))
    return spans


def _initial_flags(inl):
    """math 조각 하나(영문 대문자 한 글자) 바로 뒤에 `.`로 시작하는 글이 이어지고, 이름 이니셜 꼴이면 True."""
    n = len(inl)
    def text_of(i): return (inl[i].get("v") or "") if 0 <= i < n and inl[i]["t"] == "text" else None
    cap = [bool(it["t"] == "math" and _CAP_MATH.match(it.get("latex") or "")) for it in inl]
    ini = [cap[i] and (text_of(i + 1) or "").startswith(".") for i in range(n)]
    flags = [False] * n
    for i in range(n):
        if not ini[i]:
            continue
        prev = text_of(i - 1) or ""
        pair = (i + 2 < n and ini[i + 2] and (text_of(i + 1) or "").strip() == ".") or \
               (i >= 2 and ini[i - 2] and (text_of(i - 1) or "").strip() == ".")
        flags[i] = bool(pair or _NAME_COMMA.search(prev) or _SURNAME_AFTER_DOT.match(text_of(i + 1) or ""))
    return flags


def _split_vars(text):
    out, pos = [], 0
    keep = _initial_spans(text)
    for m in _VAR.finditer(text):
        if any(a <= m.start() < b for a, b in keep):
            continue
        if m.start() > pos: out.append(_t(text[pos:m.start()]))
        out.append(_m(m.group(1))); pos = m.end()
    if pos < len(text): out.append(_t(text[pos:]))
    return out


def _unmatched(piece):
    """짝 없는 ( ) [ ] 의 위치. 한글로 쪼갠 수식 조각의 괄호를 text로 돌려주려고 쓴다."""
    st, bad = [], set()
    for i, c in enumerate(piece):
        if c in "([": st.append((i, c))
        elif c in ")]":
            if st and st[-1][1] == {")": "(", "]": "["}[c]: st.pop()
            else: bad.add(i)
    bad.update(i for i, _ in st)
    return bad


def _math_with_brackets(piece):
    """수식 조각을 만들되 짝 없는 괄호는 text 조각으로 뺀다."""
    bad, out, buf = _unmatched(piece), [], ""
    for i, c in enumerate(piece):
        if i in bad:
            if buf.strip(): out.append(_m(buf.strip()))
            elif buf: out.append(_t(buf))
            out.append(_t(c)); buf = ""
        else:
            buf += c
    if buf.strip(): out.append(_m(buf.strip()))
    elif buf: out.append(_t(buf))
    return out


# 상자 \fbox/\boxed는 변환기가 못 받는다. \text{..}로 바꾼다 [B안: 상자 모양은 잃음]
_BOX = re.compile(r"\\text\{\\(?:fbox|boxed)\{([^{}]*)\}\}|\\(?:fbox|boxed)\{([^{}]*)\}")

_TEXTCMD = re.compile(r"\\(?:text|mathrm|mbox)\{([^{}]*)\}")

_NESTED_TEXT = re.compile(r"\\(text|mathrm|mbox)\{([^{}]*)\\(?:text|mathrm|mbox)\{([^{}]*)\}([^{}]*)\}")


_SHELL = re.compile(r"\\(?:text|mathrm|mbox)$")


def _hangul_in_structure(latex):
    """한글이 수식 구조의 { } 안에 있는가(\\{ \\} 는 제외). 맨 바깥의 \text{..} 같은 껍데기 안은 구조로 치지 않는다(껍데기는 벗겨도 식이 안 깨진다)."""
    stack = []
    i = 0
    while i < len(latex):
        c = latex[i]
        if c == "\\":   # \{ \} 는 글자 괄호라 구조의 { } 가 아니다(집합 {x | x는 짝수}가 통째로 남던 원인)
            i += 2
            continue
        if c == "{":
            shell = not stack and _SHELL.search(latex[:i].rstrip())
            stack.append("shell" if shell else "struct")
        elif c == "}":
            if stack: stack.pop()
        elif "struct" in stack and _HANGUL.match(c):
            return True
        i += 1
    return False


def _flatten_text(latex):
    prev = None
    while prev != latex:
        prev, latex = latex, _NESTED_TEXT.sub(lambda m: "\\" + m.group(1) + "{" + m.group(2) + m.group(3) + m.group(4) + "}", latex)
    return latex


def _split_hangul(latex):
    latex = _flatten_text(latex)
    if _BOX.search(latex) or "\\begin{" in latex or _hangul_in_structure(latex):
        # cases 같은 환경이나 분수 속 한글이 쪼개지지 않도록 통째로 한 math로 둔다(수식 안 한글은 변환기가 작게 표시, 경고만)
        return [_m(_BOX.sub(lambda m: "\\text{" + (m.group(1) or m.group(2)) + "}", latex))]
    if not _HANGUL.search(latex):
        return [_m(latex)]
    # 한글이 든 \text{..}는 껍데기를 벗기고, \left/\right는 일반 괄호로 바꿔야 쪼갠 뒤에도 수식이 깨지지 않는다
    latex = _TEXTCMD.sub(lambda m: m.group(1) if _HANGUL.search(m.group(1)) else m.group(0), latex)
    latex = re.sub(r"\\(?:left|right)\s*\.", "", latex)
    latex = re.sub(r"\\(?:left|right)\s*", "", latex)
    out = []
    for part in _HANGUL.split(latex):
        if not part: continue
        if _HANGUL.fullmatch(part):
            out.append(_t(part)); continue
        ws_l, ws_r = part[:len(part) - len(part.lstrip())], part[len(part.rstrip()):]
        if ws_l: out.append(_t(ws_l))
        out += _math_with_brackets(part.strip())
        if ws_r: out.append(_t(ws_r))
    return out


def _merge(items):
    out = []
    for it in items:
        if it["t"] == "text":
            if not it["v"]: continue
            if out and out[-1]["t"] == "text" and same_style(out[-1], it):
                out[-1]["v"] += it["v"]; continue
        elif it["t"] == "math" and not (it.get("latex") or "").strip():
            continue
        out.append(it)
    return out


def _fix_inlines(inl):
    new = []
    initials = _initial_flags(inl)
    for k, it in enumerate(inl):
        if it["t"] == "text" and it.get("v"):
            new += carry(it, _split_vars(it["v"]))
        elif it["t"] == "math" and it.get("latex") and initials[k]:
            new.append(_t(_CAP_MATH.match(it["latex"]).group(1)))   # 이름 이니셜은 수식이 아니라 글
        elif it["t"] == "math" and it.get("latex"):
            cm = _CIRCLED.match(it["latex"])
            if cm:
                new.append(_t(cm.group(1)))
                continue
            new += _split_hangul(_ARC_NAMES.sub(_STACK, _ARC.sub(_STACK, it["latex"])))
        else:
            new.append(it)
    new = _merge(new)
    changed = len(new) != len(inl) or any(a != b for a, b in zip(new, inl))
    return new, changed


# (가)·(1) 항목은 뒤에 공백이 올 때만 표식으로 본다("(가)에 알맞은 수는?"처럼 조사가 붙으면 문장의 이어짐이다)
_MARK = re.compile(r"^\s*(?:[ㄱ-ㅎ]\s*[.．]|\(\s*단|<\s*보기\s*>\s*$|\(\s*(?:[가-하]|\d{1,2})\s*\)(?=\s))")
_END = re.compile(r"[.?!)\]”’\"'…]\s*$")
# 따옴표로 시작해 따옴표로 끝나는 줄은 따로 인쇄된 인용문(명제 등)이라 앞 문장에 잇지 않는다
_QUOTED_LINE = re.compile(r"^\s*[‘'“\"].*[’'”\"]\s*$", re.S)


def _plain(inl): return "".join(i["v"] if i["t"] == "text" else "§" for i in inl)


def _open_bracket_end(inl):
    """마지막 조각이 짝 없는 여는 괄호로 끝나는 수식인가(`n^2=3(`)."""
    last = inl[-1]
    if last.get("t") != "math":
        return False
    latex = (last.get("latex") or "").rstrip()
    return latex.endswith(("(", "[")) and (len(latex) - 1) in _unmatched(latex)


def _starts_blank(inl):
    first = inl[0]
    if first.get("t") == "blank":
        return True
    return (first.get("t") == "math" and (first.get("latex") or "").strip() in ("\\Box", "\\square", "□")) or \
        (first.get("t") == "text" and (first.get("v") or "").strip() == "□")


def _merge_paragraphs(paras):
    """사진의 줄 끝에서 쪼개진 문단을 잇는다. 앞 문단이 한글 낱말로 끝나(문장이 안 끝남) 마지막 조각이 text이고,
    뒤 문단이 보기 기호(ㄱ.)·(단,·<보기> 제목·(가)·(1) 항목으로 시작하지 않고 수식만 있는 줄도 아니면 한 문단으로 합친다."""
    out, n = [], 0
    for p in paras:
        if out and is_para(out[-1]) and is_para(p):
            prev, cur = out[-1]["inlines"], p["inlines"]
            pt, ct = _plain(prev), _plain(cur)
            math_only = not ct.replace("§", "").strip()   # 가운데 놓인 식 한 줄
            if prev and cur and _open_bracket_end(prev) and _starts_blank(cur):   # `3(` 줄 다음에 빈칸이 온 것은 한 줄이다
                out[-1]["inlines"] = _merge(prev + cur); n += 1
                continue
            if prev and cur and prev[-1]["t"] == "text" and pt.strip() and not _END.search(pt) and not _MARK.match(ct) \
                    and not math_only and not _BRACKET_TITLE.match(ct.strip()) and not _QUOTED_LINE.match(ct):   # [활동 방법]처럼 대괄호만 있는 줄은 제목이라 잇지 않는다
                out[-1]["inlines"] = _merge(prev + [_t(" ")] + cur); n += 1
                continue
        out.append(p)
    paras[:] = out
    return n


_BRACKET_TITLE = re.compile(r"^\[[^\[\]]{1,20}\]$")


def _merge_bracket_boxes(stem):
    """제목이 둘 다 [준비물]·[활동 방법]처럼 대괄호 모양인 이웃한 상자는 모델이 상자 하나를 쪼갠 것으로 보고 합친다.
    합친 상자의 title은 null이고, 각 제목은 자기 줄(문단)로 넣는다. 한쪽이라도 대괄호 제목이 아니면 건드리지 않는다."""
    def bracket(b):
        return b.get("type") == "box" and bool(_BRACKET_TITLE.match((b.get("title") or "").strip()))

    def lines(b):
        return [{"inlines": [_t(b["title"].strip())]}] + list(b.get("paragraphs") or [])

    out, n, run = [], 0, False   # run: out[-1]이 이미 합쳐진 상자인가
    for blk in stem:
        if out and bracket(blk) and (run or bracket(out[-1])):
            prev = out[-1]
            prev["paragraphs"] = (list(prev.get("paragraphs") or []) if run else lines(prev)) + lines(blk)
            prev["title"] = None
            run = True
            n += 1
            continue
        out.append(blk)
        run = False
    stem[:] = out
    return n


# 논술형 소문항: 줄 앞 번호 (1)·1-1.이 수식 조각으로 들어오면 글로 돌리고, 소문항 배점의 합이 총점과 다르면 uncertain에 남긴다.
_SUBNUM = re.compile(r"^\s*(?:\(\s*\d{1,2}\s*\)|\d{1,2}\s*[-－]\s*\d{1,2}\s*\.?)\s*$")
_SUBPTS = re.compile(r"[(\[（]\s*(\d+(?:\.\d+)?)\s*점\s*[)\]）]")


def _fix_subnumbers(stem):
    n = 0
    for blk in stem:
        inl = blk.get("inlines") if blk.get("type") == "paragraph" else None
        if inl and len(inl) > 1 and inl[0].get("t") == "math" and _SUBNUM.match(inl[0].get("latex") or "") \
                and inl[1].get("t") == "text":
            sep = "" if (inl[1].get("v") or "")[:1].isspace() else " "
            inl[0] = _t(re.sub(r"\s+", "", inl[0]["latex"]) + sep)
            blk["inlines"] = _merge(inl)
            n += 1
    return n


# 배점은 글에 남기지 않는다: 문단 끝의 "(8.0점)" "[4점]" "【4점】"을 지운다. 프롬프트가 지켜지지 않을 때를 위한 안전망이다.
_TAIL_POINTS = re.compile(r"\s*[(\[（【]\s*(\d+(?:\.\d+)?)\s*점\s*[)\]）】]\s*$")


def _strip_tail_points(obj):
    """모든 문단 끝의 배점 표지를 지운다. 소문항 번호가 없는 문제에서 표지가 딱 하나뿐이고 points가 비어 있거나 같은 값이면
    그 값을 points로 옮긴다(소문항 줄의 배점은 옮기지 않고 지우기만 한다). 지운 개수를 돌려준다."""
    # 한 문단에 이어 인쇄된 소문항은 배점 표지 뒤에서 먼저 나눈다(나중 저장 단계의 나누기와 같은 규칙).
    stem = []
    for b in obj.get("stem") or []:
        if b.get("type") == "paragraph":
            pieces = split_sub_questions(b.get("inlines"))
            keep = {k: v for k, v in b.items() if k != "points"} if len(pieces) > 1 else b   # 나누면 소문항 배점은 어느 조각 것인지 알 수 없다
            stem.extend({**keep, "inlines": inl} for inl in pieces)
        else:
            stem.append(b)
    obj["stem"] = stem
    paras = [b for b in stem if b.get("type") == "paragraph"]
    hits = []
    for b in paras:
        inl = b.get("inlines") or []
        if inl and inl[-1].get("t") == "text":
            m = _TAIL_POINTS.search(inl[-1].get("v") or "")
            if m:
                hits.append((b, m))
    if not hits:
        return 0
    has_sub = any(starts_with_sub_head(b.get("inlines")) for b in paras)
    if not has_sub and len(hits) == 1:
        val = float(hits[0][1].group(1))
        if obj.get("points") is None:
            obj["points"] = val
    for blk, m in hits:
        if starts_with_sub_head(blk.get("inlines")):   # 소문항 줄 끝 배점은 그 소문항의 배점으로 옮긴다(to_content가 sub 블록에 싣는다)
            blk.setdefault("points", float(m.group(1)))
        inl = blk["inlines"]
        inl[-1] = {**inl[-1], "v": inl[-1]["v"][:m.start()]}
        if not inl[-1]["v"]:
            inl.pop()
    return len(hits)


def _check_subpoints(obj):
    """소문항 배점((3점)·[2점])이 둘 이상이고 총점(points)이 있는데 합이 다르면 uncertain에 남긴다(읽기 오류 단서). 내용은 남기지 않는다."""
    total = obj.get("points")
    subs = []
    for blk in obj.get("stem") or []:
        if blk.get("type") != "paragraph":
            continue
        if isinstance(blk.get("points"), (int, float)) and blk["points"] > 0:   # 구조로 받은 소문항 배점
            subs.append(float(blk["points"]))
        else:
            subs.extend(float(m.group(1)) for m in _SUBPTS.finditer(_plain(blk.get("inlines") or [])))
    if total is None or len(subs) < 2 or abs(sum(subs) - total) < 1e-6:
        return
    fmt = lambda x: str(int(x)) if float(x).is_integer() else str(x)
    obj.setdefault("uncertain", []).append(
        {"where": "배점", "reason": f"소문항 배점의 합({fmt(sum(subs))})이 총점({fmt(total)})과 다릅니다"})


def _check_table_merges(obj):
    """한 행 전체가 한 칸으로 합쳐진 표(열이 3개 이상)는 uncertain에 남긴다. 합계 줄처럼 선으로 나뉜 칸을 합쳐 읽은 오류 단서다. 내용은 고치지 않는다."""
    k = 0
    for blk in obj.get("stem") or []:
        if blk.get("type") != "table":
            continue
        k += 1
        ncols = max((len(r) for r in blk.get("rows") or []), default=0)
        for r, c, rs, cs in blk.get("merges") or []:
            if rs == 1 and cs == ncols and ncols >= 3:
                obj.setdefault("uncertain", []).append(
                    {"where": f"표 {k}의 {r + 1}행",
                     "reason": "행 전체가 한 칸으로 합쳐졌습니다. 칸 선이 있다면 따로 나뉜 칸인지 확인하세요"})


_DANGLING = re.compile(r"^\s*[과와]\s*같(?:이|은|다|고)")


def _check_dangling(obj):
    """문단이 '과/와 같이'로 시작하면 앞의 말(예: [그림 1])이 빠진 것으로 보고 uncertain에 남긴다. 내용은 고치지 않는다."""
    paras = [b for b in obj.get("stem") or [] if b.get("type") == "paragraph"]
    for b in obj.get("stem") or []:
        if b.get("type") == "box":
            paras += b.get("paragraphs") or []
    if any(_DANGLING.match(_plain(p.get("inlines") or [])) for p in paras):
        obj.setdefault("uncertain", []).append(
            {"where": "본문", "reason": "'과/와 같이'로 시작하는 문단이 있습니다. 앞의 [그림 N] 같은 말이 빠졌는지 확인하세요"})


def normalize_read(obj):
    n = 0
    for _, cont, key in iter_inlines(obj):
        n += _fix_escapes(inlines_of(cont, key))
        cont[key], ch = _fix_inlines(inlines_of(cont, key))
        n += ch
        # 선생님이 자주 고친 모양: 변수 나열·기호와 이름·줄기와 잎·도형 이름·숫자, 그리고 바로 이어진 수식 합치기(맨 끝)
        for fix in (fix_punct_math, merge_paren_relation, split_letter_lists, join_symbol_names, join_stem_leaf, promote_names,
                    merge_adjacent_math):
            cont[key], changed = fix(inlines_of(cont, key))
            n += int(changed)
    n += drop_dup_tail(obj.get("stem") or [])   # 앞 문단 끝에 다음 문단이 통째로 겹쳐 붙은 것
    for blk in obj.get("stem") or []:
        if blk.get("type") == "box":
            n += drop_dup_tail(blk["paragraphs"])
    n += _merge_bracket_boxes(obj.get("stem") or [])
    n += _fix_subnumbers(obj.get("stem") or [])
    n += _merge_paragraphs(obj.get("stem") or [])
    for blk in obj.get("stem") or []:
        if blk.get("type") == "box":
            n += _merge_paragraphs(blk["paragraphs"])
    fixed = fix_blank_labels(obj) + fix_sentence_blanks(obj)   # 빈칸으로 읽힌 (가)·(나) 표식
    if fixed:
        n += fixed
        for _, cont, key in iter_inlines(obj):
            cont[key] = _merge(inlines_of(cont, key))
    _check_subpoints(obj)   # 합 검사는 표지를 지우기 전에 한다
    n += _strip_tail_points(obj)
    _check_dangling(obj)
    _check_table_merges(obj)
    hint = axis_hint(obj)
    if hint:
        obj.setdefault("uncertain", []).append(hint)
    return n
