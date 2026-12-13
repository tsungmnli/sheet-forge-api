"""상자 2열(ㄱ ㄴ / ㄷ ㄹ): 테두리 없는 표로 내고 번호는 칸 순서로 잇는다."""
from app.export.hwpx.builders import TablePart, _box_spec
from app.export.hwpx.report import ExportReport
from app.recognition.llm.read import parse_read_json


def _block(cols):
    paras = [{"inlines": [{"t": "text", "v": f"{m}. 값 {m}"}]} for m in "ㄱㄴㄷㄹㅁ"]
    return {"type": "box", "title": "<보기>", "paragraphs": paras, "cols": cols}


def test_two_cols_table_keeps_list_numbering():
    box = _box_spec(_block(2), 0, "p1", ExportReport(), None).parts[0]
    table = box.lines[0][0]
    assert isinstance(table, TablePart) and len(table.rows) == 3 and table.rows[2][1] == []
    assert table.cell_lists[0][0][0] and table.cell_lists[0][0] == table.cell_lists[2][0]
    assert box.line_lists == []


def test_one_col_unchanged():
    box = _box_spec(_block(None), 0, "p1", ExportReport(), None).parts[0]
    assert len(box.lines) == 5


def test_read_keeps_cols():
    txt = ('{"stem":[{"type":"box","title":"<보기>","cols":2,"paragraphs":[{"inlines":[{"t":"text","v":"ㄱ. 가"}]},'
           '{"inlines":[{"t":"text","v":"ㄴ. 나"}]}]}],"choices":null,"figures":[]}')
    assert parse_read_json(txt)["stem"][0]["cols"] == 2
