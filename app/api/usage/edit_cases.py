"""수정 사례 추출(개발자 전용, 읽기 전용). recognized(AI가 읽은 결과)와 content(확인한 결과)를 그 자리에서 비교해
바뀐 구간마다 패턴 이름을 붙인다. 규칙만 쓰고 AI는 쓰지 않는다. 문제 내용이 나오므로 라우터에서 require_developer로만 연다.
패턴: text→blank · blank→text · text→math(글자를 수식으로 감쌈) · math→text · math_split · math_merge · math_boundary(수식과 글자 경계 이동)
      · text_moved(문장이 다른 문단으로 옮겨짐) · space_fix(띄어쓰기만) · points_moved((7.0점) 같은 배점 글을 뺌) · para_split · para_merge · ai_missed(AI가 놓쳐 추가) · ai_extra(AI가 더 읽어 삭제)
      · math_edit · text_edit · mixed_edit(글자·수식 함께 바뀜) · block_type(문단↔상자↔소문항↔표, 상자 제목) · choice_split · choice_merge · choice_edit · other
label은 바뀐 글이 (가)·①·1. 같은 번호·라벨로 시작하는 경우 true(패턴과 별개로 붙는다).
"""
import re
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ...db.models import Problem, Segment
from ..core.serialize import API_PREFIX
from ..problems.edit_stats import _norm
from ..problems.stem_blocks import block_groups, without_figure_blocks

MAX_SCAN = 3000
_SEP = "sep"
_POINTS = re.compile(r"\(\s*\d+(?:\.\d+)?\s*점\s*\)")
_LABEL = re.compile(r"^\s*(?:\([가-힣A-Za-z0-9]{1,2}\)|[①-⑳❶-❿]|\d{1,2}[.)])")


def _view(inl: dict) -> dict:
    t = inl.get("t")
    return {"t": t, "v": _norm(inl.get("v") if t in ("text", "blank") else inl.get("latex")) if t != "image" else ""}


def _stem_tokens(content: dict) -> list[dict]:
    """조각을 순서대로(문단·상자 줄·표 칸 사이에는 구분 표시) 늘어놓는다. 블록 번호·종류를 함께 둔다."""
    out = []
    for bi, block in enumerate(content.get("stem") or []):
        bt = block.get("type") or "paragraph"
        if bi:
            out.append({"t": _SEP, "v": "", "bi": bi, "bt": bt})
        for gi, group in enumerate(block_groups(block)):
            if gi:
                out.append({"t": _SEP, "v": "", "bi": bi, "bt": bt})
            out += [{**_view(i), "bi": bi, "bt": bt} for i in group]
    return out


def _key(tok: dict):
    return (tok["t"], tok["v"])


def _text(toks: list[dict]) -> str:
    return "".join(x["v"] for x in toks if x["t"] != _SEP)


def _show(toks: list[dict]) -> list[dict]:
    return [{"t": x["t"], "v": "¶" if x["t"] == _SEP else x["v"]} for x in toks]


def _piece(x: dict) -> str:
    t = x["t"]
    return "□" if t == "blank" else "¶" if t == _SEP else "[그림]" if t == "image" else f"${x['v']}$" if t == "math" else x["v"]


def _disp(toks: list[dict]) -> str:
    return " ".join(_piece(x) for x in toks)


def _sig(toks: list[dict]) -> str:
    """공백·역슬래시를 뺀 글자+수식 내용. 이것이 같으면 '쪼개고 감싸는 방식만' 바뀐 것이다."""
    return re.sub(r"\s+", "", "".join(x["v"].replace("\\", "") for x in toks if x["t"] in ("text", "math")))


def _lcp(sb: str, sa: str) -> int:
    i, n = 0, min(len(sb), len(sa))
    while i < n and sb[i] == sa[i]:
        i += 1
    return i


def _label_hit(s: str, i: int) -> bool:
    """s가 (가)·①·1. 같은 라벨로 시작하고, 바뀐 곳(i번째 글자부터)이 그 라벨 안인가."""
    m = _LABEL.match(s)
    return bool(m) and i < m.end()


