import io
import re
import struct
import unittest
import zipfile
import zlib

from app.export.hwpx import EmptyExportError, ExportMeta, ExportRequest, export_hwpx
from app.export.hwpx.builders import Picture, build_problem_paragraphs
from app.export.hwpx.images import ImageData
from app.export.hwpx.report import ExportReport
from app.export.hwpx.validate import validate_package

META = ExportMeta("테스트", "2026-11-15T00:00:00Z")


def make_png(w, h):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + bytes((200, 200, 220)) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


IMAGES = {
    "a": ImageData(make_png(40, 30), 400, 300),
    "b": ImageData(make_png(20, 20), 200, 200),
    "tall": ImageData(make_png(20, 40), 200, 400),
    "wide": ImageData(make_png(40, 20), 400, 200),
    "small": ImageData(make_png(20, 17), 200, 170),
}
provider = IMAGES.get


def fig(ref="a", **kw):
    return {"id": "f_" + ref, "clean_ref": ref, "use": "clean", "placement": "after_stem", **kw}


def prob(figures, pid="p1", choices=None):
    c = {"stem": [{"type": "paragraph", "inlines": [{"t": "text", "v": "그림을 보고 답하시오."}]}], "figures": figures}
    if choices:
        c["choices"] = {"items": [[{"t": "text", "v": x}] for x in choices]}
    return {"id": pid, "status": "confirmed", "content": c}


def run(problems, preset=None, images=provider):
    return export_hwpx(ExportRequest(problems, preset, META, images))


def parts(r):
    z = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes))
    return {n: z.read(n) for n in z.namelist()}


def sec(r):
    return parts(r)["Contents/section0.xml"].decode()


def pic_sizes(xml):
    return re.findall(r'<hp:sz width="(\d+)" widthRelTo="ABSOLUTE" height="(\d+)"', xml.split("<hp:pic ", 1)[1])


