"""list_marks: 한글로 내보낼 때 목록이 되는 문단을 내보내기와 같은 규칙으로 찾는다 (DB·LLM 없음)."""
from app.export.hwpx.list_marks import list_marks


def _t(v):
    return {"t": "text", "v": v}


def _m(latex):
    return {"t": "math", "latex": latex}


def _para(*inl):
    return {"type": "paragraph", "inlines": list(inl)}


def _box(*lines, title="<보기>"):
    return {"type": "box", "title": title, "paragraphs": [{"inlines": [_t(x)]} for x in lines]}


def _paths(marks):
    return [m["path"] for m in marks]


def test_body_list_two_items_is_marked_with_same_group():
    marks = list_marks({"stem": [_para(_t("(i) 첫째 경우")), _para(_t("(ii) 둘째 경우"))]})
    assert _paths(marks) == ["stem/0/inlines/0", "stem/1/inlines/0"]
    assert [m["label"] for m in marks] == ["(i)", "(ii)"]
    assert marks[0]["group"] == marks[1]["group"] == 1 and all(m["kind"] == "list" for m in marks)


def test_single_marker_stays_plain_text():
    assert list_marks({"stem": [_para(_t("(i) 하나뿐인 경우"))]}) == []


def test_out_of_order_or_not_starting_at_one_is_not_a_list():
    assert list_marks({"stem": [_para(_t("(ii) 둘째")), _para(_t("(iii) 셋째"))]}) == []


def test_box_or_table_between_items_breaks_the_list():
    stem = [_para(_t("(i) 첫째")), _box("ㄱ. 보기"), _para(_t("(ii) 둘째"))]
    assert list_marks({"stem": stem}) == []


def test_sub_block_is_not_a_list_candidate():
    sub = {"type": "sub", "inlines": [_t("(1) 소문항")]}
    assert list_marks({"stem": [sub, {"type": "sub", "inlines": [_t("(2) 소문항")]}]}) == []


def test_marker_split_into_text_math_text_is_found():
    first = _para(_t("("), _m("i"), _t(") 일 때"))
    marks = list_marks({"stem": [first, _para(_t("(ii) 이 아닐 때"))]})
    assert _paths(marks) == ["stem/0/inlines/0", "stem/1/inlines/0"]


def test_box_lines_are_marked_per_paragraph():
    marks = list_marks({"stem": [_box("ㄱ. 첫째 설명", "ㄴ. 둘째 설명", "ㄷ. 셋째 설명")]})
    assert _paths(marks) == [f"stem/0/paragraphs/{k}/inlines/0" for k in range(3)]
    assert [m["label"] for m in marks] == ["ㄱ.", "ㄴ.", "ㄷ."]
    assert len({m["group"] for m in marks}) == 1


def test_box_item_split_over_lines_marks_only_the_head_line():
    # 항목 하나가 줄 나눔으로 여러 줄이 된 상자: 표식이 있는 줄(0, 2)에만 표시한다
    marks = list_marks({"stem": [_box("(i) 일 때,", "x=1", "(ii) 일 때,", "x=2")]})
    assert _paths(marks) == ["stem/0/paragraphs/0/inlines/0", "stem/0/paragraphs/2/inlines/0"]


def test_each_list_gets_its_own_group_number():
    stem = [_para(_t("(i) a")), _para(_t("(ii) b")), _para(_t("본문")), _para(_t("1. c")), _para(_t("2. d"))]
    assert [m["group"] for m in list_marks({"stem": stem})] == [1, 1, 2, 2]


def test_empty_or_missing_stem():
    assert list_marks({}) == [] and list_marks({"stem": []}) == []
