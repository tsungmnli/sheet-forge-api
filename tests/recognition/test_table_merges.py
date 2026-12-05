"""표 칸 합치기(merges): 검사 규칙, 읽기 파싱, 저장 모양 (LLM 호출 없음)."""
from app.api.problems.stem_blocks import normalize_block
from app.recognition.llm.read import _block
from app.recognition.llm.content import to_content
from app.table_merges import clean_merges


def _c(s):
    return [{"t": "text", "v": s, "latex": None}] if s else []


def _grid():
    # 3행 3열. (0,0)이 세로 2칸, (0,1)이 가로 2칸으로 합쳐진 모양
    return [[_c("A"), _c("B"), []], [[], _c("x"), _c("y")], [_c("p"), _c("q"), _c("r")]]


def test_clean_merges_keeps_valid_and_drops_bad():
    rows = _grid()
    ok, dropped = clean_merges(rows, [[0, 0, 2, 1], [0, 1, 1, 2]])
    assert ok == [[0, 0, 2, 1], [0, 1, 1, 2]] and dropped == 0
    bad = [[0, 0, 1, 1], [0, 0, 9, 1], [0, 2, 1, 2], [-1, 0, 2, 1], [0, 0, 2], "x", [0, 0, True, 1]]
    assert clean_merges(rows, bad) == ([], len(bad))
    assert clean_merges(rows, [[0, 0, 2, 1], [1, 0, 1, 2]])[1] == 1   # 겹침
    assert clean_merges(rows, [[1, 1, 1, 2]])[1] == 1                 # 덮인 칸(1,2)에 글이 있다 -> 버림
    assert clean_merges(rows, None) == ([], 0)


def test_read_block_parses_merges():
    b = _block({"type": "table", "rows": [[_c("A"), _c("B")], [[], _c("x")]], "merges": [[0, 0, 2, 1], [5, 5, 2, 2]]})
    assert b["merges"] == [[0, 0, 2, 1]]
    plain = _block({"type": "table", "rows": [[_c("A")]]})
    assert "merges" not in plain


def test_normalize_block_keeps_valid_merges_only():
    def bad(msg):
        return ValueError(msg)
    blk = {"type": "table", "rows": [[_c("A"), _c("B")], [[], _c("x")]], "merges": [[0, 0, 2, 1], [0, 0, 1, 2]]}
    out = normalize_block(blk, bad)
    assert out["merges"] == [[0, 0, 2, 1]]
    out = normalize_block({"type": "table", "rows": [[_c("A")]], "merges": [[0, 0, 1, 1]]}, bad)
    assert "merges" not in out

# ---- 표 제목(caption) ----
def _cap_cell(s):
    return [{"t": "text", "v": s, "latex": None}]


def test_caption_read_content_and_walk():
    from app.api.problems.stem_blocks import block_groups, iter_stem_inlines
    from app.recognition.llm.blocks import inline_at, iter_inlines
    cap = [{"t": "text", "v": "통학 시간 (", "latex": None}, {"t": "math", "v": None, "latex": "1 | 2"}]
    b = _block({"type": "table", "rows": [[_cap_cell("A")]], "caption": cap})
    assert [i["t"] for i in b["caption"]] == ["text", "math"]
    assert "caption" not in _block({"type": "table", "rows": [[_cap_cell("A")]], "caption": []})
    obj = {"stem": [b], "choices": None}
    assert [i["t"] for i in to_content(obj)["stem"][0]["caption"]] == ["text", "math"]
    poss = [p for p, _, _ in iter_inlines(obj)]
    assert poss[0].get("cap") is True and "r" in poss[1]
    assert inline_at(obj, dict(poss[0], inline=1))["t"] == "math"
    assert [p for p, _ in iter_stem_inlines({"stem": [b]})][0] == "stem/0/caption/0"
    assert len(list(block_groups(b))) == 2   # 표 제목 + 칸 하나


def test_normalize_block_keeps_caption():
    blk = {"type": "table", "rows": [[_cap_cell("A")]], "caption": _cap_cell("제목")}
    assert normalize_block(blk, ValueError)["caption"] == _cap_cell("제목")
    assert "caption" not in normalize_block({"type": "table", "rows": [[_cap_cell("A")]], "caption": []}, ValueError)

def test_whole_row_merge_is_flagged_not_changed():
    from app.recognition.llm.repair import normalize_read
    rows = [[_c("a"), _c("b"), _c("c")], [_c("합계"), [], []]]
    obj = {"stem": [{"type": "table", "rows": rows, "merges": [[1, 0, 1, 3]]}], "choices": None}
    normalize_read(obj)
    assert obj["stem"][0]["merges"] == [[1, 0, 1, 3]]
    assert obj["uncertain"][0]["where"] == "표 1의 2행"
    ok = {"stem": [{"type": "table", "rows": rows, "merges": [[0, 0, 2, 1]]}], "choices": None}
    normalize_read(ok)
    assert not ok.get("uncertain")

# ---- 음영(shade) ----
def test_clean_shade():
    from app.table_merges import clean_shade
    rows = [[_c("a"), _c("b")], [_c("c"), _c("d")]]
    assert clean_shade(rows, {"rows": [1, 0, 0], "cols": [1]}) == ({"rows": [0, 1], "cols": [1]}, 0)
    assert clean_shade(rows, {"rows": [5, -1, True, "x"], "cols": []}) == (None, 4)
    assert clean_shade(rows, None) == (None, 0) and clean_shade(rows, [1]) == (None, 1)
    assert clean_shade(rows, {"cols": [0]}) == ({"cols": [0]}, 0)


def test_shade_survives_read_content_and_normalize():
    rows = [[_c("A"), _c("B")], [_c("x"), _c("y")]]
    b = _block({"type": "table", "rows": rows, "shade": {"rows": [0], "cols": [9]}})
    assert b["shade"] == {"rows": [0]}
    assert to_content({"stem": [b], "choices": None})["stem"][0]["shade"] == {"rows": [0]}
    assert normalize_block(dict(b), ValueError)["shade"] == {"rows": [0]}
    assert "shade" not in _block({"type": "table", "rows": rows})

