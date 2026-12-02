"""표 칸 합치기 내보내기: hp:tc의 cellSpan·cellSz, 덮인 칸 생략, 읽기 결과 보존 (한글 없이 XML만 본다)."""
import re

from app.export.hwpx.builders import TablePart
from app.export.hwpx.section import table_xml
from app.recognition.llm.content import to_content


def _xml(merges):
    t = TablePart(rows=[[None] * 3] * 3, col_w=[1000, 2000, 3000], row_h=[100, 200, 300], border_id=1, merges=merges)
    cells = [[f"<hp:p>{r}{c}</hp:p>" for c in range(3)] for r in range(3)]
    return table_xml(1, 1, t, cells)


def test_no_merges_emits_every_cell():
    x = _xml([])
    assert x.count("<hp:tc ") == 9 and x.count('colSpan="1" rowSpan="1"') == 9


def test_merged_cells_emit_origin_only_with_summed_size():
    x = _xml([[0, 0, 2, 1], [0, 1, 1, 2]])
    assert x.count("<hp:tc ") == 9 - 1 - 1   # (1,0)과 (0,2)가 덮인다
    assert '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="2"/><hp:cellSz width="1000" height="300"/>' in x
    assert '<hp:cellAddr colAddr="1" rowAddr="0"/><hp:cellSpan colSpan="2" rowSpan="1"/><hp:cellSz width="5000" height="100"/>' in x
    assert "<hp:p>10</hp:p>" not in x and "<hp:p>02</hp:p>" not in x
    assert re.search(r'rowCnt="3" colCnt="3"', x)


def _export_merged():
    from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
    t = lambda v: [{"t": "text", "v": v}]
    rows = [[t("웹툰 수(편)"), t("1학년"), [], t("2학년"), []],
            [[], t("남"), t("여"), t("남"), t("여")],
            [t("A"), t("1"), t("2"), t("3"), t("4")]]
    merges = [[0, 0, 2, 1], [0, 1, 1, 2], [0, 3, 1, 2]]
    prob = {"id": "p1", "status": "confirmed", "content": {"stem": [{"type": "table", "rows": rows, "merges": merges}]}}
    return export_hwpx(ExportRequest([prob], {"columns": {"count": 2, "gap_mm": None}},
                                     ExportMeta("테스트", "2026-11-18T00:00:00Z")))


def test_full_export_with_merged_table_passes_validation():
    # 덮인 칸을 내보내지 않아도 내부 검증(행의 칸 수·폭 합)이 통과해야 한다 (500 InternalValidationError 회귀)
    import io
    import zipfile
    r = _export_merged()
    sec = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/section0.xml").decode("utf-8")
    assert 'colSpan="2" rowSpan="1"' in sec and 'colSpan="1" rowSpan="2"' in sec


def test_to_content_keeps_valid_merges_after_clamping():
    cell = lambda s: [{"t": "text", "v": s, "latex": None}]
    obj = {"stem": [{"type": "table", "rows": [[cell("A"), cell("B")], [[], cell("x")]], "merges": [[0, 0, 2, 1]]}], "choices": None}
    assert to_content(obj)["stem"][0]["merges"] == [[0, 0, 2, 1]]

def test_export_caption_is_hp_caption_before_inmargin_and_validates():
    import io
    import zipfile
    t = lambda v: {"t": "text", "v": v}
    cap = [t("통학 시간 ("), {"t": "math", "latex": "1 | 2"}, t("는 12분)")]
    prob = {"id": "p1", "status": "confirmed", "content": {"stem": [
        {"type": "table", "rows": [[[t("A")], [t("B")]]], "caption": cap},
        {"type": "table", "rows": [[[t("x")]]]}]}}
    from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
    r = export_hwpx(ExportRequest([prob], {"columns": {"count": 2, "gap_mm": None}}, ExportMeta("테스트", "2026-11-18T00:00:00Z")))
    sec = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/section0.xml").decode("utf-8")
    assert sec.count("<hp:caption ") == 1
    a, b = sec.index("<hp:outMargin"), sec.index("<hp:caption ")
    assert a < b < sec.index("<hp:inMargin") and 'side="TOP"' in sec and 'gap="283"' in sec
    cap_xml = sec[b:sec.index("</hp:caption>")]
    assert "<hp:equation " in cap_xml and "통학 시간 (" in cap_xml

def test_export_shade_uses_gray_borderfill_only_on_shaded_cells():
    import io
    import re
    import zipfile
    t = lambda v: [{"t": "text", "v": v}]
    rows = [[t("웹툰 수(편)"), t("1학년"), [], t("2학년"), []],
            [[], t("남"), t("여"), t("남"), t("여")],
            [t("A"), t("1"), t("2"), t("3"), t("4")],
            [t("합계"), [], [], [], []]]
    prob = {"id": "p1", "status": "confirmed", "content": {"stem": [
        {"type": "table", "rows": rows, "merges": [[0, 0, 2, 1], [0, 1, 1, 2], [0, 3, 1, 2]],
         "shade": {"rows": [0, 1, 3]}},
        {"type": "table", "rows": [[t("x")]]}]}}
    from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
    r = export_hwpx(ExportRequest([prob], {"columns": {"count": 2, "gap_mm": None}}, ExportMeta("테스트", "2026-11-18T00:00:00Z")))
    z = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes))
    sec, hdr = z.read("Contents/section0.xml").decode("utf-8"), z.read("Contents/header.xml").decode("utf-8")
    shaded_ids = re.findall(r'<hh:borderFill id="(\d+)"[^>]*>(?:(?!</hh:borderFill>).)*D3D4D3', hdr, re.S)
    assert len(shaded_ids) == 1
    sid = shaded_ids[0]
    tbl = sec[sec.index("<hp:tbl "):sec.index("</hp:tbl>")]
    cells = re.findall(r'<hp:tc [^>]*borderFillIDRef="(\d+)".*?<hp:cellAddr colAddr="(\d+)" rowAddr="(\d+)"', tbl, re.S)
    got = {(int(r_), int(c_)) for bid, c_, r_ in cells if bid == sid}
    assert got == {(0, 0), (0, 1), (0, 3), (1, 1), (1, 2), (1, 3), (1, 4), (3, 0), (3, 1), (3, 2), (3, 3), (3, 4)}
    assert len(cells) - len(got) == 5 + 0 and sid not in re.findall(r'<hp:tbl [^>]*borderFillIDRef="(\d+)"', tbl)[:1]


def test_export_without_shade_adds_no_gray_borderfill():
    import io
    import zipfile
    r = _export_merged()
    assert "D3D4D3" not in zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/header.xml").decode("utf-8")

