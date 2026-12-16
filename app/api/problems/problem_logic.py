"""문제 내용 처리(DB 없음): 검증, 쉬운 요약, 점검(hints·blockers), 검색용 평문, 그림 병합 (웹 REST API 설계 5.5).

content 구조는 README 6.3 그대로(stem / choices / figures). 선택지 기호와 문항 번호는 저장하지 않는다.
"""
import re
from copy import deepcopy

from ...export.math.blank_box import merge_split_math
from ...export.math.convert import convert
from ...export.math.parser import unslash_circled
from ..core.errors import ApiError
from .choice_split import is_box_piece, is_whole_figure_inline, stem_box_inlines
from .schemas_content import ContentIn
from .stem_blocks import clean_caption, iter_stem_inlines, normalize_block, stem_groups

INLINE_TYPES = ("text", "math", "image", "blank")
MAX_BLANK = 20                 # 빈칸 이름((가) 등) 최대 길이
PLACEMENTS = ("after_stem", "after_choices")
LOW_CONF = 0.7                 # 이보다 낮은 인식 신뢰도는 "여기부터 보세요"로 알린다
MAX_STEM_BLOCKS = 50
MAX_CHOICES = 10
MAX_INLINES = 300
MAX_TEXT = 5000
MAX_LATEX = 2000
MAX_FIGURES = 20
MSG_UNSUPPORTED = "이 수식은 아직 한글 수식으로 바꿀 수 없어요."
MSG_EMPTY_MATH = "수식이 비어 있어요."
MSG_MATH_NOTE = "이 수식은 한글에서 한 번 확인해 보면 좋아요."
MSG_HWP_FIX = "한글에서 직접 고칠 수식으로 표시했어요. 내보낸 한글 파일에서 '수식 입력'을 찾아 고쳐 주세요."
MSG_HWP_FIX_NOW_OK = "이 수식은 이제 한글 수식으로 바꿀 수 있어요. '한글에서 수정' 표시를 풀면 수식으로 내보내져요."
MSG_BOGI_MISSING = "문장에 '<보기>'가 빠진 것 같아요. 상자를 가리키는 말이면 '에서' 앞에 <보기>를 넣어 주세요."
_ORPHAN_BOGI = re.compile(r"(?:^|\s)에서\s*(?:옳|알맞|맞|틀|바르|해당|ㄱ)")
_TOP_TEXT = re.compile(r"^stem/\d+/inlines/\d+$")   # 상자·표 안이 아닌 본문 문단의 조각


def _bogi_missing(content: dict):
    """<보기> 상자가 있는데 문장에 조사만 남은 곳(대하여 에서 옳은 …)이 있으면 그 자리의 경로. 문장에 '보기'가 이미 있으면 없다."""
    if not any(isinstance(b, dict) and b.get("type") == "box" for b in content.get("stem") or []):
        return None
    texts = [(p, i.get("v") or "") for p, i in iter_stem_inlines(content) if _TOP_TEXT.match(p) and i.get("t") == "text"]
    if any("보기" in v for _, v in texts):
        return None
    return next((p for p, v in texts if _ORPHAN_BOGI.search(v)), None)


MSG_CHOICES_TABLE = "선택지가 표 모양이에요. 칸을 공백으로 띄워 한 줄씩 읽었으니, 머리글 줄(문제 글 끝)과 칸 순서·간격을 원본과 비교해 보세요."
MSG_FIGURE_CHOICES = "선택지가 그림이에요. 그림을 고치거나 AI로 다시 그린 뒤에는 원본과 꼭 비교해 보세요. 그래프 모양이 달라지면 정답이 바뀔 수 있어요."
MSG_FIGURE_BOX = "<보기>가 그림이에요. 그림 카드의 '그림 나누기'에서 <보기> ㄱㄴ을 골라 나눠 주세요."
MSG_FIGURE_BOX_MISSING = "<보기>가 그림인데 그림을 가져오지 못했어요. 그림을 넣은 뒤 '그림 나누기'로 나눠 주세요."
MSG_HWP_FIX_TIP = "웹에서 고칠 수 없으면 '한글에서 수정'으로 표시하고 내보낸 뒤 한글에서 고칠 수 있어요."