def _empty(toks: list[dict]) -> bool:
    """구분 표시와 빈 글자 조각뿐(보이는 내용이 없음)."""
    return all(x["t"] == _SEP or (x["t"] == "text" and not x["v"].strip()) for x in toks)


def _span(b: list[dict], a: list[dict]) -> dict:
    """앞뒤 공통 부분을 뺀 바뀐 곳. 표시용 문자열(수식은 $…$) 기준."""
    sb, sa = _disp(b), _disp(a)
    i, n = _lcp(sb, sa), min(len(sb), len(sa))
    j = 0
    while j < n - i and sb[-1 - j] == sa[-1 - j]:
        j += 1
    return {"pre": sb[max(0, i - 12):i], "b": sb[i:len(sb) - j], "a": sa[i:len(sa) - j], "post": sb[len(sb) - j:][:12]}


def _kinds(toks: list[dict]) -> Counter:
    return Counter(x["t"] for x in toks)


def _classify(b: list[dict], a: list[dict]) -> tuple[str, dict]:
    """바뀐 구간 하나(before=b, after=a) → (패턴, 덧붙일 값)."""
    kb, ka = _kinds(b), _kinds(a)
    real_b, real_a = [x for x in b if x["t"] != _SEP], [x for x in a if x["t"] != _SEP]
    if not real_b and not real_a:                      # 구분 표시만 바뀜 = 문단 나눔
        return ("para_split" if ka[_SEP] > kb[_SEP] else "para_merge"), {}
    if not real_b:
        return "ai_missed", {}
    if not real_a:
        return ("points_moved" if _POINTS.fullmatch(_text(real_b).strip()) else "ai_extra"), {}
    if ka["blank"] != kb["blank"]:
        return ("text→blank" if ka["blank"] > kb["blank"] else "blank→text"), {}
    sb, sa = _sig(real_b), _sig(real_a)
    if sb == sa:                                       # 내용은 같고 쪼개고 감싸는 방식만 다름
        if ka[_SEP] != kb[_SEP]:
            return ("para_split" if ka[_SEP] > kb[_SEP] else "para_merge"), {}
        if kb["math"] == 0 and ka["math"] > 0:
            return "text→math", {}
        if ka["math"] == 0 and kb["math"] > 0:
            return "math→text", {}
        if ka["math"] != kb["math"]:
            return ("math_split" if ka["math"] > kb["math"] else "math_merge"), {}
        return ("math_boundary" if ka["math"] else "space_fix"), {}
    tb, ta = _text(real_b), _text(real_a)
    if _POINTS.search(tb) and _sig([{"t": "text", "v": _POINTS.sub("", tb)}]) == sa:
        return "points_moved", {}
    chars = lambda: max(len(tb), len(ta)) - sum(  # noqa: E731
        m.size for m in SequenceMatcher(None, tb, ta, autojunk=False).get_matching_blocks())
    types_b, types_a = {x["t"] for x in real_b}, {x["t"] for x in real_a}
    if types_b == types_a == {"math"}:
        return "math_edit", {"chars": chars()}
    if types_b == types_a == {"text"}:
        return "text_edit", {"chars": chars()}
    if "math" in types_b | types_a:
        return "mixed_edit", {}
    return "other", {}


_CTX = 20      # 바뀐 곳 앞뒤로 보여 줄 단위 수(글자 한 자·수식 하나가 한 단위)
_CLIP = 160    # 바뀐 글이 이보다 길면 가운데를 줄인다
_CUT = {"k": "eq", "t": "cut", "v": ""}


def _units(toks: list[dict]) -> list[tuple]:
    """조각을 비교·표시 단위 (종류, 값, 앞에 공백 있었나)로 쪼갠다. 글자는 한 자씩, 수식·빈칸·그림·문단 나눔은 하나씩.
    조각 사이에는 공백을 끼우지 않는다(조각 양 끝 공백은 저장할 때 이미 없어진다)."""
    out: list[tuple] = []
    for x in toks:
        t = x["t"]
        if t == _SEP:
            out.append(("br", "", False))
        elif t in ("math", "blank", "image"):
            out.append((t, (x["v"] or "") if t == "math" else "", False))
        else:
            sp = False
            for ch in x.get("v") or "":
                if ch.isspace():
                    sp = True
                else:
                    out.append(("text", ch, sp))
                    sp = False
    return out


