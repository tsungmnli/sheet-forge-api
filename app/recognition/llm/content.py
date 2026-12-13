"""B5-3b-1: 읽기 결과(read_crop의 정규화 결과) -> REST content 계약 (설계 6.3). 순수 함수, LLM 호출 없음.
- stem 문단에 type="paragraph"를 붙이고, 조각의 null 필드를 지운다(text는 t·v만, math는 t·latex만).
- stem의 box·table 블록은 type을 유지하고 조각을 같은 방식으로 정리한다. 저장 때 API가 하는 정리를 여기서 미리 한다: 상자 title이 없으면 빈 문자열(제목 없는 상자), 20자 넘으면 자르고, 표는 짧은 행을 빈 칸으로 채워 직사각형으로 만든다.
- 상자 30줄, 표 40행×12열을 넘는 부분은 자른다(읽기 단계에서 걸러야 저장이 거절되지 않는다). 잘린 블록 수는 count_clamped가 센다.
- stem 본문 문단의 글 조각 안 줄바꿈(\\n)은 공백으로 잇는다: 사진에서 줄이 바뀐 것은 문장이 이어진 것이라서 줄바꿈이 필요 없다. 목록 표식(1. (i) 가.)으로
  시작하는 문단은 뜻 있는 줄바꿈이 있을 수 있어 그대로 두고, 표·상자·선택지는 건드리지 않는다. 읽기 결과를 저장하는 이 자리에서만 하므로 사용자가 편집기에서 넣은 줄바꿈은 지워지지 않는다.
- choices는 문단 배열 -> {"items": [조각 배열, ...], "layout": "auto"}. 선택지가 없으면 None.
- figures는 여기서 다루지 않는다. 크롭 좌표를 보정본 좌표로 바꾸고 그림 항목을 만드는 일은 이후 단계이며, 지금은 빈 목록이다.
- 입력은 바꾸지 않는다."""
import re

from ...export.hwpx.list_marker import detect_list_item, fold_paren_roman
from ...sub_questions import paragraph_to_blocks
from ...table_merges import clean_merges, clean_shade
from .styles import styled


def _inline(i: dict) -> dict:
    if i["t"] == "math":
        return {"t": "math", "latex": i["latex"]}
    if i["t"] == "blank":
        return {"t": "blank", "v": i["v"]}
    return styled({"t": "text", "v": i["v"]}, i)


def _inlines(p: dict) -> list:
    # (i) (ii) 같은 번호 표식이 `(` 글 + 수식 i + `)` 글로 쪼개져 읽히면 글 `(i)`로 합친다(내보내기도 같은 규칙으로 한 번 더 본다)
    return fold_paren_roman([_inline(i) for i in p["inlines"]])


_SOFT_BREAK = re.compile(r"[ \t]*(?:\r\n|\r|\n)[ \t]*")


def _flatten_soft_breaks(inlines: list) -> list:
    """본문 문단의 글 조각 안 줄바꿈을 공백 한 칸으로 잇는다(문단 맨 앞·끝에 걸린 것은 지운다).
    목록 표식으로 시작하는 문단은 그대로 둔다. 입력은 바꾸지 않는다."""
    if detect_list_item(inlines):
        return inlines
    out, last = [], len(inlines) - 1
    for k, il in enumerate(inlines):
        v = il.get("v") if il.get("t") == "text" else None
        if not isinstance(v, str) or not _SOFT_BREAK.search(v):
            out.append(il)
            continue
        w = _SOFT_BREAK.sub(" ", v)
        if k == 0:
            w = w.lstrip()
        if k == last:
            w = w.rstrip()
        if w:
            out.append({**il, "v": w})
    return out or inlines


# app/api/stem_blocks.py의 한계와 같다(어긋나면 tests/recognition/test_b5_content_limits.py가 잡는다).
MAX_TITLE, MAX_BOX_LINES, MAX_TABLE_ROWS, MAX_TABLE_COLS = 20, 30, 40, 12