def empty_content() -> dict:
    return {"stem": [], "choices": {"items": [], "layout": "auto"}, "figures": []}


def iter_inlines(content: dict):
    """(경로, inline) 목록. 경로는 stem/0/inlines/3, choices/items/2/0 형식(웹이 그 자리로 이동하는 데 쓴다).
    상자·표 안의 조각은 stem/2/paragraphs/1/inlines/0, stem/3/rows/1/2/0 형식이다(stem_blocks.py)."""
    yield from iter_stem_inlines(content)
    for fi, fig in enumerate(content.get("figures") or []):
        for ii, inl in enumerate((fig or {}).get("caption") or []):
            if isinstance(inl, dict):
                yield f"figures/{fi}/caption/{ii}", inl
    for ci, item in enumerate((content.get("choices") or {}).get("items") or []):
        for ii, inl in enumerate(item or []):
            yield f"choices/items/{ci}/{ii}", inl


def heal_content(content: dict) -> dict:
    """빈칸 자리에서 쪼개진 수식을 한 수식(\\boxed)으로 합치고 원문자 앞 역슬래시를 뗀 사본. 저장값은 건드리지 않고, 사용자가 저장할 때 반영된다."""
    c = deepcopy(content)
    for g, _ in stem_groups(c):
        g[:] = merge_split_math(g)
    for item in (c.get("choices") or {}).get("items") or []:
        if isinstance(item, list):
            item[:] = merge_split_math(item)
    for _, il in iter_inlines(c):
        if isinstance(il, dict) and il.get("t") == "math" and isinstance(il.get("latex"), str):
            il["latex"] = unslash_circled(il["latex"])
    return c


def _bad(message: str) -> ApiError:
    return ApiError(422, "REQUEST_INVALID", message)


