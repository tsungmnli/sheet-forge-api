"""수정 사례 추출(패턴 분류). DB 없이 도는 단위 테스트."""
import unittest

from app.api.usage.edit_cases import problem_cases


def _t(v):
    return {"t": "text", "v": v, "latex": None}


def _m(s):
    return {"t": "math", "v": None, "latex": s}


_B = {"t": "blank", "v": "", "latex": None}


def _p(*inl):
    return {"type": "paragraph", "inlines": list(inl)}


def _c(stem, items=None):
    return {"stem": stem, "choices": {"items": items or [], "layout": "auto"}}


def _pats(rec, con):
    return [c["pattern"] for c in problem_cases(rec, con)]


class EditCasesTest(unittest.TestCase):
    def test_no_change_has_no_cases(self):
        rec = _c([_p(_t("값은 "), _m("x"))])
        self.assertEqual(problem_cases(rec, rec), [])

    def test_label_text_became_blank(self):
        rec = _c([_p(_t("다음 중 "), _t("(가)"), _t(" 에 알맞은 것은?"))])
        con = _c([_p(_t("다음 중 "), _B, _t(" 에 알맞은 것은?"))])
        cases = problem_cases(rec, con)
        self.assertEqual([c["pattern"] for c in cases], ["text→blank"])
        self.assertTrue(cases[0]["label"])
        self.assertEqual(cases[0]["before"], [{"t": "text", "v": "(가)"}])
        self.assertEqual(cases[0]["after"], [{"t": "blank", "v": ""}])

    def test_math_text_conversion(self):
        self.assertEqual(_pats(_c([_p(_m("x+1"))]), _c([_p(_t("x+1"))])), ["math→text"])
        self.assertEqual(_pats(_c([_p(_t("x+1"))]), _c([_p(_m("x+1"))])), ["text→math"])

    def test_math_edit_counts_chars(self):
        cases = problem_cases(_c([_p(_m("x^2"))]), _c([_p(_m("x^3"))]))
        self.assertEqual((cases[0]["pattern"], cases[0]["chars"]), ("math_edit", 1))

    def test_paragraph_split_and_missed(self):
        self.assertEqual(_pats(_c([_p(_t("가나"))]), _c([_p(_t("가")), _p(_t("나"))])), ["para_split"])   # 문단 하나 늘어난 block_type은 따로 내지 않는다
        self.assertIn("ai_missed", _pats(_c([_p(_t("가"))]), _c([_p(_t("가"), _m("x"))])))

    def test_wrap_numbers_in_math(self):
        rec = _c([_p(_t("는 5보다 작은 소수"))])
        con = _c([_p(_t("는 "), _m("5"), _t(" 보다 작은 소수"))])
        self.assertEqual(_pats(rec, con), ["text→math"])

    def test_math_split_and_boundary(self):
        self.assertEqual(_pats(_c([_p(_m("a, b"))]), _c([_p(_m("a"), _t(","), _m("b"))])), ["math_split"])
        rec = _c([_p(_m("c"), _t("%일 때,"))])
        con = _c([_p(_m("c\\%"), _t("일 때,"))])
        self.assertEqual(_pats(rec, con), ["math_boundary"])

    def test_space_fix_and_points_moved(self):
        cases = problem_cases(_c([_p(_t("디르 함이 필요한"))]), _c([_p(_t("디르함이 필요한"))]))
        self.assertEqual([c["pattern"] for c in cases], ["space_fix"])
        self.assertEqual((cases[0]["diff"]["b"], cases[0]["diff"]["a"]), (" ", ""))
        self.assertEqual(_pats(_c([_p(_t("논술하시오. (7.0점)"))]), _c([_p(_t("논술하시오."))])), ["points_moved"])

    def test_mixed_edit(self):
        rec = _c([_p(_t("삼각형 OCA가"))])
        con = _c([_p(_t("삼각형 "), _m("ODA"), _t(" 가"))])
        self.assertEqual(_pats(rec, con), ["mixed_edit"])

    def test_box_type_change_is_block_type(self):
        rec = _c([_p(_t("보기"))])
        con = _c([{"type": "box", "title": "<보기>", "paragraphs": [{"inlines": [_t("보기")]}]}])
        self.assertEqual(_pats(rec, con), ["block_type"])

    def test_choice_split_merge(self):
        one = _c([], [[_t("① 1 ② 2")]])
        two = _c([], [[_t("① 1")], [_t("② 2")]])
        self.assertEqual(_pats(one, two), ["choice_split"])
        self.assertEqual(_pats(two, one), ["choice_merge"])