def _emit(segs: list[dict], k: str, units: list[tuple]) -> None:
    buf = ""
    for t, v, sp in units:
        if t == "text":
            buf += (" " if sp else "") + v
            continue
        if buf:
            segs.append({"k": k, "t": "text", "v": buf})
            buf = ""
        segs.append({"k": k, "t": t, "v": v})
    if buf:
        segs.append({"k": k, "t": "text", "v": buf})


def _emit_eq(segs: list[dict], units: list[tuple], first: bool, last: bool) -> None:
    """바뀌지 않은 긴 구간은 바뀐 곳에서 먼 쪽을 ⋯로 줄인다."""
    n = len(units)
    if first and n > _CTX + 3:
        segs.append(dict(_CUT))
        _emit(segs, "eq", units[-_CTX:])
    elif last and n > _CTX + 3:
        _emit(segs, "eq", units[:_CTX])
        segs.append(dict(_CUT))
    elif not first and not last and n > 2 * _CTX + 4:
        _emit(segs, "eq", units[:_CTX])
        segs.append(dict(_CUT))
        _emit(segs, "eq", units[-_CTX:])
    else:
        _emit(segs, "eq", units)


def _segs(b: list[dict], a: list[dict], ctx_src: list[dict], j1: int, j2: int) -> list[dict]:
    """바뀐 곳을 diff 조각 목록 [{k: eq|del|add, t: text|math|blank|image|br|space|cut, v}]으로 만든다.
    글자는 한 자씩, 수식은 하나로 비교하고 공백은 비교에서 뺀다(조각 경계 때문에 생기는 가짜 차이를 막는다).
    내용이 같고 띄어쓰기만 다르면 그때만 공백(space) 차이를 보여 준다. 앞뒤 글은 확인한 쪽(ctx_src)에서 가져온다."""
    ub, ua = _units(b), _units(a)
    pre = _units(ctx_src[max(0, j1 - 6):j1])[-_CTX:]
    post = _units(ctx_src[j2:j2 + 6])[:_CTX]
    ops = SequenceMatcher(None, [(t, v) for t, v, _ in ub], [(t, v) for t, v, _ in ua], autojunk=False).get_opcodes()
    segs: list[dict] = []
    if all(o[0] == "equal" for o in ops):         # 내용은 같고 띄어쓰기만 다름(또는 조각 경계만 다름)
        pairs = list(zip(ub, ua))
        diff_at = [i for i, (x, y) in enumerate(pairs) if x[2] != y[2]]
        lo = max(0, diff_at[0] - _CTX) if diff_at else 0
        hi = min(len(pairs), diff_at[-1] + _CTX + 1) if diff_at else min(len(pairs), 2 * _CTX)
        _emit(segs, "eq", pre)
        if lo > 0:
            segs.append(dict(_CUT))
        for x, y in pairs[lo:hi]:
            if x[2] != y[2]:
                segs.append({"k": "del" if x[2] else "add", "t": "space", "v": " "})
                _emit(segs, "eq", [(y[0], y[1], False)])
            else:
                _emit(segs, "eq", [y])
        if hi < len(pairs):
            segs.append(dict(_CUT))
        _emit(segs, "eq", post)
    else:
        if ops[0][0] == "equal" and ops[0][2] - ops[0][1] > _CTX + 3:
            pre = []
        if ops[-1][0] == "equal" and ops[-1][2] - ops[-1][1] > _CTX + 3:
            post = []
        _emit(segs, "eq", pre)
        for n, (op, i1, i2, k1, k2) in enumerate(ops):
            if op == "equal":
                _emit_eq(segs, ua[k1:k2], n == 0, n == len(ops) - 1)
                continue
            if i2 > i1:
                _emit(segs, "del", ub[i1:i2])
            if k2 > k1:
                _emit(segs, "add", ua[k1:k2])
        _emit(segs, "eq", post)
    out: list[dict] = []
    for s in segs:      # 같은 종류의 글자 조각은 합치고, 너무 긴 바뀐 글은 줄인다
        if s["t"] == "text" and s["k"] != "eq" and len(s["v"]) > _CLIP:
            s = {**s, "v": f"{s['v'][:100]} …({len(s['v']) - 130}자)… {s['v'][-30:]}"}
        if out and s["t"] == "text" and out[-1]["t"] == "text" and out[-1]["k"] == s["k"]:
            out[-1] = {**out[-1], "v": out[-1]["v"] + s["v"]}
        else:
            out.append(s)
    return out


