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
    """그림 나누기(choice_split)로 만든 조각: fig와 box(상자 번호)가 모두 있다."""
    return isinstance(il, dict) and il.get("t") == "image" and il.get("fig") is not None and il.get("box") is not None


def is_whole_figure_inline(il) -> bool:
    """상자 안에 통째로 넣은 그림 자리표시: fig만 있고 box(나누기 번호)가 없다."""
    return isinstance(il, dict) and il.get("t") == "image" and il.get("fig") is not None and il.get("box") is None


BOGI_LABELS = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊ"


def split_target(fig) -> str:
    """나눈 조각이 가는 곳: "choices"(선택지, 옛 값 포함) | "box"(<보기> 상자)."""
    cs = (fig or {}).get("choice_split")
    return (cs.get("target") if isinstance(cs, dict) else None) or "choices"


def line_inlines(line) -> list:
    return (line.get("inlines") if isinstance(line, dict) else line) or []


def is_box_block(block) -> bool:
    return isinstance(block, dict) and block.get("type") == "box"


def stem_box_inlines(content):
    for block in (content or {}).get("stem") or []:
        if is_box_block(block):
            for line in block.get("paragraphs") or []:
                yield from line_inlines(line)


def is_text_block(block) -> bool:
    """문단·소문항 블록."""
    return isinstance(block, dict) and block.get("type", "paragraph") in ("paragraph", "sub")


def stem_piece_inlines(content):
    """그림 조각이 들어갈 수 있는 stem의 모든 자리: 문단·소문항과 상자 줄."""
    yield from stem_box_inlines(content)
    for block in (content or {}).get("stem") or []:
        if is_text_block(block):
            yield from block.get("inlines") or []


def map_inlines(content, fn):
    """선택지·문단·소문항·상자 줄의 조각마다 fn을 적용한 사본."""
    new = dict(content)
    choices = content.get("choices") or {}
    if choices.get("items"):
        new["choices"] = {**choices, "items": [[fn(il) for il in it or []] for it in choices["items"]]}
    if content.get("stem"):
        new["stem"] = [{**b, "paragraphs": [{**(line if isinstance(line, dict) else {}),
                                             "inlines": [fn(il) for il in line_inlines(line)]}
                                            for line in b.get("paragraphs") or []]}
                       if is_box_block(b)
                       else {**b, "inlines": [fn(il) for il in b.get("inlines") or []]} if is_text_block(b)
                       else b for b in content["stem"]]
    return new


def put_sub_pieces(stem: list, fid: str, count: int, width_mm) -> list:
    """i번째 소문항에 i번째 그림 조각을 붙인 stem 사본. 소문항 글은 지우지 않고, 모자라면 `(n)` 소문항을 만든다."""
    def mine(il):
        return is_box_piece(il) and il.get("fig") == fid

    stem = [{**b, "inlines": [il for il in b.get("inlines") or [] if not mine(il)]} if is_text_block(b) else b
            for b in stem]
    subs = [n for n, b in enumerate(stem) if isinstance(b, dict) and b.get("type") == "sub"]
    for i in range(count):
        piece = {"t": "image", "fig": fid, "box": i, **({"width_mm": width_mm} if width_mm else {})}
        if i < len(subs):
            b = stem[subs[i]]
            stem[subs[i]] = {**b, "inlines": [*b["inlines"], piece]}
        else:
            at = subs[-1] + 1 if subs else len(stem)
            stem.insert(at, {"type": "sub", "inlines": [{"t": "text", "v": f"({i + 1})"}, piece]})
            subs.append(at)
    return stem