if __name__ == "__main__":
    unittest.main()


class EditResolvedTest(unittest.TestCase):
    def test_resolved_until_problem_changes(self):
        from datetime import datetime, timezone

        from app.api.usage.edit_cases import apply_resolved, resolved_patterns
        t1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        t2 = datetime(2026, 1, 2, tzinfo=timezone.utc)
        s = apply_resolved(None, t1, ["math_split"], True)
        s = apply_resolved(s, t1, ["space_fix"], True)
        self.assertEqual(resolved_patterns(s, t1), {"math_split", "space_fix"})
        self.assertEqual(resolved_patterns(s, t2), set())          # 표시 뒤 문제가 바뀜
        s = apply_resolved(s, t1, ["math_split", "space_fix"], False)
        self.assertIsNone(s)

    def test_ignored_and_empty_cases(self):
        from datetime import datetime, timezone

        from app.api.usage.edit_cases import _live, apply_ignored, apply_resolved
        t1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        s = apply_ignored(None, t1, [2], True)
        s = apply_resolved(s, t1, ["math_split"], True)
        self.assertEqual(_live(s, t1), ({"math_split"}, {2}))
        s = apply_ignored(s, t1, [2], False)
        self.assertEqual(_live(s, t1), ({"math_split"}, set()))
        rec = _c([_p(_t("가"), _t(""))])
        self.assertEqual(problem_cases(rec, _c([_p(_t("가"))])), [])           # 빈 글자 조각만 다른 것은 사례가 아니다

    def test_done_by_idx_and_legacy_migration(self):
        from datetime import datetime, timezone

        from app.api.usage.edit_cases import _state, apply_done, apply_ignored, apply_resolved
        t1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        t2 = datetime(2026, 1, 2, tzinfo=timezone.utc)
        s = apply_done(None, t1, [1], True)
        s = apply_ignored(s, t1, [2], True)                      # 제외해도 반영 표시는 그대로
        self.assertEqual(_state(s, t1), (set(), {2}, {1}))
        self.assertEqual(_state(s, t2), (set(), set(), set()))   # 문제가 바뀌면 풀림
        legacy = apply_resolved(None, t1, ["math_split"], True)  # 옛 패턴 표시: idx 0·3이 math_split
        s = apply_done(legacy, t1, [3], False, {0: "math_split", 1: "space_fix", 3: "math_split"})
        self.assertEqual(_state(s, t1), (set(), set(), {0}))     # 3만 풀리고 0은 남는다
        self.assertIsNone(apply_done(s, t1, [0], False))

    def test_label_only_when_label_changed(self):
        rec = _c([_p(_t("(가) 삼각형 ODB의 넓이"))])
        con = _c([_p(_t("(가) 삼각형 "), _m("ODB"), _t(" 의 넓이"))])
        self.assertFalse(problem_cases(rec, con)[0]["label"])

    def test_moved_sentence_helpers(self):
        from app.api.usage.edit_cases import _find_run, _pair_moves
        a = [{"t": "text", "v": "조건이다."}, {"t": "math", "v": "k"}, {"t": "text", "v": "의 값은?"}]
        self.assertEqual(_find_run(a, "k의값은?"), (1, 3))
        self.assertIsNone(_find_run(a, "없는글입니다"))
        self.assertEqual(_pair_moves([("값을구하시오", ""), ("", "조건값을구하시오")]), {0: 1})
        self.assertEqual(_pair_moves([("짧은글", ""), ("", "짧은글")]), {})      # 너무 짧으면 짝짓지 않는다
