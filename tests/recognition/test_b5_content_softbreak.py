"""to_content: 사진에서 줄이 바뀐 자리의 `\n`을 본문 문단에서는 공백으로 잇는다 (LLM 호출 없음)."""
import copy

from app.recognition.llm.content import count_soft_breaks, to_content


def _t(v):
    return {"t": "text", "v": v, "latex": None}


def _m(latex):
    return {"t": "math", "v": None, "latex": latex}


def _stem(*blocks):
    return {"stem": list(blocks), "choices": None}


def _para(*inlines):
    return {"type": "paragraph", "inlines": list(inlines)}


def _first(obj):
    return to_content(obj)["stem"][0]["inlines"]


def test_soft_break_after_math_becomes_space():
    # 실제 사례: 2:3으로 / 내분하는 점의 좌표는
    obj = _stem(_para(
        _t("두 점 "), _m("A(8,-3)"), _t("과 "), _m("B(3,7)"), _t("에 대하여 선분 "), _m("AB"), _t("를 "),
        _m("2:3"), _t("으로\n내분하는 점의 좌표는 "), _m("(p,q)"), _t("이다. 이때 "), _m("p+q"), _t("의 값은? (3.9점)"),
    ))
    il = _first(obj)
    assert il[8] == {"t": "text", "v": "으로 내분하는 점의 좌표는 "}
    assert len(il) == 13


def test_break_with_surrounding_spaces_and_crlf_is_one_space():
    il = _first(_stem(_para(_t("가나 \r\n 다라"))))
    assert il[0]["v"] == "가나 다라"


def test_break_at_chunk_edge_next_to_math_becomes_space():
    il = _first(_stem(_para(_t("에 대하여 선분\n"), _m("AB"), _t("\n를 구하시오."))))
    assert [i.get("v") for i in il if i["t"] == "text"] == ["에 대하여 선분 ", " 를 구하시오."]


def test_break_at_paragraph_edges_is_dropped():
    il = _first(_stem(_para(_t("\n점 "), _m("A"), _t("는 원점\n"))))
    assert il[0]["v"] == "점 " and il[2]["v"] == "는 원점"


def test_edge_only_chunk_is_removed_not_left_empty():
    il = _first(_stem(_para(_m("x"), _t("\n"))))
    assert il == [{"t": "math", "latex": "x"}]


def test_list_marker_paragraph_keeps_breaks():
    # 목록 표식 문단 안의 뜻 있는 줄바꿈은 프롬프트 0번 규칙의 예외라서 그대로 둔다
    il = _first(_stem(_para(_t("1. 다음 식을 간단히 하시오,\n"), _m("x+1"), _t(" 이다."))))
    assert il[0]["v"] == "1. 다음 식을 간단히 하시오,\n"


def test_sub_question_paragraph_is_flattened():
    blk = to_content(_stem(_para(_t("(1) 점 P는 선분\n"), _m("AB"), _t(" 위의 점이다."))))["stem"][0]
    assert blk["type"] == "sub"
    assert blk["inlines"][0]["v"] == "(1) 점 P는 선분 "


def test_table_cell_keeps_breaks():
    # 선 없는 숫자 나열은 1x1 표이고 줄 나눔을 \n으로 지킨다
    table = {"type": "table", "rows": [[[_t("1 2 3\n4 5 6")]]]}
    cell = to_content(_stem(table))["stem"][0]["rows"][0][0]
    assert cell[0]["v"] == "1 2 3\n4 5 6"


def test_box_paragraph_untouched():
    box = {"type": "box", "title": "<보기>", "paragraphs": [{"inlines": [_t("ㄱ. 첫째\n둘째")]}]}
    assert to_content(_stem(box))["stem"][0]["paragraphs"][0]["inlines"][0]["v"] == "ㄱ. 첫째\n둘째"


def test_input_is_not_mutated():
    obj = _stem(_para(_t("으로\n내분하는")))
    before = copy.deepcopy(obj)
    to_content(obj)
    assert obj == before


def test_count_soft_breaks_counts_body_sites_only():
    body = _para(_t("선분\n"), _m("AB"), _t("으로\n내분하는"))                 # 본문 문단: 2곳
    listed = _para(_t("1. 다음을 구하시오,\n"), _m("x"), _t(" 이다.\n"))           # 목록 문단: 세지 않음
    table = {"type": "table", "rows": [[[_t("1 2\n3 4")]]]}                      # 표: 세지 않음
    assert count_soft_breaks(_stem(body, listed, table)) == 2
    assert count_soft_breaks(_stem(_para(_t("줄바꿈 없음")))) == 0
