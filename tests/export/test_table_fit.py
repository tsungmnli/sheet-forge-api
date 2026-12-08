"""좁은 표: 칸 여백을 줄이고 단 사이 간격의 절반까지 넓혀 짧은 글이 한 줄에 들어간다."""
from app.export.hwpx.builders import _fit_table

COL_W, GAP = 24378, 2268   # 2단 기본값
TOTAL, MAX_W = COL_W - 1134, COL_W + GAP // 2 - 85


def test_wide_table_extends_into_gap_without_crossing_middle():
    base = [4.5] + [3.0] * 8   # 머리글 열 + "둥글다" 8열
    size, widths, pad = _fit_table(base, TOTAL, MAX_W, 1000)
    assert (size, pad, sum(widths)) == (800, 0, MAX_W)
    assert sum(widths) < COL_W + GAP // 2
    assert all(w - 2 * pad >= 3 * size for w in widths[1:])


def test_comfortable_table_is_unchanged():
    size, widths, pad = _fit_table([4.0, 3.0, 3.0], TOTAL, MAX_W, 1000)
    assert (size, pad, sum(widths)) == (1000, 510, TOTAL)
