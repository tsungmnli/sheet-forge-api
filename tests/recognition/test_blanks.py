from app.recognition.llm.blanks import fix_blanks


def _t(v):
    return {"t": "text", "v": v, "latex": None}


def _m(latex):
    return {"t": "math", "v": None, "latex": latex}


def test_box_then_name_with_brackets_glued_to_math():
    src = [_m("n^2=(3k+2)^2=3"), _t("("), _m("\\square"), _t("(나))"), _m("+1")]
    assert fix_blanks(src) == [_m("n^2=(3k+2)^2=3("), {"t": "blank", "v": "(나)", "latex": None}, _m(")+1")]


def test_rest_text_after_name_is_kept():
    src = [_m("\\Box"), _t("(가) 이므로")]
    assert fix_blanks(src) == [{"t": "blank", "v": "(가)", "latex": None}, _t(" 이므로")]


def test_boxed_name_math():
    assert fix_blanks([_m("\\boxed{\\text{(다)}}")]) == [{"t": "blank", "v": "(다)", "latex": None}]


def test_box_and_name_in_one_text():
    src = [_t("x=3(□(나))")]
    assert fix_blanks(src) == [_t("x=3("), {"t": "blank", "v": "(나)", "latex": None}, _t(")")]


def test_unrelated_pieces_untouched():
    src = [_m("\\Box ABCD"), _t("(가)에 알맞은 수"), _t("□")]
    assert fix_blanks(src) == src