def normalize_content(content_in: ContentIn, stored_figures: list | None = None, stored_refs=()) -> dict:
    """요청의 content를 검증하고 기본값을 채운다. 그림은 서버가 관리하므로 stored_figures와 병합한다."""
    c = content_in.model_dump(exclude_none=True)
    c.setdefault("stem", [])
    c.setdefault("figures", [])
    # exclude_none이 width_mm=None(자동 크기)을 지우므로, 요청에 명시된 null은 복원한다
    for dumped, raw_fig in zip(c["figures"], content_in.figures or []):
        if isinstance(raw_fig, dict):
            if "width_mm" in raw_fig and raw_fig["width_mm"] is None:
                dumped["width_mm"] = None
        elif "width_mm" in getattr(raw_fig, "model_fields_set", ()) and raw_fig.width_mm is None:
            dumped["width_mm"] = None
    c.setdefault("choices", {"items": [], "layout": "auto"})
    c["choices"].setdefault("items", [])
    c["choices"].setdefault("layout", "auto")
    if len(c["stem"]) > MAX_STEM_BLOCKS or len(c["choices"]["items"]) > MAX_CHOICES:
        raise _bad("문단이나 선택지가 너무 많아요.")
    c["stem"] = [normalize_block(b, _bad) for b in c["stem"]]   # 상자·표는 저장 모양으로 맞추고 모양을 검사한다
    fig_ids, seen_fig, stem = {f.get("id") for f in stored_figures or []}, set(), []
    for b in c["stem"]:   # 그림 자리표시(본문·상자 안): 없는 그림(다른 곳에서 지운 그림)과 두 번째 자리표시는 오류 없이 뺀다
        if b.get("type") == "figure":
            if b["fig"] not in fig_ids or b["fig"] in seen_fig:
                continue
            seen_fig.add(b["fig"])
        elif b.get("type") == "box":
            new_paras = []
            for p in b.get("paragraphs") or []:
                inls = p.get("inlines") or []
                if any(is_whole_figure_inline(il) for il in inls):
                    kept = []
                    for il in inls:
                        if is_whole_figure_inline(il):
                            fid = il["fig"]
                            if fid not in fig_ids or fid in seen_fig:
                                continue
                            seen_fig.add(fid)
                        kept.append(il)
                    if kept:
                        new_paras.append({**p, "inlines": kept})
                else:
                    new_paras.append(p)
            b = {**b, "paragraphs": new_paras or [{"inlines": []}]}
        stem.append(b)
    c["stem"] = stem
    valid_refs = set(stored_refs)   # 선택지 그림 나누기로 만든 그림 ref
    for f in stored_figures or []:
        valid_refs.update(v for v in (f.get("id"), f.get("raw_ref"), f.get("clean_ref")) if v)
    n = 0
    for path, inl in iter_inlines(c):
        n += 1
        t = inl.get("t")
        if t not in INLINE_TYPES:
            raise _bad("알 수 없는 내용 조각이 있어요.")
        if t == "text":
            v = inl.setdefault("v", "")
            if not isinstance(v, str) or len(v) > MAX_TEXT:
                raise _bad("글이 너무 길어요.")
        elif t == "math":
            latex = inl.setdefault("latex", "")
            if not isinstance(latex, str) or len(latex) > MAX_LATEX:
                raise _bad("수식이 너무 길어요.")
        elif t == "blank":
            v = inl.setdefault("v", "")
            if not isinstance(v, str) or len(v) > MAX_BLANK:
                raise _bad("빈칸 이름이 너무 길어요.")
        elif inl.get("ref") is not None and inl["ref"] not in valid_refs:
            raise ApiError(422, "FIGURE_REF_INVALID")
        if t == "image":
            inl.pop("url", None)   # 보여 주기용 값이라 저장하지 않는다
            inl.pop("rect", None)
            if inl.get("fig") is not None:
                if inl.get("box") is not None:   # 상자 조각: 나눈 그림과 그 상자 번호여야 한다
                    boxes = next(((f.get("choice_split") or {}).get("boxes") for f in stored_figures or []
                                  if f.get("id") == inl["fig"] and isinstance(f.get("choice_split"), dict)), None)
                    if not isinstance(inl.get("box"), int) or not boxes or not 0 <= inl["box"] < len(boxes):
                        raise ApiError(422, "FIGURE_REF_INVALID")
                elif not (path.startswith("stem/") and "/paragraphs/" in path) or inl["fig"] not in fig_ids:
                    # 통째 그림 자리표시는 상자 줄 안에서만 쓸 수 있다
                    raise ApiError(422, "FIGURE_REF_INVALID")
    if n > MAX_INLINES:
        raise _bad("한 문제에 넣을 수 있는 조각 수를 넘었어요.")
    c["figures"] = merge_figures(c["figures"], stored_figures or [])
    return c


def merge_figures(submitted: list, stored: list) -> list:
    """그림은 서버가 만든 것만 있다. 요청에서는 use·placement·width_mm만 바꿀 수 있고, 모르는 그림이나 다른 ref는 거절한다.

    요청에서 빠진 그림은 지우지 않는다(지우기는 DELETE …/figures/{fid}).
    """
    by_id = {f["id"]: f for f in stored}
    edits = {}
    for f in submitted:
        cur = by_id.get(f.get("id"))
        if cur is None:
            raise ApiError(422, "FIGURE_REF_INVALID")
        for k in ("raw_ref", "clean_ref"):
            if k in f and f[k] != cur.get(k):
                raise ApiError(422, "FIGURE_REF_INVALID")
        edits[cur["id"]] = f
    out = []
    for cur in stored:
        new = dict(cur)
        f = edits.get(cur["id"])
        if f is not None:
            if "use" in f:
                if f["use"] not in ("raw", "clean"):
                    raise _bad("그림 사용 값이 올바르지 않아요.")
                new["use"] = f["use"]
            if "placement" in f:
                if f["placement"] not in PLACEMENTS:
                    raise _bad("그림 위치 값이 올바르지 않아요.")
                new["placement"] = f["placement"]
            if f.get("auto_placed") is False:   # 자동 배치 확인·옮김: 해제만 할 수 있다(켜는 건 서버만)
                new.pop("auto_placed", None)
            if any(k in f for k in ("caption", "caption_pos", "caption_align")):
                # 보낸 값만 덮어쓴 뒤 검사한다(위치만 보내도 캡션이 지워지지 않게). 캡션을 비우면 위치·정렬도 함께 지운다
                clean_caption({**new, **{k: f[k] for k in ("caption", "caption_pos", "caption_align") if k in f}}, new, _bad)
            if "width_mm" in f:
                w = f["width_mm"]
                if w is None:
                    new["width_mm"] = None
                elif isinstance(w, bool) or not isinstance(w, (int, float)) or not 5 <= w <= 400:
                    raise _bad("그림 너비 값이 올바르지 않아요.")
                else:
                    new["width_mm"] = w
        out.append(new)
    return out


