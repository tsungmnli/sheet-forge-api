"""문항 이어 붙이기(merge) 순수 로직 및 라우트 등록 단위 테스트."""
import unittest

from app.api.core.settings import Settings
from app.api.main import create_app
from app.api.problems.problem_merge import clone_crop_ref, has_busy_figures, merge_source_content, merged_points
from app.storage.images import MemoryImageStore


def T(v):
    return {"t": "text", "v": v}


class ProblemMergeTest(unittest.TestCase):
    def test_openapi_has_merge_route(self):
        paths = create_app(Settings()).openapi()["paths"]
        self.assertIn("/problems/{pid}/merge", paths)
        self.assertIn("post", paths["/problems/{pid}/merge"])

    def test_merges_sub_questions_with_prefix_points_box_table_and_figures(self):
        store = MemoryImageStore()
        store.put("img_raw", b"raw-bytes", "image/png")
        store.put("img_clean", b"clean-bytes", "image/png")
        store.put("img_src_crop", b"crop-bytes", "image/jpeg")

        target = {
            "stem": [
                {"type": "paragraph", "inlines": [T("오각형의 내각의 합을 구하는 과정이다.")]},
                {"type": "sub", "inlines": [T("2-1. 칠각형의 대각선 개수를 구하시오.")], "points": 3.0},
            ],
            "choices": {"items": [], "layout": "auto"},
            "figures": [],
        }
        source = {
            "stem": [
                {"type": "paragraph", "inlines": [T("2-1의 그림을 이용하여 내각의 합을 구하시오.")]},
                {"type": "box", "title": "", "paragraphs": [
                    {"inlines": [T("참고 그림")]},
                    {"inlines": [{"t": "image", "fig": "fig_old"}]},
                ]},
                {"type": "table", "rows": [[[T("a")], [T("b")]]]},
            ],
            "choices": {"items": [], "layout": "auto"},
            "figures": [
                {"id": "fig_old", "raw_ref": "img_raw", "clean_ref": "img_clean",
                 "levels": {"k2": "img_clean"}, "use": "clean", "placement": "after_stem",
                 "bbox": [0.2, 0.2, 0.8, 0.8], "state": "ready"},
                {"id": "fig_unplaced", "raw_ref": "img_raw", "clean_ref": "img_clean",
                 "use": "clean", "placement": "after_stem", "bbox": [0.1, 0.5, 0.9, 0.9], "state": "ready"},
            ],
        }
        created = []
        cloned_crop = clone_crop_ref(store, "img_src_crop", created)
        self.assertNotEqual(cloned_crop, "img_src_crop")
        self.assertEqual(store.get(cloned_crop)[0], b"crop-bytes")

        merged = merge_source_content(
            target, source,
            source_points=3.0,
            source_number="2-2",
            source_crop_ref=cloned_crop,
            as_sub=True,
            store=store,
            created=created,
        )
        # 소문항으로 변환되고, 번호 표식 '2-2. '가 자동 보충되며, 배점도 이관된다
        self.assertEqual(merged["stem"][2]["type"], "sub")
        self.assertEqual(merged["stem"][2]["inlines"][0]["v"], "2-2. 2-1의 그림을 이용하여 내각의 합을 구하시오.")
        self.assertEqual(merged["stem"][2]["points"], 3.0)
        self.assertEqual(merged_points(8.0, merged["stem"]), 6.0)   # 소문항 배점이 있으면 그 합계(3+3)
        self.assertEqual(merged_points(8.0, [{"type": "paragraph", "inlines": []}]), 8.0)  # 소문항 배점이 없으면 기존 총점 유지

        # 그림은 새 fig ID·독립 복제된 저장소 파일·출처 crop_ref를 가진다
        self.assertEqual(len(merged["figures"]), 2)
        f0, f1 = merged["figures"]
        self.assertNotEqual(f0["id"], "fig_old")
        self.assertEqual(f0["crop_ref"], cloned_crop)
        self.assertNotEqual(f0["clean_ref"], "img_clean")
        self.assertEqual(f0["levels"]["k2"], f0["clean_ref"])   # 같은 ref는 중복 복제하지 않고 공유
        self.assertEqual(store.get(f0["clean_ref"])[0], b"clean-bytes")

        # 상자 안 그림 자리표시가 새 ID로 치환되었고, 표도 그대로 옮겨졌다
        box = merged["stem"][3]
        self.assertEqual(box["paragraphs"][1]["inlines"], [{"t": "image", "fig": f0["id"]}])
        self.assertEqual(merged["stem"][4]["type"], "table")
        # 명시적 자리표시가 없던 그림(fig_unplaced)은 source 본문 바로 뒤에 배치된다
        self.assertEqual(merged["stem"][5], {"type": "figure", "fig": f1["id"]})

    def test_does_not_duplicate_existing_sub_head_and_respects_as_sub_false(self):
        target = {"stem": [{"type": "paragraph", "inlines": [T("앞")]}], "choices": {"items": []}, "figures": []}
        src = {"stem": [{"type": "paragraph", "inlines": [T("2-3. 외각의 합을 구하시오.")]}],
               "choices": {"items": [[T("1")], [T("2")]]}, "figures": []}
        m1 = merge_source_content(target, src, source_points=2.0, source_number="2-3",
                                  source_crop_ref=None, as_sub=True, store=None, created=[])
        self.assertEqual(m1["stem"][1]["type"], "sub")
        self.assertEqual(m1["stem"][1]["inlines"][0]["v"], "2-3. 외각의 합을 구하시오.")
        self.assertEqual(len(m1["choices"]["items"]), 2)   # 대상 선택지가 비어 있으면 가져온다

        m2 = merge_source_content(target, src, source_points=2.0, source_number="2-3",
                                  source_crop_ref=None, as_sub=False, store=None, created=[])
        self.assertEqual(m2["stem"][1]["type"], "paragraph")
        self.assertNotIn("points", m2["stem"][1])

    def test_has_busy_figures(self):
        self.assertIsNone(has_busy_figures({"figures": [{"state": "ready"}]}))
        self.assertEqual(has_busy_figures({"figures": [{"state": "processing"}]}), "PROBLEM_BUSY")
        self.assertEqual(has_busy_figures({"figures": [{"state": "ready", "redraw": {"state": "running"}}]}), "REDRAW_BUSY")


if __name__ == "__main__":
    unittest.main()