def _join_sep(groups: list[list[dict]]) -> list[dict]:
    """조각 묶음(선택지 항목 등)을 구분 표시를 끼워 한 줄로 잇는다."""
    out: list[dict] = []
    for n, g in enumerate(groups):
        if n:
            out.append({"t": _SEP, "v": ""})
        out += g
    return out


def _case(pattern: str, extra: dict, b: list[dict], a: list[dict], ctx_src: list[dict], j1: int, j2: int) -> dict:
    first = (a or b)[0] if (a or b) else {"bi": 0, "bt": "paragraph"}
    near = lambda xs: " ".join(_piece(x) for x in xs if x["t"] != _SEP)  # noqa: E731
    rb, ra = [x for x in b if x["t"] != _SEP], [x for x in a if x["t"] != _SEP]
    if rb and ra:       # 양쪽에 글이 있으면 바뀐 곳이 라벨 자리일 때만 라벨(예: (가) 삼각형 ODB → $ODB$ 는 라벨이 아니다)
        sb, sa = _disp(rb), _disp(ra)
        i = _lcp(sb, sa)
        is_label = _label_hit(sb, i) or _label_hit(sa, i)
    else:
        is_label = bool(_LABEL.match(_text(b)) or _LABEL.match(_text(a)))
    return {"pattern": pattern, "where": f"stem/{first['bi']}", "block": first["bt"],
            "label": is_label,
            "before": _show(b), "after": _show(a), "segs": _segs(b, a, ctx_src, j1, j2),
            "ctx_before": near(ctx_src[max(0, j1 - 3):j1]), "ctx_after": near(ctx_src[j2:j2 + 3]),
            "diff": _span([x for x in b if x["t"] != _SEP], [x for x in a if x["t"] != _SEP]) if (b and a) else None, **extra}


_MIN_MOVE = 6   # 옮겨졌다고 볼 글의 최소 길이(공백·기호 뺀 글자 수). 짧으면 우연히 같을 수 있다


def _sg(s: str) -> str:
    """표시용 문자열에서 공백·역슬래시·$·¶를 뺀 비교용 문자열."""
    return re.sub(r"[\s\\$¶]+", "", s)


def _rm_add(b: list[dict], a: list[dict]) -> tuple[str, str]:
    """바뀐 구간에서 (없어진 글, 생긴 글)의 비교용 문자열. 양쪽에 글이 있으면 앞뒤 공통 부분은 뺀다."""
    rb, ra = [x for x in b if x["t"] != _SEP], [x for x in a if x["t"] != _SEP]
    if rb and ra:
        d = _span(rb, ra)
        return _sg(d["b"]), _sg(d["a"])
    return _sg(_disp(rb)), _sg(_disp(ra))


def _pair_moves(sg: list[tuple[str, str]]) -> dict[int, int]:
    """글만 없어진 구간(출발)과, 그 글이 생긴 구간(도착)을 짝짓는다. {출발 번호: 도착 번호}."""
    out: dict[int, int] = {}
    used: set[int] = set()
    for i, (r_i, a_i) in enumerate(sg):
        if a_i or len(r_i) < _MIN_MOVE or i in used:
            continue
        for j, (r_j, a_j) in enumerate(sg):
            if j != i and j not in used and r_i in a_j and r_i not in r_j:
                out[i] = j
                used.update((i, j))
                break
    return out