def preview(content: dict, limit: int = 100) -> str:
    """목록에 보여 줄 쉬운 평문 요약. 수식은 LaTeX 원문 그대로."""
    parts = []
    for group, sep in stem_groups(content):
        for inl in group:
            t = inl.get("t")
            if t == "text":
                parts.append(inl.get("v") or "")
            elif t == "math":
                parts.append(inl.get("latex") or "")
            elif t == "blank":
                parts.append(f"[{(inl.get('v') or '').strip()}]")
        parts.append(sep)
    s = " ".join("".join(parts).split())
    return s if len(s) <= limit else s[:limit].rstrip() + "…"


def preview_tex(content: dict, limit: int = 100) -> str:
    """목록 렌더링용 요약. preview와 같지만 수식을 $…$로 감싼다. 수식은 중간에서 자르지 않는다."""
    out, n, cut = [], 0, False
    for group, _sep in stem_groups(content):
        for inl in group:
            t = inl.get("t")
            if t == "text":
                s = re.sub(r"\s+", " ", inl.get("v") or "")
                if n + len(s) > limit:
                    out.append(s[: limit - n].rstrip())
                    cut = True
                    break
                out.append(s)
                n += len(s)
            elif t == "math":
                latex = (inl.get("latex") or "").strip()
                if not latex:
                    continue
                if n + len(latex) > limit:
                    cut = True
                    break
                out.append("$" + latex + "$")
                n += len(latex)
            elif t == "blank":
                v = (inl.get("v") or "").strip()
                if v:
                    out.append(f"[{v}]")
                    n += len(v) + 2
        if cut:
            break
        out.append(" ")
    s = "".join(out).strip()
    return s + "…" if cut else s


def search_text(content: dict, limit: int = 20000) -> str:
    parts = []
    for _, inl in iter_inlines(content):
        if inl.get("t") == "text":
            parts.append(inl.get("v") or "")
        elif inl.get("t") == "math":
            parts.append(inl.get("latex") or "")
        elif inl.get("t") == "blank":
            parts.append(inl.get("v") or "")
    return " ".join(" ".join(parts).split())[:limit]


def unsupported_reason(r) -> str:
    """변환이 안 되는 까닭을 선생님이 알아볼 말로. 어떤 기호 때문인지 알려 줘야 '한글에서 고치기'로 넘길지 정할 수 있다."""
    if r.documented:
        names = ", ".join(sorted({f"\\{n}" if n.isalpha() else n for n, _ in r.documented}))
        return f"{names} 기호는 한글에서 어떻게 보일지 아직 확인하지 못했어요."
    if r.error and r.error.startswith("지원하지 않는 명령"):
        return r.error.replace("지원하지 않는 명령 ", "") + " 명령은 아직 지원하지 않아요."
    return r.error or ""


