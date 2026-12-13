"""B5-3a-1: 읽기 결과 후처리(이스케이프 복구, 변수 수식화, 수식 안 한글 분리, 문단 합치기)."""
import unittest

from app.recognition.llm.repair import normalize_read


def T(v):
    return {"t": "text", "v": v, "latex": None}


def M(s):
    return {"t": "math", "v": None, "latex": s}


def run(*paras, choices=None):
    obj = {"stem": [{"inlines": list(p)} for p in paras],
           "choices": None if choices is None else [{"inlines": list(c)} for c in choices]}
    n = normalize_read(obj)
    flat = [[(i["t"], i["v"] if i["t"] == "text" else i["latex"]) for i in p["inlines"]] for p in obj["stem"]]
    return n, flat, obj


class RepairTest(unittest.TestCase):
    def test_restores_control_characters_in_latex(self):
        n, flat, _ = run([T("함수 "), M("\x0crac{1}{2}"), T("와 "), M("\text{x}"), T("의 값"),
                          M("a\x08eta"), T(", "), M("\r" + "ight"), T(", "), M("\n" + "eq")])
        self.assertEqual(n, 5)
        self.assertEqual([v for t, v in flat[0] if t == "math"],
                         ["\\frac{1}{2}", "\\text{x}", "a\\beta", "\\right", "\\neq"])

    def test_single_letter_variables_become_math(self):
        n, flat, _ = run([T("점 A 와 x 가 있다. ABC 는")])
        self.assertEqual(n, 1)
        self.assertEqual(flat[0], [("text", "점 "), ("math", "A"), ("text", " 와 "), ("math", "x"),
                                   ("text", " 가 있다. ABC 는")])

    def test_hangul_inside_math_moves_to_text(self):
        _, flat, _ = run([T("집합 "), M("x는 양수"), T("이다")])
        self.assertEqual(flat[0], [("text", "집합 "), ("math", "x"), ("text", "는 양수이다")])
        _, flat, _ = run([M("x+1 이면")])
        self.assertEqual(flat[0], [("math", "x+1"), ("text", " 이면")])

    def test_text_command_shell_and_unmatched_brackets(self):
        _, flat, _ = run([T("(나) "), M("\\text{개}")])
        self.assertEqual(flat[0], [("text", "(나) 개")])
        _, flat, _ = run([M("(가)")])
        self.assertEqual(flat[0], [("text", "(가)")])

    def test_paragraph_cut_at_line_end_is_joined(self):
        n, flat, _ = run([T("다음 중 옳은 것을")], [T("고르시오.")])
        self.assertEqual((n, flat), (1, [[("text", "다음 중 옳은 것을 고르시오.")]]))

    def test_paragraphs_that_must_stay_separate(self):
        _, flat, _ = run([T("다음 중 옳은 것은?")], [T("ㄱ. 보기")])
        self.assertEqual(len(flat), 2)
        _, flat, _ = run([T("문제 문장")], [T("(단, "), M("x"), T("는 양수)")])
        self.assertEqual(len(flat), 2)
        _, flat, _ = run([T("문제 문장")], [T("<보기>")], [T("ㄱ. 첫째")])
        self.assertEqual(len(flat), 3)
        _, flat, _ = run([T("앞 문장이 수식으로 끝난다 "), M("x+1")], [T("다음 문장")])
        self.assertEqual(len(flat), 2)

    def test_hangul_inside_structure_stays_one_math(self):
        _, flat, _ = run([T("속력은 "), M("\\frac{\\text{(거리)}}{\\text{(시간)}}"), T("이다")])
        self.assertEqual(flat[0], [("text", "속력은 "), ("math", "\\frac{\\text{(거리)}}{\\text{(시간)}}"), ("text", "이다")])
        _, flat, _ = run([M("\\sqrt{넓이}")])
        self.assertEqual(flat[0], [("math", "\\sqrt{넓이}")])

    def test_display_math_and_item_lines_stay_separate(self):
        _, flat, _ = run([T("다음 식에서")], [M("2x+3=7")], [T("일 때 x의 값은?")])
        self.assertEqual(len(flat), 3)
        _, flat, _ = run([T("다음 조건을 만족한다")], [T("(가) "), M("a>0")], [T("(나) "), M("b<0")])
        self.assertEqual(len(flat), 3)
        _, flat, _ = run([T("다음 표에서")], [T("(가)에 알맞은 수는?")])
        self.assertEqual(len(flat), 1)

    def test_choices_are_fixed_and_none_is_ok(self):
        n, _, obj = run([T("문제")], choices=[[T("값은 "), M("\x0crac{1}{2}")]])
        self.assertEqual(n, 1)
        self.assertEqual(obj["choices"][0]["inlines"][1]["latex"], "\\frac{1}{2}")
        self.assertEqual(normalize_read({"stem": [], "choices": None}), 0)

    def test_clean_input_is_unchanged_and_second_pass_changes_nothing(self):
        n, _, _ = run([T("두 점 "), M("A(1,2)"), T("와 "), M("B(3,4)"), T("를 지나는 직선은?")])
        self.assertEqual(n, 0)
        obj = {"stem": [{"inlines": [T("점 x 와")]}], "choices": None}
        self.assertEqual(normalize_read(obj), 1)
        self.assertEqual(normalize_read(obj), 0)