def _find_run(a: list[dict], s: str) -> tuple[int, int] | None:
    """a에서 내용(비교용 문자열)이 s와 정확히 같은 연속 조각 구간 [i, j). 조각 경계와 안 맞으면 None."""
    for i in range(len(a)):
        if a[i]["t"] == _SEP:
            continue
        acc = ""
        for j in range(i, len(a)):
            if a[j]["t"] != _SEP:
                acc += _sg(_piece(a[j]))
            if not s.startswith(acc):
                break
            if acc == s and a[j]["t"] != _SEP:
                return i, j + 1
    return None


def _residual(b: list[dict], a: list[dict], moved: str, rm_add: tuple[str, str]):
    """도착한 쪽에서 옮겨 온 글을 뺀 나머지 변경 (b, a). 남은 변경이 없으면 None."""
    run = _find_run(a, moved)
    if run:
        a2 = a[:run[0]] + a[run[1]:]
        return None if [_key(x) for x in a2] == [_key(x) for x in b] else (b, a2)
    r_j, a_j = rm_add
    return None if a_j.replace(moved, "", 1) == r_j else (b, a)


def _moved_case(b: list[dict], a: list[dict], ctx_src: list[dict], j1: int, j2: int, dest: list[dict],
                dest_op: tuple[list[dict], list[dict], int, int] | None = None) -> dict:
    """문장이 다른 문단으로 옮겨진 것: 출발 쪽 사례 하나로 보여 주고 where에 '출발 → 도착'을 적는다.
    dest_op=(도착 쪽 before, after, j1, j2)가 있으면 도착 쪽 diff를 moved_to {where, block, segs}로 함께 준다."""
    c = _case("text_moved", {}, b, a, ctx_src, j1, j2)
    rb, ra = [x for x in b if x["t"] != _SEP], [x for x in a if x["t"] != _SEP]
    d = c["diff"] or {"pre": "", "post": ""}
    c["diff"] = {"pre": d["pre"], "b": _span(rb, ra)["b"] if (rb and ra) else _disp(rb), "a": "", "post": d["post"]}
    c["where"] = f"{c['where']} → stem/{dest[0]['bi']}" if dest else c["where"]
    if dest_op:
        dc = _case("text_moved", {}, dest_op[0], dest_op[1], ctx_src, dest_op[2], dest_op[3])
        c["moved_to"] = {"where": dc["where"], "block": dc["block"], "segs": dc["segs"]}
    return c


def _stem_cases(sa: list[dict], sb: list[dict]) -> list[dict]:
    ops = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, [_key(x) for x in sa], [_key(x) for x in sb], autojunk=False).get_opcodes():
        if op == "equal":
            continue
        b, a = sa[i1:i2], sb[j1:j2]
        if _empty(b) and _empty(a) and sum(x["t"] == _SEP for x in b) == sum(x["t"] == _SEP for x in a):
            continue   # 양쪽 다 보이는 내용이 없는 차이(빈 글자 조각)는 사례가 아니다
        ops.append((b, a, j1, j2))
    sg = [_rm_add(b, a) for b, a, _, _ in ops]
    moves = _pair_moves(sg)
    dests = set(moves.values())
    out = []
    for k, (b, a, j1, j2) in enumerate(ops):
        if k in dests:
            continue   # 도착 쪽은 출발 쪽에서 함께 처리한다
        if k in moves:
            db, da, dj1, dj2 = ops[moves[k]]
            out.append(_moved_case(b, a, sb, j1, j2, da or db, (db, da, dj1, dj2)))
            res = _residual(db, da, sg[k][0], sg[moves[k]])   # 옮겨 온 글 말고 도착 쪽에서 더 바뀐 것
            if res:
                pattern, extra = _classify(*res)
                out.append(_case(pattern, extra, res[0], res[1], sb, dj1, dj2))
            continue
        pattern, extra = _classify(b, a)
        out.append(_case(pattern, extra, b, a, sb, j1, j2))
    return out


