"""stem 블록 종류별 모양과 순회 (DB 없음). 문단(paragraph)·소문항(sub)·상자(box)·표(table).

저장 모양:
  {"type":"paragraph", "inlines":[...]}
  {"type":"sub",       "inlines":[...]}   # 소문항 머리(1-1. (2) …). 문단과 모양이 같고, 내보낼 때 위에 간격이 붙는다
  {"type":"box",   "title":"<보기>" | "", "paragraphs":[{"inlines":[...]}, ...]}   # title이 ""이면 제목 없는 상자(조건 상자)
  {"type":"table", "rows":[[[inline, ...], ...], ...], "caption":[inline, ...], "shade":{"rows":[행, ...],"cols":[열, ...]}, "merges":[[행,열,세로,가로], ...]}   # 셀 = 조각 목록(선택지 한 개와 같은 모양), 모든 행의 칸 수가 같다. merges는 선택(칸 합치기, 0부터)
  상자·그림(content.figures[i])에는 선택 필드 caption:[inline, ...], caption_pos:"top"|"bottom", caption_align:"left"|"center"|"right"가 있다(없으면 상자는 위·왼쪽, 그림은 아래·가운데)
  {"type":"figure", "fig":"<그림 id>"}   # 그림 자리표시: 그림을 문단 사이 이 자리에 낸다. 글이 없다. 이 블록이 있는 그림은 placement를 따르지 않는다
조각 위치(path)는 웹이 그 자리로 이동하는 데 쓴다:
  stem/{b}/inlines/{i}  ·  stem/{b}/paragraphs/{p}/inlines/{i}  ·  stem/{b}/rows/{r}/{c}/{i}
"""

from ...table_merges import clean_merges, clean_shade

MAX_BOX_LINES = 30
MAX_TITLE = 20
MAX_TABLE_ROWS = 40
MAX_TABLE_COLS = 12
MAX_CAPTION_INLINES = 20
CAPTION_POS = ("top", "bottom")
CAPTION_ALIGN = ("left", "center", "right")


def clean_caption(src: dict, dst: dict, bad) -> None:
    """src의 caption·caption_pos·caption_align을 검사해 dst에 넣는다(상자 블록·그림 공용). 캡션이 비면 세 키 모두 뺀다.
    위치·정렬이 모르는 값이면 저장하지 않는다(내보낼 때 기본값을 쓴다)."""
    for k in ("caption", "caption_pos", "caption_align"):
        dst.pop(k, None)
    raw = src.get("caption")
    cap = _checked(inline_list(raw), raw, bad)
    if not cap:
        return
    if len(cap) > MAX_CAPTION_INLINES:
        raise bad("캡션 조각이 너무 많아요.")
    dst["caption"] = cap
    if src.get("caption_pos") in CAPTION_POS:
        dst["caption_pos"] = src["caption_pos"]
    if src.get("caption_align") in CAPTION_ALIGN:
        dst["caption_align"] = src["caption_align"]


def inline_list(x) -> list:
    """문단({"inlines":[...]}) 또는 조각 목록 → 조각 목록. 그 밖의 값은 빈 목록."""
    if isinstance(x, dict):
        x = x.get("inlines")
    return x if isinstance(x, list) else []


def block_groups(block: dict):
    """블록 하나의 '글 묶음' 목록: 문단은 하나, 상자는 줄마다, 표는 칸마다. 각 묶음은 조각 목록."""
    t = block.get("type") or "paragraph"
    if t == "figure":
        return   # 그림 자리표시에는 글이 없다
    if t == "box":
        if block.get("caption"):
            yield inline_list(block.get("caption"))
        for p in block.get("paragraphs") or []:
            yield inline_list(p)
    elif t == "table":
        if block.get("caption"):
            yield inline_list(block.get("caption"))
        for row in block.get("rows") or []:
            for cell in row or []:
                yield inline_list(cell)
    else:
        yield inline_list(block.get("inlines"))


def stem_groups(content: dict):
    """(묶음, 구분) 목록. 구분은 묶음 뒤에 평문으로 이을 때 넣을 문자: 문단은 \"\"(기존 동작 유지), 상자·표는 \" \"."""
    for block in content.get("stem") or []:
        sep = "" if (block.get("type") or "paragraph") == "paragraph" else " "
        for g in block_groups(block):
            yield g, sep


def iter_stem_inlines(content: dict):
    """(경로, 조각) 목록 — stem 전체."""
    for bi, block in enumerate(content.get("stem") or []):
        t = block.get("type") or "paragraph"
        if t == "box":
            for ii, inl in enumerate(inline_list(block.get("caption"))):
                yield f"stem/{bi}/caption/{ii}", inl
            for pi, p in enumerate(block.get("paragraphs") or []):
                for ii, inl in enumerate(inline_list(p)):
                    yield f"stem/{bi}/paragraphs/{pi}/inlines/{ii}", inl
        elif t == "table":
            for ii, inl in enumerate(inline_list(block.get("caption"))):
                yield f"stem/{bi}/caption/{ii}", inl
            for ri, row in enumerate(block.get("rows") or []):
                for ci, cell in enumerate(row or []):
                    for ii, inl in enumerate(inline_list(cell)):
                        yield f"stem/{bi}/rows/{ri}/{ci}/{ii}", inl
        else:
            for ii, inl in enumerate(block.get("inlines") or []):
                yield f"stem/{bi}/inlines/{ii}", inl