class TestFigures(unittest.TestCase):
    def test_default_size_from_pixels(self):  # 400×300px × 75
        r = run([prob([fig()])])
        self.assertEqual(pic_sizes(sec(r))[0], ("30000", "22500"))
        self.assertNotIn("FIGURE_SHRUNK", r.report.codes())
        self.assertEqual(validate_package(r.hwpx_bytes), [])

    def test_width_mm(self):
        r = run([prob([fig(width_mm=45)])])  # 45mm = 12756
        self.assertEqual(pic_sizes(sec(r))[0], ("12756", "9567"))

    def test_preset_default_width(self):
        r = run([prob([fig()])], {"figures": {"default_width_mm": 45}})
        self.assertEqual(pic_sizes(sec(r))[0][0], "12756")

    def test_shrunk_to_column(self):
        r = run([prob([fig()])], {"columns": {"count": 3}, "margins_mm": {"left": 30, "right": 30}})
        col_w = r.layout["col_w"]
        w, h = pic_sizes(sec(r))[0]
        self.assertEqual(int(w), col_w)
        self.assertEqual(int(h), round(col_w * 300 / 400))
        self.assertIn("FIGURE_SHRUNK", r.report.codes())

    def test_tall_warning(self):
        r = run([prob([fig(width_mm=190)])], {"paper": {"kind": "A4", "width_mm": 210, "height_mm": 297}})
        self.assertNotIn("FIGURE_TALL", r.report.codes())  # 190×142mm는 쪽 안
        r = run([prob([fig("b", width_mm=190)])])  # 190×190mm
        self.assertNotIn("FIGURE_TALL", r.report.codes())
        r = run([prob([fig("b", width_mm=190)])], {"margins_mm": {"top": 100, "bottom": 5, "header": 10, "footer": 10}})
        self.assertIn("FIGURE_TALL", r.report.codes())

    def test_bindata_and_manifest(self):
        r = run([prob([fig("a"), fig("b")], "p1"), prob([fig("a")], "p2")])
        p = parts(r)
        self.assertEqual([n for n in p if n.startswith("BinData/")],
                         ["BinData/image1.png", "BinData/image2.png", "BinData/image3.png"])
        self.assertEqual(p["BinData/image2.png"], IMAGES["b"].png)
        hpf = p["Contents/content.hpf"].decode()
        for k in (1, 2, 3):
            self.assertIn(f'<opf:item id="image{k}" href="BinData/image{k}.png" media-type="image/png" isEmbeded="1"/>', hpf)
        self.assertEqual(r.report.stats["figures"], 3)
        self.assertEqual(validate_package(r.hwpx_bytes), [])

    def test_unique_ids(self):
        r = run([prob([fig("a"), fig("b")], "p1"), prob([fig("a")], "p2")])
        ids = re.findall(r'<hp:pic id="(\d+)" zOrder="(\d+)"', sec(r))
        self.assertEqual(len(set(i for i, _ in ids)), 3)
        self.assertEqual(len(set(z for _, z in ids)), 3)

    def test_missing_excludes_problem_and_keeps_numbering(self):
        r = run([prob([fig("zzz")], "bad"), prob([fig("a")], "ok")])
        self.assertIn("FIGURE_MISSING", r.report.codes())
        self.assertEqual(r.report.stats["problems"], 1)
        s = sec(r)
        self.assertIn("01", s)
        self.assertNotIn("02", s)  # 제외된 문항은 번호를 쓰지 않음

    def test_no_provider_and_all_missing(self):
        with self.assertRaises(EmptyExportError):
            run([prob([fig()])], images=None)

    def test_provider_object_and_error(self):
        class P:
            def get(self, ref):
                raise OSError("boom")
        with self.assertRaises(EmptyExportError):
            run([prob([fig()])], images=P())

    def test_not_png(self):
        bad = {"a": ImageData(b"GIF89a", 10, 10)}
        with self.assertRaises(EmptyExportError):
            run([prob([fig()])], images=bad.get)

    def test_placement_order_and_keep(self):
        r = ExportReport()
        a = build_problem_paragraphs(prob([fig()], choices=["1", "2"]), "01", r, None, 0.1, provider)
        self.assertEqual([s.role for s in a], ["number", "body", "figure", "choice"])
        b = build_problem_paragraphs(prob([fig(placement="after_choices")], choices=["1", "2"]), "01", r, None, 0.1, provider)
        self.assertEqual([s.role for s in b], ["number", "body", "choice", "figure"])
        self.assertTrue(all(s.keep_with_next for s in b[:-1]))
        self.assertFalse(b[-1].keep_with_next)
        self.assertTrue(b[-1].keep_lines)
        self.assertIsInstance(b[-1].parts[0], Picture)

    def test_deterministic(self):
        ps = [prob([fig("a")], "p1", ["1", "2", "3"])]
        self.assertEqual(run(ps).hwpx_bytes, run(ps).hwpx_bytes)

    def test_raw_use(self):
        f = {"id": "f", "raw_ref": "b", "clean_ref": "a", "use": "raw"}
        r = run([prob([f])])
        self.assertEqual(parts(r)["BinData/image1.png"], IMAGES["b"].png)

    def test_auto_size_from_bbox_wide_and_tall(self):
        # 2단 A4(단 폭 약 91mm): 가로로 긴 그림(원본 폭 92%)은 넓고 좌우 여유 있게, 세로로 긴 그림은 52mm 이내로
        two_col = {"columns": {"count": 2}}
        r_wide = run([prob([fig("wide", bbox=[0.04, 0.2, 0.96, 0.8])])], two_col)
        w_wide, h_wide = (int(x) * 25.4 / 7200 for x in pic_sizes(sec(r_wide))[0])
        self.assertGreater(w_wide, 75)   # 기존 고정 60mm보다 충분히 넓다
        self.assertLessEqual(w_wide, r_wide.layout["col_w_mm"] * 0.92 + 0.1)  # 좌우 여유 유지

        r_tall = run([prob([fig("tall", bbox=[0.32, 0.2, 0.68, 0.9])])], two_col)
        w_tall, h_tall = (int(x) * 25.4 / 7200 for x in pic_sizes(sec(r_tall))[0])
        self.assertLess(w_tall, 32)      # 기존 60mm×120mm처럼 거대해지지 않는다
        self.assertLessEqual(h_tall, 52.5)

        # 원본에서 아주 작은 도형(25% 폭)도 최소 가독 크기(34mm) 이상으로 나온다
        r_small = run([prob([fig("small", bbox=[0.35, 0.3, 0.60, 0.7])])], two_col)
        w_sm, h_sm = (int(x) * 25.4 / 7200 for x in pic_sizes(sec(r_small))[0])
        self.assertAlmostEqual(max(w_sm, h_sm), 34.0, delta=0.5)

        # 1단(약 190mm)에서도 기준 단 폭(92mm)으로 제한해 과도하게 커지지 않는다
        r_one = run([prob([fig("wide", bbox=[0.04, 0.2, 0.96, 0.8])])], {"columns": {"count": 1}})
        w_one = int(pic_sizes(sec(r_one))[0][0]) * 25.4 / 7200
        self.assertLess(w_one, 90)

    def test_explicit_width_caps_tall_portrait_height(self):
        # 고정 크기(예: 보통 60mm)라도 세로로 긴 그림(H/W=2)은 높이가 60mm를 넘지 않게 맞춘다
        r = run([prob([fig("tall", width_mm=60)])], {"columns": {"count": 2}})
        w_mm, h_mm = (int(x) * 25.4 / 7200 for x in pic_sizes(sec(r))[0])
        self.assertAlmostEqual(h_mm, 60.0, delta=0.5)
        self.assertAlmostEqual(w_mm, 30.0, delta=0.5)

    def test_standalone_figure_is_centered_with_tight_line_spacing(self):
        # 단독 그림 문단은 가운데 정렬 + 줄 간격 100%로 내보낸다
        r = run([prob([fig("a", bbox=[0.2, 0.2, 0.8, 0.7])])], {"columns": {"count": 2}})
        p = parts(r)
        s_xml = p["Contents/section0.xml"].decode()
        h_xml = p["Contents/header.xml"].decode()
        m = re.search(r'<hp:p [^>]*paraPrIDRef="(\d+)"[^>]*>(?:(?!</hp:p>).)*<hp:pic ', s_xml, re.S)
        self.assertIsNotNone(m)
        pid = m.group(1)
        pm = re.search(rf'<hh:paraPr id="{pid}" .*?</hh:paraPr>', h_xml, re.S)
        self.assertIsNotNone(pm)
        self.assertIn('<hh:align horizontal="CENTER"', pm.group(0))
        self.assertIn('<hh:lineSpacing type="PERCENT" value="100"', pm.group(0))