class BracketBoxMergeTest(unittest.TestCase):
    @staticmethod
    def _box(title, *lines):
        return {"type": "box", "title": title, "paragraphs": [{"inlines": [T(x)]} for x in lines]}

    def test_merges_adjacent_bracket_titled_boxes(self):
        obj = {"stem": [self._box("[준비물]", "반구, 끈"), self._box("[활동 방법]", "구를 반으로 나눈다.")], "choices": None}
        normalize_read(obj)
        self.assertEqual(len(obj["stem"]), 1)
        box = obj["stem"][0]
        self.assertIsNone(box["title"])
        self.assertEqual([p["inlines"][0]["v"] for p in box["paragraphs"]],
                         ["[준비물]", "반구, 끈", "[활동 방법]", "구를 반으로 나눈다."])

    def test_keeps_single_or_non_bracket_boxes(self):
        obj = {"stem": [self._box("[보기]", "가"), self._box("<보기>", "나"), self._box("[조건]", "다")], "choices": None}
        normalize_read(obj)
        self.assertEqual([b["title"] for b in obj["stem"]], ["[보기]", "<보기>", "[조건]"])


class ArcAndCircledTest(unittest.TestCase):
    def _fix(self, *items):
        obj = {"stem": [{"type": "paragraph", "inlines": list(items)}], "choices": None}
        normalize_read(obj)
        return obj["stem"][0]["inlines"]

    def test_widehat_two_letters_becomes_stackrel_frown(self):
        out = self._fix({"t": "math", "v": None, "latex": r"\widehat{DC}=9"})
        self.assertEqual(out[0]["latex"], r"\stackrel{\frown}{DC}=9")

    def test_other_arc_spellings_become_stackrel_frown(self):
        for src in (r"\overarc{DC}", r"\overparen{DC}", r"\wideparen{DC}", r"\overgroup{DC}"):
            out = self._fix({"t": "math", "v": None, "latex": src})
            self.assertEqual(out[0]["latex"], r"\stackrel{\frown}{DC}")

    def test_widehat_three_letters_is_left_alone(self):
        out = self._fix({"t": "math", "v": None, "latex": r"\widehat{ABC}"})
        self.assertEqual(out[0]["latex"], r"\widehat{ABC}")

    def test_circled_number_only_math_becomes_text(self):
        out = self._fix({"t": "math", "v": None, "latex": "❷"}, {"t": "text", "v": "에서 끈으로", "latex": None})
        self.assertEqual([i["t"] for i in out], ["text"])
        self.assertEqual(out[0]["v"], "❷에서 끈으로")


