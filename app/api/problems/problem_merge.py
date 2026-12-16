"""다른 문제 내용(문단·소문항·상자·표·그림·선택지)을 대상 문제 뒤에 이어 붙이는 순수·저장소 보조 로직."""
import copy
import re

from ...db.ids import new_id
from ...sub_questions import starts_with_sub_head
from .choice_split import is_box_block, is_box_piece, is_text_block, is_whole_figure_inline, line_inlines

_SUB_NUM_HYPHEN = re.compile(r"^\d{1,2}-\d{1,2}$")
_SUB_NUM_PAREN = re.compile(r"^\(\d{1,2}\)$")


def _sub_prefix(number: str | None) -> str | None:
    """원래 칸 번호가 소문항 형식(2-2, (2) 등)이면 줄 머리에 붙일 표식을 돌려준다."""
    s = (number or "").strip()
    if _SUB_NUM_HYPHEN.match(s):
        return f"{s}. "
    if _SUB_NUM_PAREN.match(s):
        return f"{s} "
    return None


def _clone_ref(store, ref: str | None, cache: dict, created: list) -> str | None:
    """저장소 이미지 ref를 새 id로 복제한다(원본 문제가 지워지거나 수정돼도 대상 문제가 안전하도록)."""
    if not ref or store is None:
        return ref
    if ref in cache:
        return cache[ref]
    obj = store.get(ref)
    if obj is None:
        return ref
    new_ref = new_id("img")
    store.put(new_ref, obj[0], obj[1])
    cache[ref] = new_ref
    created.append(new_ref)
    return new_ref


def _clone_figure(store, fig: dict, src_crop_ref: str | None, cache: dict, created: list) -> dict:
    """그림 항목 하나를 새 fig id와 독립된 저장소 파일로 복제한다."""
    out = copy.deepcopy(fig)
    out["id"] = new_id("fig")
    for k in ("raw_ref", "clean_ref", "pick_ref"):
        if out.get(k):
            out[k] = _clone_ref(store, out[k], cache, created)
    if isinstance(out.get("levels"), dict):
        out["levels"] = {lv: _clone_ref(store, ref, cache, created) if ref else ref
                         for lv, ref in out["levels"].items()}
    if isinstance(out.get("redraw"), dict):
        rd = out["redraw"]
        for k in ("source_ref", "preview_ref"):
            if rd.get(k):
                rd[k] = _clone_ref(store, rd[k], cache, created)
        if isinstance(rd.get("undo"), dict) and rd["undo"].get("clean_ref"):
            rd["undo"]["clean_ref"] = _clone_ref(store, rd["undo"]["clean_ref"], cache, created)
    # 범위 고치기(RegionEditor)가 원본 문제의 크롭을 보도록 출처 크롭을 그림에 기억시킨다
    if out.get("crop_ref"):
        out["crop_ref"] = _clone_ref(store, out["crop_ref"], cache, created)
    elif src_crop_ref:
        out["crop_ref"] = src_crop_ref
    out.pop("auto_placed", None)
    return out


def _remap_inline(il: dict, id_map: dict, store, cache: dict, created: list) -> dict:
    if not isinstance(il, dict) or il.get("t") != "image":
        return il
    out = dict(il)
    if out.get("fig") in id_map:
        out["fig"] = id_map[out["fig"]]
    if out.get("ref"):
        out["ref"] = _clone_ref(store, out["ref"], cache, created)
    return out


def _referenced_fig_ids(stem: list) -> set:
    used = set()
    for blk in stem:
        if not isinstance(blk, dict):
            continue
        if blk.get("type") == "figure" and blk.get("fig"):
            used.add(blk["fig"])
        elif is_box_block(blk):
            for p in blk.get("paragraphs") or []:
                for il in line_inlines(p):
                    if is_whole_figure_inline(il):
                        used.add(il["fig"])
    return used


def _prepend_text(inlines: list, prefix: str) -> list:
    if inlines and isinstance(inlines[0], dict) and inlines[0].get("t") == "text":
        return [{**inlines[0], "v": prefix + (inlines[0].get("v") or "")}, *inlines[1:]]
    return [{"t": "text", "v": prefix}, *inlines]