def _block(b: dict) -> dict:
    t = b.get("type", "paragraph")
    if t == "box":
        title = (b.get("title") or "").strip()[:MAX_TITLE].strip()   # 없으면 "" = 제목 없는 상자
        out = {"type": "box", "title": title,
               "paragraphs": [{"inlines": _inlines(p)} for p in b["paragraphs"][:MAX_BOX_LINES]]}
        if b.get("cols") in (2, 3):   # 사진의 항목 열 수(2열·3열). 그 밖의 값은 버린다
            out["cols"] = int(b["cols"])
        return out
    if t == "table":
        rows = [[[_inline(i) for i in cell] for cell in row[:MAX_TABLE_COLS]] for row in b["rows"][:MAX_TABLE_ROWS]]
        width = max((len(r) for r in rows), default=0)
        for r in rows:
            r.extend([] for _ in range(width - len(r)))   # 빈 칸 = 빈 조각 목록
        out = {"type": "table", "rows": rows}
        cap = [_inline(i) for i in b.get("caption") or []]
        if cap:
            out["caption"] = cap
        merges, _ = clean_merges(rows, b.get("merges"))   # 한계로 잘린 행·열 밖으로 나간 묶음은 버린다
        if merges:
            out["merges"] = merges
        shade, _ = clean_shade(rows, b.get("shade"))
        if shade:
            out["shade"] = shade
        if b.get("diagonal") is True and width:
            out["diagonal"] = True   # 왼쪽 위 대각선 머리글 칸
        return out
    return {"type": "paragraph", "inlines": _flatten_soft_breaks(_inlines(b))}


def count_soft_breaks(obj: dict) -> int:
    """to_content가 공백으로 이을 본문 줄바꿈 자리 수(목록 표식 문단·표·상자·선택지는 세지 않는다). 숫자만 센다."""
    n = 0
    for b in obj["stem"]:
        if b.get("type", "paragraph") != "paragraph":
            continue
        il = _inlines(b)
        if detect_list_item(il):
            continue
        n += sum(len(_SOFT_BREAK.findall(i["v"])) for i in il if i.get("t") == "text" and isinstance(i.get("v"), str))
    return n


def count_clamped(obj: dict) -> int:
    """한계를 넘어 to_content가 자르게 되는 상자·표의 수(제목 20자 초과 포함)."""
    n = 0
    for b in obj["stem"]:
        t = b.get("type")
        if t == "box":
            n += len((b.get("title") or "").strip()) > MAX_TITLE or len(b["paragraphs"]) > MAX_BOX_LINES
        elif t == "table":
            n += len(b["rows"]) > MAX_TABLE_ROWS or any(len(r) > MAX_TABLE_COLS for r in b["rows"])
    return int(n)


def to_content(obj: dict) -> dict:
    stem = []
    for b in obj["stem"]:
        blk = _block(b)
        if blk["type"] == "paragraph":   # 소문항(1-1. (2))은 따로 블록(sub)으로 나눈다
            blocks = paragraph_to_blocks(blk["inlines"])
            pts = b.get("points")   # 소문항 줄 끝 배점(repair가 옮겨 둔 값): 소문항 블록 하나일 때만 싣는다
            if len(blocks) == 1 and blocks[0]["type"] == "sub" and isinstance(pts, (int, float)) and not isinstance(pts, bool) and pts > 0:
                blocks[0]["points"] = pts
            stem.extend(blocks)
        else:
            stem.append(blk)
    ch = obj.get("choices")
    choices = {"items": [_inlines(p) for p in ch], "layout": "auto"} if ch else None
    header = _inlines({"inlines": obj.get("choices_header") or []})
    if choices and header:   # 표 모양 선택지의 열 머리글((가) (나) (다)): 문제 글이 아니라 선택지에 속한다
        choices["header"] = header
    return {"stem": stem, "choices": choices, "figures": []}
