import unittest

from app.recognition.llm.read import parse_read_json
from app.worker.problems import figures_with_slots, kept_slots, place_figures


def P(t):
    return {"inlines": [{"t": "text", "v": t}]}


RAW = [{"box_2d": [100, 100, 500, 900], "placement": "after_stem", "after_blocks": 2}]


class FigureSlotTest(unittest.TestCase):
    def test_parse_after_blocks(self):
        txt = ('{"stem":[],"choices":null,"figures":[{"box_2d":[1,2,300,400],"placement":"after_stem","after_blocks":1},'
               '{"box_2d":[1,2,300,400],"placement":"after_stem","after_blocks":-3},'
               '{"box_2d":[1,2,300,400],"placement":"after_stem"}]}')
        got = [f["after_blocks"] for f in parse_read_json(txt)["figures"]]
        self.assertEqual(got, [1, None, None])

    def test_figure_goes_between_blocks(self):
        figs, afters = figures_with_slots(RAW)
        stem = place_figures([P("a"), P("b"), P("c")], figs, afters)
        self.assertEqual([b.get("type") for b in stem], [None, None, "figure", None])
        self.assertEqual(stem[2]["fig"], figs[0]["id"])
        self.assertTrue(figs[0]["auto_placed"])   # 사용자 확인을 기다리는 자동 배치

    def test_confirm_clears_auto_placed(self):
        from app.api.problems.problem_logic import merge_figures
        stored = [{"id": "f1", "auto_placed": True, "use": "clean"}]
        self.assertTrue(merge_figures([{"id": "f1"}], stored)[0]["auto_placed"])
        self.assertNotIn("auto_placed", merge_figures([{"id": "f1", "auto_placed": False}], stored)[0])
        self.assertTrue(merge_figures([{"id": "f1", "auto_placed": True}], [{"id": "f1"}])[0].get("auto_placed") is None)

    def test_two_figures_same_slot_ordered_and_clamped(self):
        raw = [{"box_2d": [500, 500, 900, 900], "placement": "after_stem", "after_blocks": 9},
               {"box_2d": [100, 100, 400, 400], "placement": "after_stem", "after_blocks": 9}]
        figs, afters = figures_with_slots(raw)
        stem = place_figures([P("a")], figs, afters)
        self.assertEqual([b.get("fig") for b in stem[1:]], [figs[1]["id"], figs[0]["id"]])   # 위쪽 그림이 먼저

    def test_after_choices_and_choice_figure_not_placed(self):
        raw = [{"box_2d": [100, 100, 400, 400], "placement": "after_choices", "after_blocks": 1},
               {"box_2d": [600, 100, 900, 900], "placement": "after_stem", "after_blocks": 1}]
        figs, afters = figures_with_slots(raw, "figure_choices")
        self.assertEqual(place_figures([P("a"), P("b")], figs, afters), [P("a"), P("b")])

    def test_no_slot_keeps_stem(self):
        figs, afters = figures_with_slots([{"box_2d": [100, 100, 500, 900], "placement": "after_stem"}])
        stem = [P("a")]
        self.assertIs(place_figures(stem, figs, afters), stem)

    def test_kept_slots_match_by_position_only_when_counts_equal(self):
        kept = [{"id": "f1", "bbox": [0.1, 0.1, 0.9, 0.5]}]
        self.assertEqual(kept_slots(kept, RAW), [2])
        self.assertEqual(kept_slots(kept, RAW + RAW), [None])

    def test_parse_and_place_figure_inside_box(self):
        txt = ('{"stem":[{"type":"paragraph","inlines":[{"t":"text","v":"문제","latex":null}]},'
               '{"type":"box","title":null,"paragraphs":[{"inlines":[{"t":"text","v":"위 문장","latex":null}]},'
               '{"inlines":[{"t":"text","v":"아래 문장","latex":null}]}]}],'
               '"choices":null,"figures":[{"box_2d":[300,300,600,700],"placement":"after_stem",'
               '"after_blocks":null,"in_box_block":1,"after_box_paragraphs":1}]}')
        parsed = parse_read_json(txt)
        self.assertEqual(parsed["figures"][0]["in_box_block"], 1)
        self.assertEqual(parsed["figures"][0]["after_box_paragraphs"], 1)

        figs, afters = figures_with_slots(parsed["figures"])
        stem = [P("문제"), {"type": "box", "title": "", "paragraphs": [P("위 문장"), P("아래 문장")]}]
        placed = place_figures(stem, figs, afters)
        self.assertEqual(len(placed), 2)   # 상자 밖으로 빠져나오지 않는다
        paras = placed[1]["paragraphs"]
        self.assertEqual(len(paras), 3)
        self.assertEqual(paras[1], {"inlines": [{"t": "image", "fig": figs[0]["id"]}]})
        self.assertTrue(figs[0]["auto_placed"])


if __name__ == "__main__":
    unittest.main()