def problem_cases(recognized: dict, content: dict) -> list[dict]:
    """문제 하나의 수정 사례 목록(바뀐 구간마다 하나)."""
    ra, cb = without_figure_blocks(recognized or {}), without_figure_blocks(content or {})   # 그림 자리표시는 글 비교에서 뺀다
    out = []
    sa, sb = _stem_tokens(ra), _stem_tokens(cb)
    out += _stem_cases(sa, sb)
    blk = lambda c: [((b.get("type") or "paragraph"), _norm(b.get("title")) if b.get("type") == "box" else "")  # noqa: E731
                     for b in c.get("stem") or []]
    ba, bb = blk(ra), blk(cb)

    def _label(c: dict, keys: list, i: int) -> dict:
        t, title = keys[i]
        pv = _disp([x for g in block_groups((c.get("stem") or [])[i]) for x in [_view(k) for k in g]])[:30]
        return {"t": "block", "v": f"{t}{':' + title if title else ''} {pv}".strip()}

    for op, i1, i2, j1, j2 in SequenceMatcher(None, ba, bb, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        if op in ("insert", "delete") and all(t in ("paragraph", "sub") for t, _ in ba[i1:i2] + bb[j1:j2]):
            continue   # 문단 하나가 늘거나 줄어든 것은 위 조각 비교(para_split·ai_missed 등)가 이미 알린다
        bef, aft = [_label(ra, ba, i) for i in range(i1, i2)], [_label(cb, bb, j) for j in range(j1, j2)]
        out.append({"pattern": "block_type", "where": f"stem/{j1}", "block": (bb[j1][0] if j1 < len(bb) else ""),
                    "label": False, "before": bef, "after": aft, "ctx_before": "", "ctx_after": "", "diff": None,
                    "segs": _segs(_join_sep([[x] for x in bef]), _join_sep([[x] for x in aft]), [], 0, 0)})
    ia = [[_view(i) for i in (it or [])] for it in (ra.get("choices") or {}).get("items") or []]
    ib = [[_view(i) for i in (it or [])] for it in (cb.get("choices") or {}).get("items") or []]
    ka, kb = [tuple((x["t"], x["v"]) for x in it) for it in ia], [tuple((x["t"], x["v"]) for x in it) for it in ib]
    for op, i1, i2, j1, j2 in SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        pattern = "choice_split" if (j2 - j1) > (i2 - i1) else "choice_merge" if (j2 - j1) < (i2 - i1) else "choice_edit"
        flat = lambda items: [x for it in items for x in it]  # noqa: E731
        out.append({"pattern": pattern, "where": f"choices/{j1}", "block": "choices",
                    "label": bool(_LABEL.match(_text(flat(ia[i1:i2]))) or _LABEL.match(_text(flat(ib[j1:j2])))),
                    "before": _show(flat(ia[i1:i2])), "after": _show(flat(ib[j1:j2])), "ctx_before": "", "ctx_after": "", "diff": None,
                    "segs": _segs(_join_sep(ia[i1:i2]), _join_sep(ib[j1:j2]), [], 0, 0)})
    for i, c in enumerate(out):
        c["idx"] = i   # 이 문제 사례 목록에서의 자리(선생님 실수로 제외할 때 쓴다. 문제가 바뀌면 표시도 함께 풀린다)
    return out


def _state(stored: dict | None, updated_at: datetime) -> tuple[set[str], set[int], set[int]]:
    """(반영 완료 패턴=옛 방식, 선생님 실수로 제외한 사례 idx, 반영 완료한 사례 idx).
    표시한 뒤 문제가 다시 바뀌었으면(updated_at이 달라졌으면) 모두 없던 것으로 본다."""
    if not stored or stored.get("stamp") != updated_at.isoformat():
        return set(), set(), set()
    return set(stored.get("patterns") or []), set(stored.get("ignored") or []), set(stored.get("done") or [])


def _live(stored: dict | None, updated_at: datetime) -> tuple[set[str], set[int]]:
    """(반영 완료 패턴, 선생님 실수로 제외한 사례 idx)."""
    pats, ign, _ = _state(stored, updated_at)
    return pats, ign


def resolved_patterns(stored: dict | None, updated_at: datetime) -> set[str]:
    return _state(stored, updated_at)[0]


def _pack(updated_at: datetime, pats: set[str], ign: set[int], done: set[int] = frozenset()) -> dict | None:
    if not (pats or ign or done):
        return None
    out = {"stamp": updated_at.isoformat(), "patterns": sorted(pats), "ignored": sorted(ign)}
    if done:
        out["done"] = sorted(done)
    return out


def apply_resolved(stored: dict | None, updated_at: datetime, patterns: list[str], resolved: bool) -> dict | None:
    """패턴 단위(옛 방식). 같은 문제의 그 패턴 사례가 모두 걸린다."""
    pats, ign, done = _state(stored, updated_at)
    return _pack(updated_at, pats | set(patterns) if resolved else pats - set(patterns), ign, done)


def apply_done(stored: dict | None, updated_at: datetime, idxs: list[int], resolved: bool,
               pattern_of: dict[int, str] | None = None) -> dict | None:
    """사례(idx) 단위 반영 완료. 옛 방식으로 표시된 패턴이 있으면 pattern_of(idx→패턴)로 사례 단위로 풀어 옮긴다."""
    pats, ign, done = _state(stored, updated_at)
    if pats and pattern_of is not None:
        done |= {i for i, p in pattern_of.items() if p in pats}
        pats = set()
    return _pack(updated_at, pats, ign, done | set(idxs) if resolved else done - set(idxs))


def apply_ignored(stored: dict | None, updated_at: datetime, idxs: list[int], ignored: bool) -> dict | None:
    pats, ign, done = _state(stored, updated_at)
    return _pack(updated_at, pats, ign | set(idxs) if ignored else ign - set(idxs), done)


def _mark(session: Session, items: list, change) -> int:
    rows = session.execute(select(Problem.id, Problem.updated_at, Problem.edit_resolved).where(
        Problem.id.in_([i.problem_id for i in items]), Problem.deleted_at.is_(None), Problem.status == "confirmed")).all()
    cur = {r.id: (r.updated_at, r.edit_resolved) for r in rows}
    n = 0
    for it in items:
        if it.problem_id not in cur:
            continue
        at, stored = cur[it.problem_id]
        cur[it.problem_id] = (at, change(stored, at, it))
        session.execute(update(Problem).where(Problem.id == it.problem_id).values(edit_resolved=cur[it.problem_id][1]))
        n += 1
    session.commit()
    return n


def mark_resolved(session: Session, items: list, resolved: bool) -> int:
    """문제별로 사례(idxs)·패턴(patterns, 옛 방식)을 반영 완료로 표시하거나(resolved=True) 푼다.
    확인한 문제만 대상이고 없는 문제는 건너뛴다."""
    rows = session.execute(select(Problem.id, Problem.updated_at, Problem.edit_resolved, Problem.recognized, Problem.content).where(
        Problem.id.in_([i.problem_id for i in items]), Problem.deleted_at.is_(None), Problem.status == "confirmed")).all()
    cur = {r.id: (r.updated_at, r.edit_resolved, r.recognized, r.content) for r in rows}
    n = 0
    for it in items:
        if it.problem_id not in cur:
            continue
        at, stored, rec, con = cur[it.problem_id]
        if it.patterns:
            stored = apply_resolved(stored, at, it.patterns, resolved)
        if it.idxs:
            pattern_of = None
            if _state(stored, at)[0]:   # 옛 방식 표시가 남아 있으면 사례 단위로 풀어 옮긴다
                pattern_of = {c["idx"]: c["pattern"] for c in problem_cases(rec, con)} if rec is not None else {}
            stored = apply_done(stored, at, it.idxs, resolved, pattern_of)
        cur[it.problem_id] = (at, stored, rec, con)
        session.execute(update(Problem).where(Problem.id == it.problem_id).values(edit_resolved=stored))
        n += 1
    session.commit()
    return n


def mark_ignored(session: Session, items: list, ignored: bool) -> int:
    """문제별로 사례(idx)를 선생님 실수로 제외하거나(ignored=True) 푼다."""
    return _mark(session, items, lambda s, at, it: apply_ignored(s, at, it.idxs, ignored))


def build_cases(session: Session, since: datetime | None, pattern: str | None, prompt: str | None,
                page: int, page_size: int, resolved: str = "hide", origin: str | None = None) -> dict:
    """문제 단위로 묶어 돌려준다. patterns는 prompt로 거른 전체, problems는 pattern을 가진 문제만 page_size개씩(최근 확인순).
    resolved="hide"(기본)면 반영 완료·선생님 실수로 제외한 구간은 patterns·problems 모두에서 뺀다. "all"이면 표시를 달아 함께 준다.
    origin: 칸 출처로 거른다(ai | manual | unknown=출처 기록 없음). 없으면 전체."""
    q = (select(Problem.id, Problem.exam_id, Problem.crop_ref, Problem.recognized, Problem.content, Problem.ocr_meta,
                Problem.updated_at, Problem.edit_resolved, Segment.origin)
         .join(Segment, Segment.id == Problem.segment_id, isouter=True)
         .where(Problem.deleted_at.is_(None), Problem.status == "confirmed", Problem.recognized.is_not(None))
         .order_by(Problem.updated_at.desc()).limit(MAX_SCAN + 1))
    if since:
        q = q.where(Problem.updated_at >= since)   # 최근에 고친(다시 저장한) 문제 기준
    rows = session.execute(q).all()
    truncated = len(rows) > MAX_SCAN
    counts: dict[str, dict] = {}
    matched = []
    resolved_cases = ignored_cases = 0
    for r in rows[:MAX_SCAN]:
        meta = r.ocr_meta or {}
        if prompt and meta.get("prompt") != prompt:
            continue
        if origin and (r.origin or "unknown") != origin:
            continue
        found = problem_cases(r.recognized, r.content)
        done, skip, done_idx = _state(r.edit_resolved, r.updated_at)
        for c in found:
            c["resolved"] = c["pattern"] in done or c["idx"] in done_idx
            c["ignored"] = c["idx"] in skip
        resolved_cases += sum(1 for c in found if c["resolved"])
        ignored_cases += sum(1 for c in found if c["ignored"] and not c["resolved"])
        if resolved == "hide":
            found = [c for c in found if not c["resolved"] and not c["ignored"]]
        for pat in {c["pattern"] for c in found}:
            e = counts.setdefault(pat, {"pattern": pat, "count": 0, "problems": 0, "by_prompt": {}})
            n = sum(1 for c in found if c["pattern"] == pat)
            e["count"] += n
            e["problems"] += 1
            e["by_prompt"][meta.get("prompt") or "?"] = e["by_prompt"].get(meta.get("prompt") or "?", 0) + n
        if found and (not pattern or any(c["pattern"] == pattern for c in found)):
            matched.append({"problem_id": r.id, "exam_id": r.exam_id, "crop_ref": r.crop_ref,
                            "crop_url": f"{API_PREFIX}/usage/edits/crop/{r.crop_ref}" if r.crop_ref else None, "updated_at": r.updated_at,
                            "model": meta.get("model"), "prompt": meta.get("prompt"),
                            "repair_prompt": meta.get("repair_prompt"), "tier": meta.get("tier"), "segment_origin": r.origin, "cases": found})
    start = (page - 1) * page_size
    return {"since": since, "scanned": min(len(rows), MAX_SCAN), "truncated": truncated,
            "patterns": sorted(counts.values(), key=lambda e: -e["count"]), "resolved_cases": resolved_cases, "ignored_cases": ignored_cases,
            "total_problems": len(matched), "page": page, "page_size": page_size,
            "problems": matched[start:start + page_size]}
