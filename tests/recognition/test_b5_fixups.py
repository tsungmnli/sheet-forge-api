"""읽기 결과 후처리 보강: 선생님이 고친 모양을 코드로 먼저 바로잡는다 (LLM 호출 없음)."""
from app.recognition.llm.repair import normalize_read


def T(v): return {"t": "text", "v": v, "latex": None}
def M(s): return {"t": "math", "v": None, "latex": s}
def B(v=""): return {"t": "blank", "v": v, "latex": None}
def P(*inl): return {"type": "paragraph", "inlines": list(inl)}


def flat(inl):
    return [(i["t"], i.get("v") if i["t"] != "math" else i["latex"]) for i in inl]


def test_blank_at_line_start_becomes_label():
    obj = {"stem": [P(T("다음 조건을 만족시킨다.")), P(B("(가)"), M("(f \\circ f)(-2)=2")), P(T("(나) k=-1, 0일 때,"))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][1]["inlines"]) == [("text", "(가)"), ("math", "(f \\circ f)(-2)=2")]


def test_blank_in_box_lines_become_labels():
    box = {"type": "box", "title": None, "paragraphs": [{"inlines": [T("□"), M("a=1")]}, {"inlines": [T("(나) b=2")]}]}
    obj = {"stem": [box], "choices": None}
    normalize_read(obj)
    assert flat(box["paragraphs"][0]["inlines"])[0] == ("text", "(가)")


def test_sentence_blanks_use_named_blanks_of_the_problem():
    obj = {"stem": [P(T("n=3k-2일 때, "), M("n^2=3("), B("(가)"), M(")+1")),
                    P(T("n=3k-1일 때, "), M("n^2=3("), B("(나)"), M(")+1")),
                    P(T("위의 "), B(""), T(", "), B(""), T("에 알맞은 식을 각각 "), M("f(k)"))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][2]["inlines"]) == [("text", "위의 (가), (나)에 알맞은 식을 각각 "), ("math", "f(k)")]


def test_unnamed_fill_in_box_is_left_alone():
    obj = {"stem": [P(T("□에 알맞은 수를 구하시오."))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"]) == [("text", "□에 알맞은 수를 구하시오.")]


def test_shape_names_and_numbers_become_math():
    obj = {"stem": [P(T("두 삼각형 ABC, AOC의 외접원과 사각형 OABC에서 n이 3의 배수이면"))], "choices": None}
    normalize_read(obj)
    kinds = flat(obj["stem"][0]["inlines"])
    assert ("math", "ABC") in kinds and ("math", "AOC") in kinds and ("math", "OABC") in kinds and ("math", "3") in kinds


def test_numbers_in_labels_and_points_are_left_alone():
    obj = {"stem": [P(T("[그림 1]과 같이 2학년 학생 5점"))], "choices": None}
    normalize_read(obj)
    assert [i["t"] for i in obj["stem"][0]["inlines"]] == ["text"]


def test_blank_after_open_paren_joins_previous_line():
    obj = {"stem": [P(T("(i) "), M("n=3k-2"), T("일 때,")), P(M("n^2=3(")), P(B("(가)"), M(")+1"), T("이므로"))], "choices": None}
    normalize_read(obj)
    assert len(obj["stem"]) == 2
    assert [i["t"] for i in obj["stem"][1]["inlines"]] == ["math", "blank", "math", "text"]


def test_quoted_line_is_not_joined_to_previous_sentence():
    obj = {"stem": [P(T("다음은 "), M("n"), T("이 자연수일 때, 명제")),
                    P(T("'"), M("n^2"), T("이 "), M("3"), T("의 배수이면 "), M("n"), T("도 "), M("3"), T("의 배수이다.'"))], "choices": None}
    normalize_read(obj)
    assert len(obj["stem"]) == 2


def test_letter_list_math_is_split():
    obj = {"stem": [P(T("두 부분집합 "), M("A, B"), T("가"))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"]) == [("text", "두 부분집합 "), ("math", "A"), ("text", ", "), ("math", "B"), ("text", "가")]


def test_comma_only_math_becomes_text():
    obj = {"stem": [P(T("ㄹ"), M("\\not\\in"), M("\\{"), T("ㄱ"), M(","), T(" ㄴ"), M(","), T(" ㄷ"), M("\\}"))], "choices": None}
    normalize_read(obj)
    assert (("text", "ㄱ, ㄴ, ㄷ") in flat(obj["stem"][0]["inlines"]))


def test_paren_relation_merged_into_one_math():
    obj = {"stem": [P(T("곡선 "), M("y=\\frac{k}{x-1}+4"), T("("), M("k<0"), T(")이 "), M("x"), T("축과"))], "choices": None}
    normalize_read(obj)
    assert ("math", "(k<0)") in flat(obj["stem"][0]["inlines"])


def test_duplicated_tail_sentence_is_dropped():
    s = "가 참임을 대우를 이용하여 증명한 것이다."
    obj = {"stem": [P(T("'n도 3의 배수이다.'" + s)), P(T(s))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"])[-1][1].endswith("배수이다.'")


def test_missing_x_axis_is_hinted():
    obj = {"stem": [P(T("점 P에서 축, "), M("y"), T("축에 내린"))], "choices": None}
    normalize_read(obj)
    assert any("x가 빠진" in u["reason"] for u in obj["uncertain"])


def test_symbol_and_vertex_name_become_one_math():
    obj = {"stem": [P(M("\\triangle"), T("ABC가 하나로 정해지는 것은?"))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"]) == [("math", "\\triangle ABC"), ("text", "가 하나로 정해지는 것은?")]


def test_stem_and_leaf_becomes_one_math():
    obj = {"stem": [P(T("사용 건수 (1|"), M("0"), T("은 10건)"))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"]) == [("text", "사용 건수 ("), ("math", "1|0"), ("text", "은 "), ("math", "10"), ("text", "건)")]


def test_adjacent_math_pieces_are_merged():
    obj = {"stem": [P(T("계급의 크기는 "), M("3"), M("\\text{kg}"), T("이다."))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"]) == [("text", "계급의 크기는 "), ("math", "3\\text{kg}"), ("text", "이다.")]
    obj = {"stem": [P(M("\\alpha"), M("x"))], "choices": None}
    normalize_read(obj)
    assert flat(obj["stem"][0]["inlines"]) == [("math", "\\alpha x")]   # 명령어 뒤 글자는 공백으로 띄운다


def test_numbers_between_korean_words_are_math():
    obj = {"stem": [P(T("제2사분면과 당도가 9브릭스 이상인 1회전, 10건"))], "choices": None}
    normalize_read(obj)
    assert [k for k, _ in flat(obj["stem"][0]["inlines"]) if k == "math"] == ["math"] * 4