class EssaySubquestionTest(unittest.TestCase):
    @staticmethod
    def _para(*items):
        return {"type": "paragraph", "inlines": list(items)}

    def test_subquestion_number_in_math_becomes_text(self):
        obj = {"stem": [self._para({"t": "math", "v": None, "latex": "(1)"},
                                   {"t": "text", "v": "전체 학생 수를 구하시오. (3점)", "latex": None})], "choices": None}
        normalize_read(obj)
        inl = obj["stem"][0]["inlines"]
        self.assertEqual([i["t"] for i in inl], ["text"])
        self.assertEqual(inl[0]["v"], "(1) 전체 학생 수를 구하시오.")

    def test_math_starting_a_normal_line_is_left_alone(self):
        obj = {"stem": [self._para({"t": "math", "v": None, "latex": "x+1"},
                                   {"t": "text", "v": "의 값은?", "latex": None})], "choices": None}
        normalize_read(obj)
        self.assertEqual(obj["stem"][0]["inlines"][0]["t"], "math")

    def test_subpoint_sum_mismatch_goes_to_uncertain(self):
        mk = lambda s: self._para({"t": "text", "v": s, "latex": None})
        obj = {"stem": [mk("(1) 가 (3점)"), mk("(2) 나 (4점)")], "choices": None, "points": 10, "uncertain": []}
        normalize_read(obj)
        self.assertEqual(len(obj["uncertain"]), 1)
        self.assertIn("7", obj["uncertain"][0]["reason"])

    def test_subpoint_sum_match_adds_nothing(self):
        mk = lambda s: self._para({"t": "text", "v": s, "latex": None})
        obj = {"stem": [mk("(1) 가 (3점)"), mk("(2) 나 (7점)")], "choices": None, "points": 10, "uncertain": []}
        normalize_read(obj)
        self.assertEqual(obj["uncertain"], [])

    def test_set_with_hangul_condition_is_split_at_escaped_braces(self):
        want = [("math", "\\{x \\mid x"), ("text", "는 짝수"), ("math", "\\}")]
        _, flat, _ = run([M("\\{x \\mid x는 짝수\\}")])
        self.assertEqual(flat[0], want)
        _, flat, _ = run([M("\\left\\{x \\mid x는 짝수\\right\\}")])
        self.assertEqual(flat[0], want)

    def test_escaped_braces_do_not_count_as_structure(self):
        _, flat, _ = run([M("\\{1, 2\\}는 집합")])
        self.assertEqual(flat[0], [("math", "\\{1, 2\\}"), ("text", "는 집합")])
        _, flat, _ = run([M("\\frac{가}{2}\\{")])
        self.assertEqual(flat[0], [("math", "\\frac{가}{2}\\{")])


if __name__ == "__main__":
    unittest.main()


class TailPointsTest(unittest.TestCase):
    @staticmethod
    def _t(v):
        return {"t": "text", "v": v, "latex": None}

    def _obj(self, *texts, points=None):
        return {"stem": [{"type": "paragraph", "inlines": [self._t(t)]} for t in texts], "choices": None, "points": points}

    def test_moves_tail_points_to_points(self):
        obj = self._obj("상수의 값을 구하고, 그 과정을 논술하시오.(8.0점)")
        normalize_read(obj)
        self.assertEqual(obj["points"], 8.0)
        self.assertEqual(obj["stem"][0]["inlines"][0]["v"], "상수의 값을 구하고, 그 과정을 논술하시오.")

    def test_subquestion_points_are_removed_but_not_moved(self):
        obj = self._obj("(1) 방정식을 구하시오. (3.0점)", "(2) 최댓값을 구하시오. (4.0점)", points=7)
        normalize_read(obj)
        self.assertEqual(obj["stem"][0]["inlines"][0]["v"], "(1) 방정식을 구하시오.")
        self.assertEqual(obj["stem"][1]["inlines"][0]["v"], "(2) 최댓값을 구하시오.")
        self.assertEqual(obj["points"], 7)

    def test_tail_points_removed_even_when_points_disagree(self):
        obj = self._obj("논술하시오. (7.0점)", points=5)
        normalize_read(obj)
        self.assertEqual(obj["stem"][0]["inlines"][0]["v"], "논술하시오.")
        self.assertEqual(obj["points"], 5)

    def test_inline_subquestions_are_split_and_points_removed(self):
        obj = self._obj("(1) 방정식을 구하시오. (3점) (2) 최댓값을 구하시오. (4점)")
        normalize_read(obj)
        self.assertEqual([b["inlines"][0]["v"] for b in obj["stem"]], ["(1) 방정식을 구하시오.", "(2) 최댓값을 구하시오."])

