"""선택지 그림 나누기: 그림 한 장을 같은 크기 상자 여러 개로 나눠 선택지마다 그림 하나씩 넣는다. AI를 부르지 않는다.

잘린 파일은 만들지 않는다. 그림(figures)에 choice_split={"boxes": [[x0,y0,x1,y1],...], "width_mm": ...}만 저장하고,
선택지에는 {"t":"image","fig":그림 id,"box":번호,"width_mm":...} 조각을 둔다. 내보낼 때마다 그 시점의 그림(지우개·정리 반영본)에서
잘라 넣으므로 그림을 고치면 선택지가 따라간다. 그림 자체는 choice_split이 있으면 내보내기에서 빠진다.
옛 방식(잘린 파일 ref를 가진 조각)도 그대로 내보낸다.
"""
import io

from PIL import Image, UnidentifiedImageError

from ...export.hwpx.images import ImageData
from ..adapters.inline import png_size
from ..core.errors import ApiError
from .figure_erase import MAX_PIXELS, MAX_SIDE, erase_base_ref

MIN_PX = 8   # 이보다 작게 잘리는 상자는 거절


def choice_refs(content) -> list:
    """선택지 안 image 조각의 ref 목록."""
    out = []
    for item in ((content or {}).get("choices") or {}).get("items") or []:
        for il in item or []:
            if isinstance(il, dict) and il.get("t") == "image" and il.get("ref"):
                out.append(il["ref"])
    return out


def is_box_piece(il) -> bool:
    return isinstance(il, dict) and il.get("t") == "image" and il.get("fig") is not None


def split_figure(content, fid):
    """content에서 fid 그림의 choice_split 표시를 가진 그림(없으면 None)."""
    for f in (content or {}).get("figures") or []:
        if f.get("id") == fid and isinstance(f.get("choice_split"), dict):
            return f
    return None


def strip_split(content, fid=None):
    """나누기를 푼 content: 상자 조각과 옛 잘린 파일 조각을 선택지에서 빼고(빈 선택지는 버린다) 그림의 표시를 뗀다.
    fid를 주면 그 그림의 상자 조각만 뺀다(그림 지울 때)."""
    c = content or {}
    old = set(choice_refs(c)) if fid is None else set()
    items = [[il for il in item or [] if not (is_box_piece(il) and (fid is None or il.get("fig") == fid))
              and not (isinstance(il, dict) and il.get("t") == "image" and il.get("ref") in old)]
             for item in (c.get("choices") or {}).get("items") or []]
    figures = [{k: v for k, v in f.items() if k != "choice_split"} if fid is None or f.get("id") == fid else f
               for f in c.get("figures") or []]
    return {**c, "choices": {**(c.get("choices") or {}), "items": [it for it in items if it]}, "figures": figures}


def check_boxes(data: bytes, boxes: list) -> None:
    """상자가 모두 쓸 만한 크기인지(저장 전 검사). 자르기는 내보낼 때 한다."""
    crop_boxes(data, boxes)


def resolve_choice_crops(problems: list, images):
    """내보내기 준비: 상자 조각을 그 시점의 그림에서 잘라 임시 ref로 바꾼다.
    돌려주는 것은 임시 ref까지 읽는 이미지 공급자다(나머지는 images에 맡긴다). 못 자르면 ref 없는 조각이 남아 FIGURE_MISSING이 된다."""
    extra: dict = {}

    def provider(ref):
        return extra[ref] if ref in extra else images.get(ref)

    for n, prob in enumerate(problems):
        content = prob.get("content") or {}
        items = (content.get("choices") or {}).get("items") or []
        if not any(is_box_piece(il) for it in items for il in it or []):
            continue
        crops: dict = {}   # fid → [ImageData | None]

        def crop_of(fid, box):
            if fid not in crops:
                fig = split_figure(content, fid)
                got = [None] * len(((fig or {}).get("choice_split") or {}).get("boxes") or [])
                try:
                    img = images.get(erase_base_ref(fig)) if fig else None
                    if img is not None:
                        for i, png in enumerate(crop_boxes(img.png, fig["choice_split"]["boxes"])):
                            sz = png_size(png)
                            got[i] = ImageData(png, sz[0], sz[1]) if sz else None
                except Exception:  # noqa: BLE001 — 못 자르면 조각에 ref가 없어 문항이 FIGURE_MISSING으로 빠진다
                    pass
                crops[fid] = got
            lst = crops[fid]
            return lst[box] if isinstance(box, int) and 0 <= box < len(lst) else None

        new_items = []
        for k, it in enumerate(items):
            out = []
            for il in it or []:
                if is_box_piece(il):
                    img = crop_of(il["fig"], il.get("box"))
                    rest = {a: b for a, b in il.items() if a not in ("fig", "box", "url")}
                    if img is not None:
                        ref = f"crop~{n}~{il['fig']}~{il.get('box')}"
                        extra[ref] = img
                        rest["ref"] = ref
                    out.append(rest)
                else:
                    out.append(il)
            new_items.append(out)
        problems[n] = {**prob, "content": {**content, "choices": {**content["choices"], "items": new_items}}}
    return provider


def crop_boxes(data: bytes, boxes: list) -> list:
    """data: 원본 그림(PNG 등), boxes: [x0,y0,x1,y1] 비율 목록 → 상자마다 PNG 바이트."""
    try:
        im = Image.open(io.BytesIO(data))
        w, h = im.size
        if max(w, h) > MAX_SIDE or w * h > MAX_PIXELS:
            raise ApiError(422, "FIGURE_IMAGE_INVALID")
        im.load()
        im = im.convert("L") if im.mode in ("L", "1") else im.convert("RGB")
        out = []
        for x0, y0, x1, y1 in boxes:
            px = (round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h))
            if px[2] - px[0] < MIN_PX or px[3] - px[1] < MIN_PX:
                raise ApiError(422, "REQUEST_INVALID", "나눌 범위가 너무 작아요.")
            buf = io.BytesIO()
            im.crop(px).save(buf, "PNG")
            out.append(buf.getvalue())
        return out
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ApiError(422, "FIGURE_IMAGE_INVALID") from None