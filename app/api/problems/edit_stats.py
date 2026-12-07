"""B5-4a: 확인 시 고친 조각 수 세기(설계 12장). DB 없음.
recognized(기계가 읽은 결과)와 content(선생님이 확인한 내용)를 조각 단위로 비교한다.
- stem: 문단 안의 text·math 조각을 순서대로 늘어놓고(문단 사이에는 구분 표시) 비교한다. 바뀐 구간마다 종류별로 센다.
- choices: 선택지 하나를 한 조각으로 보고 비교한다.
- 수식↔글자 전환 횟수(converted)도 센다. 바뀐 구간 안에서 수식이 줄고 글자가 는 만큼(반대도 같게)이며, 대략적인 값이다.
- 결과는 숫자뿐이다(문제 내용·글자 없음). 공백 차이는 같은 것으로 본다.
- 그림은 서버가 관리하고 recognized에 없어 세지 않는다."""
from collections import Counter
from difflib import SequenceMatcher

from .stem_blocks import block_groups, without_figure_blocks

KINDS = ("text", "math", "choices", "paragraphs")   # 화면에 나오는 종류(그대로)
EXTRA = ("blank", "image", "blocks")                  # 화면 밖 집계: 빈칸·그림 조각, 블록 구조(종류·상자 제목) 바뀜
ALL_KINDS = KINDS + EXTRA
_PARA = "paragraphs"


def _norm(s) -> str:
    return " ".join((s or "").split())


def _tok(inl: dict):
    t = inl.get("t")
    return (t, _norm(inl.get("v") if t in ("text", "blank") else inl.get("latex")))


def _stem_tokens(content: dict) -> list:
    out = []
    for bi, block in enumerate(content.get("stem") or []):
        if bi:
            out.append((_PARA, ""))
        for gi, group in enumerate(block_groups(block)):   # 문단은 묶음 하나, 상자는 줄마다, 표는 칸마다
            if gi:
                out.append((_PARA, ""))
            out += [_tok(i) for i in group]
    return out


def _choice_keys(content: dict) -> list:
    items = (content.get("choices") or {}).get("items") or []
    return [tuple(_tok(i) for i in (item or [])) for item in items]


def _diff(a: list, b: list, kind_of, conv: Counter | None = None) -> Counter:
    edited = Counter()
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        ca = Counter(kind_of(x) for x in a[i1:i2])
        cb = Counter(kind_of(x) for x in b[j1:j2])
        kinds = set(ca) | set(cb)
        if ca["blank"] != cb["blank"]:   # 글자↔빈칸으로 바뀐 구간은 글자가 아니라 빈칸으로만 센다
            kinds.discard("text")
        for k in kinds:
            edited[k] += max(ca[k], cb[k])
        if conv is not None:   # 같은 구간에서 수식이 글자로, 글자가 수식으로 바뀐 만큼
            conv["math_to_text"] += min(ca["math"], cb["text"])
            conv["text_to_math"] += min(ca["text"], cb["math"])
    return edited


def _block_keys(content: dict) -> list:
    """블록 종류(문단·소문항·상자·표)와 상자 제목. 글이 같아도 종류가 바뀌면 달라진다."""
    return [((b.get("type") or "paragraph"), _norm(b.get("title")) if b.get("type") == "box" else "")
            for b in content.get("stem") or []]


def count_edits(recognized: dict, content: dict) -> dict:
    ra, cb = without_figure_blocks(recognized or {}), without_figure_blocks(content or {})   # 그림 자리표시는 글 비교에서 뺀다
    sa, sb = _stem_tokens(ra), _stem_tokens(cb)
    conv = Counter()
    edited = _diff(sa, sb, lambda x: x[0], conv)
    total = Counter(x[0] for x in sa)
    xa, xb = _choice_keys(ra), _choice_keys(cb)
    edited.update(_diff(xa, xb, lambda x: "choices"))
    total["choices"] = len(xa)
    ba, bb = _block_keys(ra), _block_keys(cb)
    edited["blocks"] = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2
                           in SequenceMatcher(None, ba, bb, autojunk=False).get_opcodes() if op != "equal")
    total["blocks"] = len(ba)
    shape = lambda c: {k: int(c.get(k, 0)) for k in ALL_KINDS}  # noqa: E731 - 키 모양을 항상 같게
    return {"edited": shape(edited), "of": shape(total),
            "converted": {k: int(conv.get(k, 0)) for k in ("math_to_text", "text_to_math")}}