def put_box_lines(stem: list, fid: str, count: int, width_mm) -> list:
    """<보기> 상자에 `ㄱ. + 그림 조각` 줄을 넣은 stem 사본.
    이미 이 그림의 줄이 있으면(네모를 고쳐 다시 저장) 순서·기호·다른 줄은 두고 폭과 개수만 맞춘다.
    처음이면 <보기> 상자(없으면 문제 글 끝에 새로 만든다)의 내용을 통째로 바꾼다."""
    width = {"width_mm": width_mm} if width_mm else {}

    def piece(i):
        return {"t": "image", "fig": fid, "box": i, **width}

    def new_line(i):
        return {"inlines": [{"t": "text", "v": f"{BOGI_LABELS[i]}."}, piece(i)]}

    def mine(il):
        return is_box_piece(il) and il.get("fig") == fid

    stem = list(stem)
    at = next((n for n, b in enumerate(stem) if is_box_block(b)
               and any(mine(il) for line in b.get("paragraphs") or [] for il in line_inlines(line))), None)
    if at is not None:
        lines, seen, last = [], set(), 0
        for line in stem[at].get("paragraphs") or []:
            inlines = line_inlines(line)
            if not any(mine(il) for il in inlines):
                lines.append(line)
                continue
            kept = [piece(il["box"]) if mine(il) else il for il in inlines
                    if not (mine(il) and il.get("box", count) >= count)]
            if any(mine(il) for il in kept):
                seen.update(il["box"] for il in kept if mine(il))
                lines.append({"inlines": kept})
                last = len(lines)
        lines[last:last] = [new_line(i) for i in range(count) if i not in seen]
        stem[at] = {**stem[at], "paragraphs": lines}
        return stem

    box = {"type": "box", "title": "<보기>", "paragraphs": [new_line(i) for i in range(count)]}
    at = next((n for n, b in enumerate(stem)
               if is_box_block(b) and "보기" in str(b.get("title") or "").replace(" ", "")), None)
    if at is None:
        return [*stem, box]
    stem[at] = {**stem[at], "paragraphs": box["paragraphs"]}
    return stem


def split_figure(content, fid):
    """content에서 fid 그림의 choice_split 표시를 가진 그림(없으면 None)."""
    for f in (content or {}).get("figures") or []:
        if f.get("id") == fid and isinstance(f.get("choice_split"), dict):
            return f
    return None


def strip_split(content, fid=None):
    """나누기를 푼 content: 선택지·<보기> 상자의 상자 조각(과 옛 잘린 파일 조각)을 빼고 그림의 표시를 뗀다.
    fid를 주면 그 그림 것만 뺀다. 상자에서는 조각이 있던 줄을 통째로(기호까지) 빼고, 상자 자체는 남긴다."""
    c = content or {}
    figures = c.get("figures") or []
    target = None if fid is None else split_target(next((f for f in figures if f.get("id") == fid), None))

    def mine(il):
        return is_box_piece(il) and (fid is None or il.get("fig") == fid)

    new = {**c, "figures": [{k: v for k, v in f.items() if k != "choice_split"} if fid is None or f.get("id") == fid
                            else f for f in figures]}
    if target in (None, "choices"):   # <보기>·소문항용 그림만 풀 때는 선택지를 건드리지 않는다
        old = set(choice_refs(c))
        items = [[il for il in item or [] if not mine(il)
                  and not (isinstance(il, dict) and il.get("t") == "image" and il.get("ref") in old)]
                 for item in (c.get("choices") or {}).get("items") or []]
        new["choices"] = {**(c.get("choices") or {}), "items": [it for it in items if it]}
    if c.get("stem"):
        stem = []
        for block in c["stem"]:
            if is_box_block(block):
                lines = block.get("paragraphs") or []
                kept = [line for line in lines if not any(mine(il) for il in line_inlines(line))]
                if len(kept) != len(lines):
                    block = {**block, "paragraphs": kept or [{"inlines": []}]}
            elif is_text_block(block) and any(mine(il) for il in block.get("inlines") or []):
                block = {**block, "inlines": [il for il in block["inlines"] if not mine(il)]}
            stem.append(block)
        new["stem"] = stem
    return new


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
        if not any(is_box_piece(il) for il in [*(x for it in items for x in it or []), *stem_piece_inlines(content)]):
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

        def fill(il):
            if not is_box_piece(il):
                return il
            img = crop_of(il["fig"], il.get("box"))
            rest = {a: b for a, b in il.items() if a not in ("fig", "box", "url", "rect")}
            rest["split_piece"] = True   # 내보내기가 문단·소문항에서는 나눈 조각만 그림으로 낸다
            if img is not None:
                ref = f"crop~{n}~{il['fig']}~{il.get('box')}"
                extra[ref] = img
                rest["ref"] = ref
            return rest

        problems[n] = {**prob, "content": map_inlines(content, fill)}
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