def analyze(content: dict, meta: dict | None = None):
    """(hints, blockers, has_content). hints는 저장하지 않고 읽을 때마다 계산한다.
    meta는 읽기 결과의 ocr_meta(없어도 된다). 선택지가 그림으로 읽힌 문제를 알리는 데 쓴다."""
    hints, blockers, has = [], [], False
    for path, inl in iter_inlines(content):
        t = inl.get("t")
        if t == "text":
            has = has or bool((inl.get("v") or "").strip())
        elif t == "image":
            has = True
        elif t == "blank":
            has = True
        elif t == "math":
            latex = inl.get("latex") or ""
            has = has or bool(latex.strip())
            if not latex.strip():
                blockers.append({"path": path, "code": "MATH_UNSUPPORTED", "message": MSG_EMPTY_MATH})
            elif inl.get("hwp_fix"):
                # 한글에서 직접 고치기로 표시한 수식: 변환하지 않으므로 확인 완료를 막지 않고, 내보낼 때 글자로 들어간다
                # 표시는 그대로 존중한다. 다만 지금은 변환할 수 있으면 풀어도 된다고 알려 준다.
                msg = MSG_HWP_FIX_NOW_OK if convert(latex).ok else MSG_HWP_FIX
                hints.append({"path": path, "kind": "hwp_fix", "message": msg})
            else:
                r = convert(latex)
                if not r.ok:
                    why = unsupported_reason(r)
                    blockers.append({"path": path, "code": "MATH_UNSUPPORTED",
                                     "message": " ".join(x for x in (MSG_UNSUPPORTED, why, MSG_HWP_FIX_TIP) if x)})
                elif r.warnings:
                    hints.append({"path": path, "kind": "math_warning", "message": MSG_MATH_NOTE})
        conf = inl.get("conf")
        if isinstance(conf, (int, float)) and not isinstance(conf, bool) and conf < LOW_CONF:
            hints.append({"path": path, "kind": "low_confidence"})
    bogi = _bogi_missing(content)
    if bogi:
        hints.append({"path": bogi, "kind": "bogi_missing", "message": MSG_BOGI_MISSING})
    if content.get("figures"):
        has = True
        # 선택지가 그림이면 choices가 비고 그림이 하나로 들어온다. 선택지를 직접 채웠거나 그림을 지웠으면 알리지 않는다
        if (meta or {}).get("unsupported_block") == "figure_choices" and not any((content.get("choices") or {}).get("items") or []):
            hints.append({"path": "", "kind": "figure_choices", "message": MSG_FIGURE_CHOICES})
    if (meta or {}).get("unsupported_block") == "figure_box" and not any(is_box_piece(il) for il in stem_box_inlines(content)):
        hints.append({"path": "", "kind": "figure_box",
                      "message": MSG_FIGURE_BOX if content.get("figures") else MSG_FIGURE_BOX_MISSING})
    if (meta or {}).get("unsupported_block") == "choices_table" and (content.get("choices") or {}).get("items"):
        hints.append({"path": "", "kind": "choices_table", "message": MSG_CHOICES_TABLE})
    return hints, blockers, has


def check_math(latex: str) -> dict:
    """수식 입력기용 상태 확인(스크립트는 돌려주지 않는다)."""
    if not (latex or "").strip():
        return {"status": "unsupported", "message": MSG_EMPTY_MATH, "est_width": None}
    r = convert(latex)
    if not r.ok:
        return {"status": "unsupported", "message": " ".join(x for x in (MSG_UNSUPPORTED, unsupported_reason(r)) if x),
                "est_width": None}
    width = round(float(r.est_width_em), 2)
    if r.warnings:
        return {"status": "warn", "message": MSG_MATH_NOTE, "est_width": width}
    return {"status": "ok", "message": None, "est_width": width}


def normalize_read_content(raw: dict) -> dict:
    """인식기 결과를 저장 모양으로 맞춘다. 인식된 그림은 B5에서 그림 항목과 정리 작업으로 바뀐다(지금은 비움)."""
    choices = dict(raw.get("choices") or {})
    choices.setdefault("items", [])
    choices.setdefault("layout", "auto")
    return {"stem": list(raw.get("stem") or []), "choices": choices, "figures": []}
