"""상자 안 그림 확인용 hwpx 생성. 한글에서 열어 모양을 본다. 사용: python scripts/check_box_pics.py OUT_DIR
만드는 파일: 1단·2단·3단 각각 <보기> 상자(ㄱ~ㄹ 그래프 네 개)와 제목 없는 상자(ㄱ·ㄴ 두 개)."""
import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx  # noqa: E402
from app.export.hwpx.images import ImageData  # noqa: E402


def graph(k: int) -> ImageData:
    w, h = 360, 270
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.line([(40, 20), (40, 230), (340, 230)], fill="black", width=2)   # 축
    d.line([(40, 220 - 30 * k), (180, 60 + 20 * k), (340, 200 - 20 * k)], fill="black", width=3)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return ImageData(buf.getvalue(), w, h)


IMGS = {f"g{k}": graph(k) for k in range(4)}
T = lambda v: {"t": "text", "v": v}  # noqa: E731
IM = lambda k: {"t": "image", "ref": f"g{k}"}  # noqa: E731


def problem():
    cells = [{"inlines": [T(s), IM(k)]} for k, s in enumerate(["ㄱ.", "ㄴ.", "ㄷ.", "ㄹ."])]
    return {"id": "p1", "status": "confirmed", "content": {"stem": [
        {"type": "paragraph", "inlines": [T("다음 그래프 중 옳은 것만을 있는 대로 고른 것은?")]},
        {"type": "box", "title": "<보기>", "paragraphs": cells},
        {"type": "box", "title": "", "paragraphs": cells[:2]},
    ]}}


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for n in (1, 2, 3):
        r = export_hwpx(ExportRequest([problem()], {"columns": {"count": n}}, ExportMeta("상자 그림", "2026-12-10T00:00:00Z"),
                                      lambda ref: IMGS.get(ref)))
        (out / f"box_pics_{n}col.hwpx").write_bytes(r.hwpx_bytes)
        print(n, "단:", [(i.code, i.message) for i in r.report.items if i.code.startswith(("BOX", "FIGURE"))])


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "out_box_pics"))