def merge_source_content(target: dict, source: dict, *, source_points: float | None, source_number: str | None,
                         source_crop_ref: str | None, as_sub: bool, store, created: list) -> dict:
    """source의 본문·그림·선택지를 target 뒤에 이어 붙인 새 content dict를 돌려준다(입력 dict는 바꾸지 않는다)."""
    out = copy.deepcopy(target)
    out.setdefault("stem", [])
    out.setdefault("figures", [])
    out.setdefault("choices", {"items": [], "layout": "auto"})

    cache: dict = {}
    id_map: dict = {}
    cloned_figs = []
    for f in (source or {}).get("figures") or []:
        nf = _clone_figure(store, f, source_crop_ref, cache, created)
        if f.get("id"):
            id_map[f["id"]] = nf["id"]
        cloned_figs.append(nf)

    src_stem = []
    for blk in copy.deepcopy((source or {}).get("stem") or []):
        if not isinstance(blk, dict):
            continue
        if blk.get("type") == "figure":
            fid = blk.get("fig")
            if fid in id_map:
                src_stem.append({"type": "figure", "fig": id_map[fid]})
            continue
        if is_box_block(blk):
            blk["paragraphs"] = [
                {"inlines": [_remap_inline(il, id_map, store, cache, created) for il in line_inlines(p)]}
                for p in blk.get("paragraphs") or []
            ]
        elif is_text_block(blk):
            blk["inlines"] = [_remap_inline(il, id_map, store, cache, created) for il in blk.get("inlines") or []]
        src_stem.append(blk)

    # source 본문에 명시적 자리표시가 없던 그림(after_stem 등)은 source 본문 바로 뒤에 배치해
    # 뒤에 다른 문제를 더 합쳐도 원래 소문항 아래에 남게 한다
    placed = _referenced_fig_ids(src_stem)
    for nf in cloned_figs:
        if not nf.get("choice_split") and nf["id"] not in placed:
            src_stem.append({"type": "figure", "fig": nf["id"]})

    # 소문항으로 붙이기: 첫 블록이 문단·소문항이면 sub로 맞추고, 번호 표식이 빠졌으면 보충, 배점도 이관한다
    if as_sub and src_stem and is_text_block(src_stem[0]):
        first = src_stem[0]
        first["type"] = "sub"
        inls = first.get("inlines") or []
        if not starts_with_sub_head(inls):
            prefix = _sub_prefix(source_number)
            if prefix:
                first["inlines"] = _prepend_text(inls, prefix)
        has_sub_pts = any(
            isinstance(b, dict) and b.get("type") == "sub" and isinstance(b.get("points"), (int, float))
            and not isinstance(b.get("points"), bool) and b["points"] > 0
            for b in src_stem
        )
        if not has_sub_pts and isinstance(source_points, (int, float)) and not isinstance(source_points, bool) and source_points > 0:
            first["points"] = float(source_points)

    out["stem"].extend(src_stem)
    out["figures"].extend(cloned_figs)

    # 대상에 선택지가 없고 가져오는 문제에 선택지가 있으면 함께 가져온다
    src_choices = (source or {}).get("choices") or {}
    tgt_choices = out.get("choices") or {"items": [], "layout": "auto"}
    if not (tgt_choices.get("items") or []) and (src_choices.get("items") or []):
        new_items = [[_remap_inline(il, id_map, store, cache, created) for il in it or []]
                     for it in src_choices["items"]]
        new_ch = {**copy.deepcopy(src_choices), "items": new_items}
        out["choices"] = new_ch

    return out


def clone_crop_ref(store, ref: str | None, created: list) -> str | None:
    """원본 크롭 이미지 ref를 복제한다."""
    return _clone_ref(store, ref, {}, created)


def has_busy_figures(content: dict | None) -> str | None:
    """처리 중이거나 AI 복원 중인 그림이 있으면 오류 코드를 돌려준다."""
    for f in (content or {}).get("figures") or []:
        if f.get("state") == "processing":
            return "PROBLEM_BUSY"
        if (f.get("redraw") or {}).get("state") == "running":
            return "REDRAW_BUSY"
    return None


def merged_points(target_points: float | None, stem: list) -> float | None:
    """소문항 배점이 하나라도 있으면 그 합계(웹 effectivePoints·한글 내보내기와 같은 규칙), 없으면 기존 총점을 유지한다."""
    pts = [b["points"] for b in stem
           if isinstance(b, dict) and b.get("type") == "sub"
           and isinstance(b.get("points"), (int, float)) and not isinstance(b.get("points"), bool) and b["points"] > 0]
    return round(sum(pts), 2) if pts else target_points