def _is_whole_fig(il) -> bool:
    return isinstance(il, dict) and il.get("t") == "image" and il.get("fig") is not None and il.get("box") is None


def without_figure_blocks(content: dict) -> dict:
    """그림 자리표시(본문 블록과 상자 안 단독 그림 줄)를 뺀 content. 수정 통계에서 글만 비교할 때 쓴다."""
    stem = content.get("stem") or []
    changed = False
    out = []
    for b in stem:
        if isinstance(b, dict) and b.get("type") == "figure":
            changed = True
            continue
        if isinstance(b, dict) and b.get("type") == "box":
            paras = b.get("paragraphs") or []
            kept = []
            for p in paras:
                inls = inline_list(p)
                if any(_is_whole_fig(il) for il in inls):
                    changed = True
                    rest = [il for il in inls if not _is_whole_fig(il)]
                    if rest:
                        kept.append({"inlines": rest})
                else:
                    kept.append(p)
            if len(kept) != len(paras) or any(a is not b_ for a, b_ in zip(kept, paras)):
                out.append({**b, "paragraphs": kept})
                continue
        out.append(b)
    return {**content, "stem": out} if changed else content


def normalize_block(block: dict, bad) -> dict:
    """box·table 블록을 저장 모양으로 맞춘다(문단이 조각 목록으로 오거나 행이 짧아도 받는다). 모양이 틀리면 bad(메시지)가 던지는 예외.
    paragraph와 알 수 없는 종류는 그대로 둔다(알 수 없는 종류는 내보낼 때 보고된다)."""
    t = block.get("type") or "paragraph"
    if t == "figure":
        fig = block.get("fig")
        if not isinstance(fig, str) or not fig:
            raise bad("그림 자리표시 모양이 올바르지 않아요.")
        return {"type": "figure", "fig": fig}
    if t == "box":
        title = block.get("title")
        if title is None:
            title = ""      # 제목 없는 상자. <보기>를 대신 붙이지 않는다
        if not isinstance(title, str) or len(title) > MAX_TITLE:
            raise bad("상자 제목이 올바르지 않아요.")
        if not title.strip():
            title = ""
        paras = block.get("paragraphs") or []
        if not isinstance(paras, list) or len(paras) > MAX_BOX_LINES:
            raise bad("상자의 줄이 너무 많아요.")
        out = {k: v for k, v in block.items() if k != "inlines"}
        out.update(type="box", title=title, paragraphs=[{"inlines": _checked(inline_list(p), p, bad)} for p in paras])
        clean_caption(block, out, bad)
        return out
    if t == "table":
        rows = block.get("rows") or []
        if not isinstance(rows, list) or len(rows) > MAX_TABLE_ROWS:
            raise bad("표의 행이 너무 많아요.")
        grid = []
        for row in rows:
            if not isinstance(row, list) or len(row) > MAX_TABLE_COLS:
                raise bad("표의 열이 너무 많거나 모양이 올바르지 않아요.")
            grid.append([_checked(inline_list(c), c, bad) for c in row])
        ncols = max((len(r) for r in grid), default=0)
        out = {k: v for k, v in block.items() if k != "inlines"}
        out.update(type="table", rows=[r + [[] for _ in range(ncols - len(r))] for r in grid])
        out.pop("caption", None)
        cap = _checked(inline_list(block.get("caption")), block.get("caption"), bad)
        if cap:
            out["caption"] = cap   # 표 제목
        merges, _ = clean_merges(out["rows"], block.get("merges"))
        out.pop("merges", None)
        if merges:
            out["merges"] = merges   # 모양이 틀린 합치기는 저장하지 않는다(글은 그대로 둔다)
        shade, _ = clean_shade(out["rows"], block.get("shade"))
        out.pop("shade", None)
        if shade:
            out["shade"] = shade
        out.pop("diagonal", None)
        if block.get("diagonal") is True and ncols:
            out["diagonal"] = True   # 왼쪽 위 칸의 대각선 머리글(첫 줄 = 열 이름, 다음 줄 = 행 이름)
        return out
    return block


def _checked(inlines: list, raw, bad) -> list:
    if (isinstance(raw, dict) and raw.get("inlines") is not None and not isinstance(raw["inlines"], list)) \
            or any(not isinstance(i, dict) for i in inlines):
        raise bad("내용 조각 모양이 올바르지 않아요.")
    return inlines
