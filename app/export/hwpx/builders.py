"""문항 → 문단 명세(ParagraphSpec) (설계 8장, S3). XML 없이 문단 구성 규칙을 테스트할 수 있게 분리."""
import re
from dataclasses import dataclass, field, replace

from ..math.blank_box import merge_split_math
from ..math.convert import convert
from ..math.split import split_hangul
from .images import load_image
from .list_marker import detect_list_item, fold_paren_roman, resolve_lists
from .preset import mm_to_hwp
from .report import ExportReport
from ...sub_questions import SUB_HEAD as _SUB_HEAD, split_sub_questions
from ...table_merges import clean_merges, clean_shade
from . import box_geometry as bg

_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

# 수식 한 줄의 추정 폭이 단 폭의 이 비율을 넘으면 `#`을 넣는다 [설계 10장, README 6.7: 90%]
EQ_WRAP_RATIO = 0.9


@dataclass(frozen=True)
class Equation:
    """문단 안의 수식 조각. script는 한글 수식 스크립트(XML 이스케이프 전)."""
    script: str
    wrapped: bool = False   # 줄바꿈 `#`이 들어갔는가(cases의 `#`은 해당 없음)
    width_em: float = 0.0   # 추정 폭(em) — 선택지 열 수 결정에 쓴다


@dataclass
class Picture:
    """문단 안의 그림 조각(hp:pic). width·height는 표시 크기(HWPUNIT). bin_id는 내보낼 때 문서 순서로 부여.
    org_w·org_h는 이미지 원본 크기(픽셀 × PX_HWP). 한글이 imgClip을 이 크기 기준으로 해석하므로 필요하다.
    0이면 표시 크기를 쓴다."""
    png: bytes
    width: int
    height: int
    bin_id: int = 0
    org_w: int = 0
    org_h: int = 0


# 빈칸 네모((가) 등): 글자 크기는 본문의 80%, 크기 비율·최소 너비는 anticipate.hwpx 샘플(9pt 글자 · 높이 1009 · 너비 4238)을 따른다.
BLANK_FONT_RATIO = 0.8
BLANK_H_RATIO = 1009 / 900     # 네모 높이 / 글자 크기
BLANK_MIN_W = 4238             # 네모 최소 너비(HWPUNIT, 약 15mm)
BLANK_TEXT_MARGIN = 283        # 네모 안쪽 좌우 여백(샘플 textMargin)
BLANK_MIN_EM, BLANK_PAD_EM = 3.7, 0.6


@dataclass
class BlankPart:
    """문단 안의 빈칸 네모 조각(글자처럼 취급하는 사각형 hp:rect). char_pr·para_pr·char_h는 내보낼 때 정한다.
    width_em은 줄·열 폭 추정용(본문 글자 크기 기준)이다."""
    text: str
    width_em: float = BLANK_MIN_EM
    char_pr: int = 0
    para_pr: int = 0
    char_h: int = 0


@dataclass
class BoxPart:
    """상자. title이 있으면 <보기> 상자(묶음 개체: 본문 글상자 + 윗선에 걸친 제목 글상자),
    title이 ""이면 제목 없는 상자(글상자 하나 — 샘플 시험지.hwpx의 조건 상자). lines는 줄마다 str | Equation 목록.
    body_pr·title_pr는 내보낼 때 StyleRegistry가 정한 문단 모양 id(제목 없는 상자는 title_pr를 쓰지 않는다)."""
    title: str
    lines: list
    geom: object
    body_pr: int = 0
    title_pr: int = 0
    tab_cols: int = 0   # 줄 안 열 수(긴 공백을 탭으로 바꾼 줄이 있을 때 2 이상). 탭 정지 계산용
    tab_w: int = 0      # 탭 정지를 나누는 줄 폭(상자 안 글 폭)
    line_lists: list = field(default_factory=list)  # 줄마다 (목록 종류, 목록 이름). 목록 줄이 아니면 ("", ""). 비어 있으면 목록 없음
    line_prs: list = field(default_factory=list)    # 줄마다 문단 모양 id(내보낼 때 정함). 비어 있으면 모두 body_pr


@dataclass
class TitlePart:
    """첫 쪽 제목 표: 1칸 표 안에 제목 문단과 부제 문단(부제는 비어 있을 수 있음). para_pr·border_id는 내보낼 때 정한다."""
    title: str
    subtitle: str
    width: int
    height: int
    title_size: int = 0   # 제목 줄 글자 크기(HWPUNIT). 부제가 없으면 제목이 큰 줄이 된다
    sub_size: int = 0
    para_pr: int = 0
    border_id: int = 0
    title_char: int = 0   # 글자 모양 id: 내보낼 때 정한다
    sub_char: int = 0
    title_font: str = ""   # 비어 있으면 본문 글꼴
    sub_font: str = ""
    title_wraps: bool = False   # 한 줄을 넘을 것으로 추정(미리보기 안내용)
    sub_wraps: bool = False


@dataclass
class TablePart:
    """표. rows는 행마다 셀(str | Equation 목록)의 목록. col_w·row_h는 HWPUNIT. cell_pr·border_id는 내보낼 때 정한다."""
    rows: list
    col_w: list
    row_h: list
    cell_pr: int = 0
    border_id: int = 0
    shaded: set = field(default_factory=set)   # 회색 음영을 칠할 (행, 열) 칸(합친 칸은 왼쪽 위 칸). 비면 음영 없음
    shade_id: int = 0   # 음영 칸의 borderFill id(exporter가 정한다)
    caption: list | None = None   # 표 제목 조각 목록(문단 조각). 한글의 표 캡션(위쪽)이 된다
    merges: list = field(default_factory=list)   # [[행, 열, 세로 칸 수, 가로 칸 수], ...] 합친 칸 묶음(0부터). 덮인 칸은 내보내지 않는다
    v_align: str = "CENTER"   # 칸 안 세로 정렬(TOP·CENTER·BOTTOM). 선택지 그림 표는 TOP
    flat: bool = False   # 표 바깥·안쪽·칸 여백을 모두 0으로 낸다(머리글이 있는 선택지 표) [anticipate.hwpx]
    col_pr: list = field(default_factory=list)   # 열마다 문단 모양(비면 cell_pr 하나를 모든 칸에 쓴다). exporter가 정한다
    diagonal: bool = False   # 왼쪽 위 칸을 대각선 머리글 칸으로 낸다(음영 포함, 첫 줄 오른쪽·다음 줄 왼쪽 정렬) [anticipate.hwpx]
    diag_id: int = 0   # 그 칸의 borderFill id(exporter가 정한다)
    diag_pr: list = field(default_factory=list)   # [첫 줄 문단 모양(오른쪽), 다음 줄 문단 모양(왼쪽)]. exporter가 정한다
    pad_x: int = 510   # 칸 좌우 여백. 칸이 좁은 본문 표는 줄인다
    font_h: int = 0   # 칸 글자 크기(HWPUNIT). 0이면 본문 크기. 칸이 좁으면 줄인다 [anticipate.hwpx]
    eq_unit: int = 0   # 칸 안 수식 baseUnit. 0이면 본문 수식 크기
    char_pr: int = 0   # 칸 글자 모양 id(exporter가 font_h로 정한다). 0이면 본문

    @property
    def width(self) -> int:
        return sum(self.col_w)

    @property
    def height(self) -> int:
        return sum(self.row_h)


class LineBreak:
    """문단 안의 강제 줄바꿈(Shift+Enter). 한글에서는 <hp:lineBreak/>로 방출한다 [sample.hwpx]."""
    __slots__ = ()


LINE_BREAK = LineBreak()


class Tab:
    """선택지 사이의 탭. 폭은 한글이 다시 계산하므로 width=0으로 방출한다 [검증 4.7.1]."""
    __slots__ = ()


TAB = Tab()

INNER_GAP_EM = 0.6   # 소문항 안에서 표·상자 앞뒤에 두는 간격(글자 크기 배수)


@dataclass
class ParagraphSpec:
    parts: list = field(default_factory=list)  # str | Equation, 순서대로
    keep_with_next: bool = False
    keep_lines: bool = False
    role: str = "body"  # number | body | sub(소문항) | choice | blank
    problem_id: str | None = None
    tab_cols: int = 0   # 선택지 행의 열 수(탭 정지 계산용). 0이면 해당 없음
    gap_em: float = 0.0  # 문단 위 간격(글자 크기 배수). 소문항 안의 표·상자·이어지는 문단에 쓴다
    list_kind: str = ""   # 목록 번호 종류(list_marker). 확정된 목록 문단만 값이 있다: 번호는 한글 문단 번호가 붙인다
    list_value: int = 0   # 후보일 때 원래 표식의 번호(1, 2, 3…) — resolve_lists가 순서를 확인한다
    list_group: str = ""  # 같은 목록(처음부터 다시 세는 단위)의 이름. 문항 id:순번
    list_parts: list | None = None  # 후보일 때 표식을 뺀 조각(확정되면 parts가 된다)

    @property
    def text(self) -> str:
        """글자 조각만 이은 문자열(수식은 제외). 테스트·디버깅용."""
        return "".join(p for p in self.parts if isinstance(p, str))


def clean_text(s: str) -> str:
    s = _BAD_XML.sub("", s)
    return s.replace("\t", " ").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _max_eq_em(layout) -> float:
    """한 줄에 허용할 수식 폭(em). em = 수식 baseUnit = 본문 글자 크기(HWPUNIT) [검증 t17a]."""
    return float("inf") if layout is None else EQ_WRAP_RATIO * layout.col_w / layout.eq_font_hwp


def _eq_ratio(layout) -> float:
    """수식 em을 글자 em으로 바꾸는 비율(수식 크기 ÷ 글자 크기). 줄 수·열 수 추정을 글자 기준으로 맞춘다."""
    return 1.0 if layout is None else layout.eq_font_hwp / layout.font_hwp


def _math_part(il: dict, pid, where: str, report: ExportReport, max_em: float):
    """math inline → Equation 또는 폴백 텍스트(str). 변환 실패는 예외가 아니라 보고로 알린다(설계 10장)."""
    latex = clean_text(str(il.get("latex", "")))
    if il.get("hwp_fix"):
        # 선생님이 '한글에서 직접 고치기'로 표시한 수식: 변환하지 않고 원본 LaTeX를 눈에 띄는 글자로 넣는다.
        # 한글에서 '수식 입력'을 찾기(Ctrl+F)로 모두 찾아 고칠 수 있다.
        now_ok = " (지금은 수식으로 바꿀 수 있어요. 웹에서 '한글에서 수정' 표시를 풀면 수식으로 나가요)" if convert(latex).ok else ""
        report.add("HWP_FIX_FLAGGED", "warn",
                   f"한글에서 직접 고치도록 표시한 수식이에요 — 원본 LaTeX를 글자로 넣음: {latex}{now_ok}", pid, where)
        return f"[한글에서 수식 입력: {latex}]"
    res = convert(latex, max_width_em=max_em, breaks=il.get("breaks"))
    if not res.ok:
        pos = "" if res.error_pos is None else f" (위치 {res.error_pos})"
        report.add("UNSUPPORTED_MATH", "warn", f"수식 변환 실패: {res.error}{pos} — 원본 LaTeX를 글자로 넣음", pid, where)
        return f"[수식 오류: {latex}]"
    for w in res.warnings:
        report.add("MATH_NOTE", "info", w, pid, where)
    if res.auto_broken:
        report.add("EQ_AUTO_BROKEN", "info", f"수식이 길어 `#` 줄바꿈 {len(res.breaks)}곳을 자동 삽입함", pid, where)
    if res.too_wide:
        report.add("EQ_TOO_WIDE", "warn",
                   f"수식 한 줄의 추정 폭({max(res.line_widths_em):.1f}em)이 단 폭의 {int(EQ_WRAP_RATIO * 100)}%를 넘는데 "
                   "더 쪼갤 곳이 없음", pid, where)
    return Equation(_BAD_XML.sub("", res.script), bool(res.breaks),
                    max(res.line_widths_em) if res.line_widths_em else res.est_width_em)


def _drop_edge_breaks(out: list) -> list:
    """문단 처음·끝의 줄바꿈과 겹친 줄바꿈은 버린다."""
    res: list = []
    for x in out:
        if x is LINE_BREAK and (not res or res[-1] is LINE_BREAK):
            continue
        res.append(x)
    while res and res[-1] is LINE_BREAK:
        res.pop()
    return res


# 빈칸((가) 등)은 한글 수식의 BOX 명령으로 낸다(anticipate.hwpx 확인). 글자처럼 취급하는 사각형을 따로 얹으면
# 수식 줄 끝에 붙어 분자·분모 안에 놓이지 않기 때문이다. 분자·분모·첨자 안은 `BOX{~(가)~}`, 그 밖은 `BOX{~~(가)~~}`.
_HOLE = re.compile(r"□(?!\s*rm\b)")   # 수식 안 빈칸 자리표시자. `□ rm ABCD`(사각형 ABCD)는 제외


def _box_script(name: str, narrow: bool) -> str:
    pad = "~" if narrow else "~~"
    return "BOX{" + pad + re.sub(r"[{}\\]", "", name) + pad + "}"


def _blanks_to_box(out: list, pid, report: ExportReport, path: str) -> list:
    """BlankPart를 수식으로 바꾼다. 같은 문단에 수식 안 자리표시자 □가 있고 개수가 빈칸 수와 같으면
    k번째 □를 k번째 빈칸의 BOX로 바꾸고 빈칸 조각은 지운다. 아니면 빈칸마다 단독 BOX 수식을 낸다(□는 그대로)."""
    blanks = [p for p in out if isinstance(p, BlankPart)]
    if not blanks:
        return out
    holes = sum(len(_HOLE.findall(p.script)) for p in out if isinstance(p, Equation))
    pair = holes == len(blanks)
    if holes and not pair:
        report.add("BLANK_HOLE_MISMATCH", "warn",
                   f"수식 안 빈칸 자리(□) {holes}개와 빈칸 {len(blanks)}개가 맞지 않아 짝짓지 않고 따로 냄", pid, path)
    queue = iter(blanks)
    res: list = []
    for p in out:
        if isinstance(p, BlankPart):
            if not pair:
                res.append(Equation(_box_script(p.text, narrow=False), False, p.width_em))
        elif pair and isinstance(p, Equation) and _HOLE.search(p.script):
            extra = 0.0

            def put(m, s=p.script):
                nonlocal extra
                b = next(queue)
                extra += max(0.0, b.width_em - 1.0)
                narrow = s[:m.start()].count("{") > s[:m.start()].count("}")   # 분수·첨자 같은 { } 안
                return " " + _box_script(b.text, narrow) + " "

            script = _HOLE.sub(put, p.script)
            res.append(Equation(script, p.wrapped, p.width_em + extra))
        else:
            res.append(p)
    return res


def _paragraph_parts(inlines: list, pid, report: ExportReport, max_em: float, path: str = "stem",
                     keep_breaks: bool = False) -> list:
    """keep_breaks가 True이면 글 안의 줄바꿈(\\n)을 LINE_BREAK 조각으로 둔다(본문 문단 전용). 아니면 공백으로 바꾼다."""
    out: list = []
    inlines = merge_split_math(fold_paren_roman(inlines))   # (i), (ii)에 의하여 의 i가 수식으로 쪼개진 것을 글로 되돌린다

    def add(x):
        if isinstance(x, str) and out and isinstance(out[-1], str):
            out[-1] += x
        elif x != "":
            out.append(x)

    for i, il in enumerate(inlines or []):
        t = il.get("t")
        where = f"{path}.inline[{i}]"
        if t == "text":
            if any(il.get(k) for k in ("bold", "underline", "fmt", "format")):
                report.add("TEXT_FORMAT_IGNORED", "info", "굵게·밑줄 서식을 무시함", pid, where)
            raw = str(il.get("v", ""))
            if keep_breaks and ("\n" in raw or "\r" in raw):
                segs = re.split(r"\r\n|\r|\n", raw)
                for k, seg in enumerate(segs):
                    if k:
                        out.append(LINE_BREAK)
                    # 줄바꿈 둘레의 공백은 지운다(줄 끝·줄 머리 공백)
                    seg = seg.rstrip() if k == 0 else seg.lstrip() if k == len(segs) - 1 else seg.strip()
                    add(clean_text(seg))
            else:
                add(clean_text(raw))
        elif t == "math":
            # 최상위 한글은 수식에서 떼어 글자로 낸다(수식 안 한글은 작게 그려진다). 한글에서 고칠 표시(hwp_fix)는 그대로 둔다.
            pieces = [("math", "")] if il.get("hwp_fix") else split_hangul(str(il.get("latex", "")))
            if len(pieces) == 1 and pieces[0][0] == "math":
                add(_math_part(il, pid, where, report, max_em))
            else:
                for kind, s in pieces:
                    if kind == "text":
                        add(clean_text(s))
                    else:
                        add(_math_part({**il, "latex": s, "breaks": None}, pid, where, report, max_em))
        elif t == "blank":
            v = clean_text(str(il.get("v", ""))).strip()
            if v:
                out.append(BlankPart(v, max(BLANK_MIN_EM, _text_em(v) * BLANK_FONT_RATIO + BLANK_PAD_EM)))
        else:
            report.add("NOT_IMPLEMENTED", "warn", f"inline 종류 '{t}'는 아직 지원하지 않아 제외함", pid, where)
    out = _blanks_to_box(out, pid, report, path)
    return _drop_edge_breaks(out) if keep_breaks else out


# ---------------------------------------------------------------- 선택지 [설계 9장, 검증 4.7.1]
# 글자 폭 계수(em) [제안]: 한글·기타 1.0, 영문·숫자 0.55(10pt 숫자 한 자리 552 관찰), 공백 0.4, 마커(①) 1.0.
CH_HANGUL, CH_ASCII, CH_SPACE, CH_MARKER = 1.0, 0.55, 0.4, 1.0
EQ_OUT_MARGIN = 112          # hp:outMargin left 56 + right 56
NEAR_LIMIT = 0.85            # 선택한 칸 폭의 85%를 넘으면 CHOICES_NEAR_LIMIT [설계 9장 6]


def marker(i: int) -> str:
    return chr(0x2460 + i)   # ① = U+2460 … ⑳


def _text_em(s: str) -> float:
    return sum(CH_SPACE if c == " " else CH_ASCII if c.isascii() else CH_HANGUL for c in s)


def item_width(parts: list, font_hwp: int, eq_hwp: int | None = None) -> float:
    """선택지 하나의 추정 폭(HWPUNIT): 마커 + 공백 + 내용. 수식은 수식 크기(eq_hwp)로 센다."""
    eq_hwp = font_hwp if eq_hwp is None else eq_hwp
    em = CH_MARKER + CH_SPACE
    eq_em = 0.0
    extra = 0
    for p in parts:
        if isinstance(p, str):
            em += _text_em(p)
        elif isinstance(p, Equation):
            eq_em += p.width_em
            extra += EQ_OUT_MARGIN
        elif isinstance(p, Picture):
            extra += p.width
        elif isinstance(p, BlankPart):
            em += p.width_em
    return em * font_hwp + eq_em * eq_hwp + extra


def choose_cols(widths: list, col_w: float, safety: float) -> int:
    """5 → 3 → 2 → 1 순으로, 선택지 수 이하이고 max(폭)×(1+여유) ≤ 칸 폭인 첫 열 수 [설계 9장 2].
    선택지가 4개면 (4, 2, 1)을 쓴다(3+1 행이 되지 않게) [제안]."""
    cnt = len(widths)
    order = (4, 2, 1) if cnt == 4 else (5, 3, 2, 1)
    mx = max(widths)
    for n in order:
        if n <= cnt and mx * (1 + safety) <= col_w / n:
            return n
    return 1


CHOICE_PIC_PAD = 200   # 선택지 그림이 두 칸에 들어가도록 남기는 여유(HWPUNIT)


def _choice_picture(il: dict, k: int, pid, report: ExportReport, layout, images, safety: float):
    """선택지 안의 그림 inline({"t":"image","ref":...,"width_mm":...}) → Picture. 못 찾으면 FIGURE_MISSING(error)을 보고하고 None.
    폭을 정하지 않으면 두 칸에 나란히 들어가는 폭(칸 폭의 절반 − 마커·공백 − 여유)과 원본 크기 중 작은 쪽을 쓴다."""
    where = f"choices[{k}]"
    img, why = load_image(images, il.get("ref"))
    if img is None:
        report.add("FIGURE_MISSING", "error", f"{why} — 문항을 제외함", pid, where)
        return None
    font = layout.font_hwp if layout else 1000
    col_w = layout.col_w if layout else float("inf")
    marker_w = (CH_MARKER + CH_SPACE) * font
    natural = img.width_px * PX_HWP
    req = _width_hwp(il.get("width_mm"))
    if req is None:
        req = min(natural, col_w / 2 / (1 + safety) - marker_w - CHOICE_PIC_PAD)
    limit = col_w - marker_w - CHOICE_PIC_PAD
    if req > limit:
        report.add("FIGURE_SHRUNK", "info", f"선택지 그림 폭 {int(req)}을 단 폭에 맞춰 {int(limit)}로 줄임", pid, where)
    w = max(1, int(min(req, limit)))
    h = max(1, round(w * img.height_px / img.width_px))
    return Picture(img.png, w, h, 0, img.width_px * PX_HWP, img.height_px * PX_HWP)


def _choice_parts(it: list, k: int, pid, report: ExportReport, layout, images, safety: float):
    """선택지 하나의 조각 목록. image inline은 Picture로, 나머지는 기존 방식으로 바꾼다. 그림을 못 찾으면 None."""
    parts: list = []
    buf: list = []

    def flush():
        for x in _paragraph_parts(buf, pid, report, float("inf"), f"choices[{k}]"):
            if isinstance(x, str) and parts and isinstance(parts[-1], str):
                parts[-1] += x
            else:
                parts.append(x)
        buf.clear()

    for il in it:
        if isinstance(il, dict) and il.get("t") == "image":
            flush()
            pic = _choice_picture(il, k, pid, report, layout, images, safety)
            if pic is None:
                return None
            parts.append(pic)
        else:
            buf.append(il)
    flush()
    return parts


def _choice_grid(parsed: list, n: int, pid, layout) -> list:
    """그림이 든 선택지: [번호 칸 | 내용 칸] × n열 표(테두리 없음, 칸 안 위쪽 정렬) 한 행씩.
    그림은 글자처럼 취급되어 글줄 맨 아래에 붙으므로, 번호를 같은 글줄에 두면 그림 아래쪽 옆에 놓인다.
    번호를 따로 칸에 넣고 위쪽 정렬하면 번호가 그림 왼쪽 위에 놓인다. 그림은 내용 칸 폭을 넘지 않게 줄인다."""
    font = layout.font_hwp if layout else 1000
    col_w = layout.col_w if layout else bg.DEFAULT_COL_W
    pct = layout.line_spacing_pct if layout else 160
    ratio = _eq_ratio(layout)
    total = bg.table_width(col_w)
    mk_w = int(CH_MARKER * font) + 2 * bg.CELL_MARGIN_X
    body_w = (total - n * mk_w) // n
    inner = max(1, body_w - 2 * bg.CELL_MARGIN_X - 40)   # 그림이 칸 안에 들어가는 최대 폭
    widths = [mk_w, body_w] * n
    widths[-1] += total - sum(widths)
    base_h = bg.row_height([(0.0, 0, False)], [mk_w], font, pct)
    rows, heights = [], []
    for r0 in range(0, len(parsed), n):
        row, h = [], base_h
        for j in range(n):
            idx = r0 + j
            if idx >= len(parsed):
                row += [[], []]
                continue
            parts = [replace(x, width=inner, height=max(1, round(x.height * inner / x.width)))
                     if isinstance(x, Picture) and x.width > inner else x for x in parsed[idx]]
            row += [[marker(idx)], parts]
            pic_h = max((x.height for x in parts if isinstance(x, Picture)), default=0)
            texts = [x for x in parts if not isinstance(x, Picture)]
            if pic_h:
                h = max(h, pic_h + 2 * bg.CELL_MARGIN_Y + 300)
            if texts:
                stat = (_cell_em(texts, ratio), sum(1 for x in texts if isinstance(x, Equation)),
                        any(isinstance(x, Equation) for x in texts))
                h = max(h, bg.row_height([stat], [body_w], font, pct))
        rows.append(row)
        heights.append(h)
    return [ParagraphSpec([TablePart(rows, widths, heights, v_align="TOP")], role="choice_grid", problem_id=pid)]


FLAT_MARKER_EM = 2.07    # 번호 칸 폭(em) [anticipate.hwpx 2377 / 글자 1150]
FLAT_ROW_RATIO = 1.7     # 최소 행 높이 / 글자 크기 [anticipate.hwpx 1951 / 1150]


def _split_tabs(parts: list) -> list:
    """TAB 자리에서 칸별 조각 목록으로 나눈다."""
    cells: list = [[]]
    for p in parts:
        if p is TAB:
            cells.append([])
        else:
            cells[-1].append(p)
    return cells


def _choice_flat_table(header_parts, parsed: list, pid, layout):
    """열 머리글이 있는 선택지: [번호 | 칸 × k] 표 한 개(테두리·여백 없음). 머리글과 값이 같은 열에 놓인다.
    머리글이 2칸 이상이고 모든 선택지가 같은 칸 수이며 그림이 없을 때만 낸다(웹의 표 모드와 같은 조건). 아니면 None."""
    if not header_parts or any(isinstance(x, Picture) for p in [header_parts, *parsed] for x in p):
        return None
    hrow = _split_tabs(_gap_to_tabs(header_parts, _CELL_GAP_RE))
    body = [_split_tabs(_gap_to_tabs(p, _CELL_GAP_RE)) for p in parsed]
    k = len(hrow)
    if k < 2 or any(len(r) != k for r in body):
        return None
    font = layout.font_hwp if layout else 1000
    pct = layout.line_spacing_pct if layout else 160
    total = int(layout.col_w) if layout else bg.DEFAULT_COL_W
    ratio = _eq_ratio(layout)
    mk_w = round(FLAT_MARKER_EM * font)
    equal = (total - mk_w) // k
    if equal < bg.MIN_COL_EM * font:
        return None
    keep = lambda cell: [x for x in cell if isinstance(x, (str, Equation))]   # 글·수식만(폭을 어림할 수 있는 조각)
    ems = [max(_cell_em(keep(r[c]), ratio) for r in [hrow, *body]) for c in range(k)]
    if all(e * font <= NEAR_LIMIT * equal for e in ems):   # 글이 짧으면 같은 폭으로 나눈다
        widths = [equal] * k
        widths[-1] += total - mk_w - sum(widths)
    else:   # 긴 칸이 있으면 글 폭에 비례해 나눈다
        widths = bg.split_widths([max(e, bg.MIN_COL_EM) for e in ems], total - mk_w)
    col_w = [mk_w, *widths]
    rows = [[[], *hrow], *[[[marker(i)], *r] for i, r in enumerate(body)]]
    heights = []
    for row in rows:
        best = 0
        for cell, cw in zip(row, col_w):
            texts = keep(cell)
            n_eq = sum(1 for x in texts if isinstance(x, Equation))
            n_rows = bg.line_rows(_cell_em(texts, ratio), n_eq, cw, font)
            best = max(best, bg.body_content_height([(n_rows, n_eq > 0)], font, pct))
        heights.append(max(round(FLAT_ROW_RATIO * font), best))
    tp = TablePart(rows, col_w, heights, v_align="CENTER", flat=True)
    return [ParagraphSpec([tp], role="choice_grid", problem_id=pid)]


def _choice_rows(items: list, pid, report: ExportReport, layout, safety: float, images=None, header_parts=None):
    """선택지 행 목록과, 머리글까지 표 하나로 냈는지(in_table)를 돌려준다. 그림을 못 찾으면 (None, False).
    열 머리글이 있고 표로 낼 수 있으면(_choice_flat_table) 머리글 줄까지 담은 표 하나를 낸다."""
    font = layout.font_hwp if layout else 1000
    col_w = layout.col_w if layout else float("inf")
    parsed = [_choice_parts(it, k, pid, report, layout, images, safety) for k, it in enumerate(items)]
    if any(p is None for p in parsed):
        return None, False   # 선택지 그림을 못 찾으면 문항을 통째로 제외한다
    flat = _choice_flat_table(header_parts, parsed, pid, layout)
    if flat:
        return flat, True
    widths = [item_width(p, font, layout.eq_font_hwp if layout else None) for p in parsed]
    n = choose_cols(widths, col_w, safety)
    if len(items) > 5:
        report.add("NOT_IMPLEMENTED", "warn", "⑥ 이상 마커는 한글에서 확인하지 않았지만 유니코드 ⑥~로 방출함", pid, "choices")
    if any(isinstance(x, Picture) for p in parsed for x in p):   # 그림이 있으면 번호가 그림 왼쪽 위에 오도록 표로 낸다
        return _choice_grid(parsed, n, pid, layout), False
    cell = col_w / n
    if max(widths) > NEAR_LIMIT * cell:
        report.add("CHOICES_NEAR_LIMIT", "warn",
                   f"선택지 추정 폭({max(widths) / cell:.0%} of 칸 폭, {n}열)이 한계에 가까움 — 한글에서 줄이 갈라지면 직접 고치세요",
                   pid, "choices")
    rows = []
    for r0 in range(0, len(parsed), n):
        row: list = []
        for j, parts in enumerate(parsed[r0:r0 + n]):
            if j:
                row.append(TAB)
            first = marker(r0 + j) + " "
            if parts and isinstance(parts[0], str):
                row.append(first + parts[0])
                row.extend(parts[1:])
            else:
                row.append(first)
                row.extend(parts)
        rows.append(ParagraphSpec(row, role="choice", problem_id=pid, tab_cols=n))
    return rows, False


def build_problem_paragraphs(problem: dict, number_text: str, report: ExportReport, layout=None,
                             safety: float = 0.10, images=None, default_fig_mm=None, sub_blank_lines: int = 0,
                             sub_points: bool = False):
    """번호 문단 + stem 문단들. keep은 문항 안에서의 위치로 정한다(마지막 문단만 keepWithNext=0) [검증 4.5].
    layout(LayoutContext)을 주면 단 폭에 맞춰 수식 `#` 줄바꿈을 결정한다. None이면 줄바꿈하지 않는다."""
    pid = problem.get("id")
    content = problem.get("content") or {}
    max_em = _max_eq_em(layout)
    # 그림 먼저 확인: 하나라도 못 찾으면 문항을 통째로 제외한다(None) [설계 13장 FIGURE_MISSING]
    figs = {"after_stem": [], "after_choices": []}
    marked = {b.get("fig") for b in content.get("stem") or [] if isinstance(b, dict) and b.get("type") == "figure"}
    inline_pics = {}   # stem 안 그림 자리표시 블록 자리에 낼 그림 {그림 id: 그림}
    missing = False
    for k, fig in enumerate(content.get("figures") or []):
        if fig.get("choice_split"):   # 선택지 그림으로 나눈 그림은 선택지 쪽으로 나간다
            continue
        place = fig.get("placement") or "after_stem"
        if place not in figs:
            report.add("NOT_IMPLEMENTED", "warn", f"placement '{place}'는 아직 지원하지 않아 after_stem으로 처리함",
                       pid, f"figures[{k}]")
            place = "after_stem"
        pic = _figure_picture(fig, k, pid, report, layout, images, default_fig_mm)
        if pic is None:
            missing = True
        elif fig.get("id") in marked:
            inline_pics[fig["id"]] = pic
        else:
            figs[place].append(pic)
    if missing:
        return None
    specs = [ParagraphSpec([number_text], role="number", problem_id=pid)]
    in_sub = False     # 소문항 머리가 나온 뒤인가(다음 소문항 머리 전까지 한 소문항)
    after_obj = False  # 바로 앞이 표·상자인가
    for bi, block in enumerate(content.get("stem") or []):
        if block.get("type") == "figure":
            pic = inline_pics.pop(block.get("fig"), None)   # 두 번째 자리표시와 없는 그림은 건너뛴다
            if pic is not None:
                specs.append(ParagraphSpec([pic], role="figure", problem_id=pid))
                after_obj = False
            continue
        if block.get("type") == "box":
            spec = _box_spec(block, bi, pid, report, layout)
            if spec is not None:
                if in_sub:
                    spec.gap_em = INNER_GAP_EM
                specs.append(spec)
                after_obj = True
            continue
        if block.get("type") == "table":
            spec = _table_spec(block, bi, pid, report, layout)
            if spec is not None:
                if in_sub:
                    spec.gap_em = INNER_GAP_EM
                specs.append(spec)
                after_obj = True
            continue
        if block.get("type", "paragraph") not in ("paragraph", "sub"):
            report.add("NOT_IMPLEMENTED", "warn", f"블록 종류 '{block.get('type')}'는 아직 지원하지 않아 제외함", pid, "stem")
            continue
        is_sub_block = block.get("type") == "sub"   # 소문항 블록: 문단 위에 간격. 옛 문단은 머리(1-1. (2))를 보고 판정한다
        pieces = split_sub_questions(block.get("inlines"))
        for si, inl in enumerate(pieces):
            cand = None if is_sub_block else detect_list_item(inl)   # 목록 표식 후보(확정은 resolve_lists)
            parts = _paragraph_parts(cand.inlines if cand else inl, pid, report, max_em,
                                     f"stem[{bi}]" + (f".{si}" if si else ""), keep_breaks=True)
            role = "body" if cand else "sub" if is_sub_block or _is_sub_head(parts) else "body"
            list_parts = None
            if cand:   # 목록이 아니면 표식을 글자로 되돌린다(번호 표식은 수식으로 내지 않는다)
                list_parts = parts
                parts = [cand.prefix + parts[0], *parts[1:]] if parts and isinstance(parts[0], str) else [cand.prefix, *parts]
            if sub_points and is_sub_block and si == len(pieces) - 1:   # 소문항 배점: 소문항 글 끝에 "[2점]"
                sp = block.get("points")
                if isinstance(sp, (int, float)) and not isinstance(sp, bool) and sp > 0:
                    parts = [*parts, f"  [{sp:g}점]"]
            spec = ParagraphSpec(parts, role=role, problem_id=pid)
            if cand:
                spec.list_kind, spec.list_value, spec.list_parts = cand.kind, cand.value, list_parts
            if role == "sub":
                if len(specs) > 1:   # 소문항 앞 빈 줄(문항 사이 빈 줄과 같은 방식). 번호 문단 바로 뒤 첫 소문항에는 넣지 않는다
                    for _ in range(sub_blank_lines):
                        gap = blank_paragraph()
                        gap.problem_id = pid   # 문항 안의 빈 줄: 아래 keep 처리로 다음 소문항과 같은 쪽에 둔다
                        specs.append(gap)
                in_sub = True
            elif in_sub and after_obj:
                spec.gap_em = INNER_GAP_EM   # 소문항 안에서 표·상자 뒤에 이어지는 글
            after_obj = False
            specs.append(spec)
    resolve_lists(specs, pid)   # 이어진 (i) (ii)… 1. 2.… 가. 나.…를 한글 문단 번호로(후보 한 개짜리·순서가 어긋난 것은 글자 그대로)
    specs.extend(ParagraphSpec([p], role="figure", problem_id=pid) for p in figs["after_stem"])
    items = [it for it in (content.get("choices") or {}).get("items") or [] if it]
    if items:
        header = (content.get("choices") or {}).get("header") or []
        hp = _choice_parts(header, "header", pid, report, layout, images, safety) if header else None
        rows, in_table = _choice_rows(items, pid, report, layout, safety, images, header_parts=hp)
        if rows is None:
            return None
        if hp and not in_table:   # 열 머리글((가) (나) (다)): 표로 못 낼 때는 번호 없이 선택지 맨 위에 한 줄로
            specs.append(ParagraphSpec(hp, role="choice", problem_id=pid))
        specs.extend(rows)
    specs.extend(ParagraphSpec([p], role="figure", problem_id=pid) for p in figs["after_choices"])
    for s in specs[:-1]:
        s.keep_with_next, s.keep_lines = True, True
    specs[-1].keep_with_next, specs[-1].keep_lines = False, True
    return specs


# ---------------------------------------------------------------- 상자 [샘플 시험지.hwpx 기준]
def _split_inline_lines(inlines):
    """인라인 목록을 text 안의 줄바꿈(\\n) 자리에서 줄별 인라인 목록으로 나눈다. 빈 줄은 버린다.
    본문 글은 줄바꿈이 공백이 되지만(clean_text), 상자 안은 사진의 줄 나눔을 지키려고 문단으로 나눈다."""
    lines = [[]]
    for il in inlines or []:
        if isinstance(il, dict) and il.get("t") == "text" and il.get("v"):
            segs = str(il["v"]).replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if segs[0]:
                lines[-1].append({**il, "v": segs[0]})
            for seg in segs[1:]:
                lines.append([{**il, "v": seg}] if seg.strip() else [])
        else:
            lines[-1].append(il)
    return [ln for ln in lines if ln]


_GAP_RE = re.compile(r"[ \u00a0\u3000]{3,}")   # 사진에서 칸을 맞추려고 띄운 긴 공백(ㄱ.  …   ㄴ.  …)


_CELL_GAP_RE = re.compile(r"[ \u00a0\u3000]{2,}")   # 선택지 표의 칸 사이(웹은 공백 네 칸으로 저장한다)


def _gap_to_tabs(parts: list, gap=_GAP_RE) -> list:
    """상자 줄 안의 긴 공백(3칸 이상)을 탭으로 바꾼다. 공백으로 칸을 맞추면 폰트·글자 크기에 따라 줄이 바뀐다.
    줄 앞뒤의 긴 공백은 버리고, 이어진 탭은 하나로 합친다."""
    out: list = []
    for p in parts:
        if not isinstance(p, str):
            out.append(p)
            continue
        for k, seg in enumerate(gap.split(p)):
            if k and (not out or out[-1] is not TAB):
                out.append(TAB)
            if seg:
                out.append(seg)
    while out and out[0] is TAB:
        out.pop(0)
    while out and out[-1] is TAB:
        out.pop()
    return out


def _col_ems(parts: list, ratio: float) -> list:
    """탭으로 나뉜 줄의 칸별 글 폭(em)."""
    cols = [0.0]
    for p in parts:
        if p is TAB:
            cols.append(0.0)
        else:
            cols[-1] += bg.text_em(p) if isinstance(p, str) else 0.0 if p is LINE_BREAK else p.width_em * ratio
    return cols


_MARKER_LIKE = re.compile(r"\(\s*(?:[ivx]{1,4}|[가-하]|[ㄱ-ㅎ]|[a-z]|\d{1,2})\s*\)")


def _group_list_lines(specs: list, group_prefix: str) -> list:
    """상자 안 목록: 항목 하나가 사진의 줄 나눔 때문에 여러 줄(문단)로 쪼개져 있으면(`(i) …일 때,` / `n²=…` / `n²은…` / `(ii) …`)
    표식 줄에 이어지는 줄을 줄바꿈으로 붙여 문단 하나로 만든 뒤 목록을 확정한다. 한글 번호는 바로 이어진 문단끼리만 세기 때문이다.
    표식 후보가 2개 미만이면 손대지 않는다. 마지막 항목은 앞 항목들의 이어지는 줄 수(가장 많은 쪽)만큼만 묶고,
    `(i), (ii)에 의하여`처럼 표식 모양으로 시작하는 줄에서 멈춘다. 목록으로 확정되지 않으면 원래 줄 그대로 돌려준다."""
    cands = [i for i, sp in enumerate(specs) if sp.list_kind]
    if len(cands) < 2:
        resolve_lists(specs, group_prefix)
        return specs
    ends = cands[1:] + [len(specs)]
    inner = [e - c - 1 for c, e in zip(cands[:-1], ends[:-1])]   # 마지막 앞 항목들의 이어지는 줄 수
    n_last = max(inner) if inner else 0
    last_end = cands[-1] + 1
    while last_end < len(specs) and last_end - cands[-1] <= n_last:
        first = specs[last_end].parts[0] if specs[last_end].parts else ""
        if specs[last_end].list_kind or (isinstance(first, str) and _MARKER_LIKE.match(first)):
            break
        last_end += 1
    ends[-1] = last_end
    out, groups, pos = [], {}, 0
    for c, e in zip(cands, ends):
        out.extend(specs[pos:c])
        head = specs[c]
        parts, lparts = list(head.parts), list(head.list_parts or [])
        for m in specs[c + 1:e]:
            if m.parts:
                parts += [LINE_BREAK, *m.parts]
                lparts += [LINE_BREAK, *m.parts]
        merged = ParagraphSpec(parts, role="body", problem_id=head.problem_id, list_kind=head.list_kind,
                               list_value=head.list_value, list_parts=lparts)
        groups[id(merged)] = specs[c:e]
        out.append(merged)
        pos = e
    out.extend(specs[pos:])
    resolve_lists(out, group_prefix)
    res = []
    for sp in out:
        members = groups.get(id(sp))
        res.extend([sp] if members is None or sp.list_group else members)   # 확정 안 된 묶음은 원래 줄로
    return res


def _box_spec(block: dict, bi: int, pid, report: ExportReport, layout):
    """box 블록({"type":"box","title":"<보기>" | "","paragraphs":[{"inlines":[...]} | [...], ...]}) → 상자 문단.
    title이 비어 있거나 없으면 제목 없는 상자(글상자 하나)로, 있으면 <보기> 상자(묶음 개체)로 만든다.
    상자 폭은 들어갈 단의 폭을 따르고(1·2·3단), 제목은 윗선 위 가로·세로 가운데에 놓는다.
    높이는 줄 수에서 추정한다(한글이 다시 계산하지 않는다)."""
    path = f"stem[{bi}]"
    col_w = layout.col_w if layout else bg.DEFAULT_COL_W
    font = layout.font_hwp if layout else 1000
    pct = layout.line_spacing_pct if layout else 160
    text_w = bg.box_width(col_w) - 2 * bg.TEXT_MARGIN
    max_em = EQ_WRAP_RATIO * text_w / layout.eq_font_hwp if layout else float("inf")
    ratio = _eq_ratio(layout)
    line_specs = []   # 줄마다 ParagraphSpec(목록 후보를 같은 규칙으로 확정하려고 본문과 같은 모양을 쓴다)
    for k, para in enumerate(block.get("paragraphs") or []):
        inl = para.get("inlines") if isinstance(para, dict) else para
        for chunk in _split_inline_lines(inl) or [inl]:   # 사진에서 줄이 바뀐 자리는 상자 안에서도 줄을 바꾼다
            cand = detect_list_item(chunk)   # 줄 맨 앞의 (i) 1. 가. 같은 표식(확정은 resolve_lists)
            parts = _gap_to_tabs(_paragraph_parts(cand.inlines if cand else chunk, pid, report, max_em,
                                                  f"{path}.paragraphs[{k}]"))
            spec = ParagraphSpec(parts, role="body", problem_id=pid)
            if cand:   # 목록이 아니면 표식을 글자로 되돌린다
                spec.list_parts = parts
                spec.parts = [cand.prefix + parts[0], *parts[1:]] if parts and isinstance(parts[0], str) else [cand.prefix, *parts]
                spec.list_kind, spec.list_value = cand.kind, cand.value
            line_specs.append(spec)
    raw_lines, plan = [], []
    for spec in line_specs:   # 상자 높이는 원래 줄 기준으로 어림한다(번호·줄 묶음과 무관)
        parts = spec.parts
        em = sum(_col_ems(parts, ratio)) + sum(1 for p in parts if p is TAB)   # 탭 하나는 1em으로 어림
        n_eq = sum(1 for p in parts if isinstance(p, Equation))
        raw_lines.append(parts)
        plan.append((bg.line_rows(em, n_eq, text_w, font), n_eq > 0))
    out_specs = _group_list_lines(line_specs, f"{pid}.box{bi}")   # 이어진 (i) (ii)…를 한글 문단 번호로(상자마다 처음부터 센다)
    lines = [sp.parts for sp in out_specs]
    if not lines:
        report.add("BOX_EMPTY", "warn", "내용이 없는 상자를 제외함", pid, path)
        return None
    tab_cols = 1 + max(sum(1 for p in ln if p is TAB) for ln in raw_lines)
    if tab_cols > 1:   # 칸이 반 폭을 넘으면 탭이 다음 정지로 밀려 어긋난다
        limit = 0.95 * text_w / tab_cols / font
        if any(em > limit for ln in raw_lines for em in _col_ems(ln, ratio) if len(_col_ems(ln, ratio)) > 1):
            report.add("BOX_TAB_NEAR_LIMIT", "warn",
                       f"상자 안 한 칸의 글이 {tab_cols}열 폭에 가까워 칸이 밀릴 수 있음 — 한글에서 어긋나면 직접 고치세요", pid, path)
    title = clean_text(str(block.get("title") or "")).strip()   # 없으면 제목 없는 상자 (<보기>를 대신 붙이지 않는다)
    geom = bg.plan_box(col_w, title, plan, font, pct)
    report.add("BOX_HEIGHT_ESTIMATED", "info",
               f"상자 높이({geom.height})는 줄 수로 추정한 값 — 한글에서 글이 넘치거나 남으면 상자 크기를 조절하세요", pid, path)
    line_lists = [(sp.list_kind, sp.list_group) for sp in out_specs] if any(sp.list_kind for sp in out_specs) else []
    return ParagraphSpec([BoxPart(bg.display_title(title), lines, geom, tab_cols=tab_cols, tab_w=int(text_w),
                                  line_lists=line_lists)],
                         role="box", problem_id=pid)


TITLE_SMALL = 2000   # 제목 표 첫 줄 20pt [sample.hwpx charPr 7]
TITLE_BIG = 3200     # 큰 줄 32pt [sample.hwpx charPr 9]
TITLE_PAD = 430      # 제목 표 높이 여유(칸 안 글은 세로 가운데라 위아래로 나뉜다) [sample.hwpx: 9032 - 8320 - 282]


def title_box_spec(title: str, subtitle: str, layout, big_font: str = "", small_font: str = "",
                   big_size: int = TITLE_BIG, small_size: int = TITLE_SMALL) -> "ParagraphSpec | None":
    """첫 쪽 제목 상자 [sample.hwpx 기준]: 본문 폭 전체의 1칸 표 하나(제목·부제를 가운데 정렬로).
    이 문단은 1단 구역에 두고, 그 뒤 첫 본문 문단에서 단 설정을 나눈다(section.render_section). 제목이 비면 None."""
    title = clean_text(title or "").strip()
    sub = clean_text(subtitle or "").strip()
    if not title:
        return None
    font = layout.font_hwp if layout else 1000
    pct = layout.line_spacing_pct if layout else 160
    width = int(layout.body_w if layout else bg.DEFAULT_COL_W)
    text_w = width - 2 * bg.CELL_MARGIN_X
    # 크기 기본값 [sample.hwpx]: 첫 줄 20pt, 둘째 줄 32pt. 빈 줄은 두지 않는다: 마지막 줄 아래의 줄간격(160%)이 이미 아래 선과의 간격이다.
    # 부제가 없으면 제목만 둘째 줄 크기(big_size). 표 높이 = 줄 높이(줄간격 포함) 합 + 칸 위아래 여백 + 여유
    # (샘플: 3200 + 5120 + 282 + 430 = 9032)
    t_size, s_size = (small_size, big_size) if sub else (big_size, 0)
    sized = [(title, t_size)] + ([(sub, s_size)] if sub else [])
    rows = [bg.line_rows(bg.text_em(t), 0, text_w, z) for t, z in sized]
    height = sum(n * round(z * pct / 100) for n, (_, z) in zip(rows, sized))
    height += 2 * bg.CELL_MARGIN_Y + TITLE_PAD
    # 글꼴: 큰 줄(부제, 없으면 제목)은 big_font, 작은 줄(제목)은 small_font. 비우면 본문 글꼴(높이 추정에는 영향 없음)
    t_font, s_font = (small_font, big_font) if sub else (big_font, "")
    return ParagraphSpec([TitlePart(title, sub, width, height, t_size, s_size, title_font=t_font, sub_font=s_font,
                                    title_wraps=rows[0] > 1, sub_wraps=bool(sub) and rows[1] > 1)],
                         role="title_box")


# ---------------------------------------------------------------- 표 [샘플 시험지.hwpx 기준]
def _cell_inlines(cell):
    return cell.get("inlines") if isinstance(cell, dict) else cell


# 표 칸 안에서 사진의 줄바꿈을 지키기 위한 줄 구분자. 본문 글은 줄바꿈이 공백이 되지만(clean_text), 칸은 이 글자로 바꿔 두었다가 내보낼 때 문단으로 나눈다.
LINE_SEP = "\u2028"


def _keep_cell_lines(inlines):
    out = []
    for il in inlines or []:
        if isinstance(il, dict) and il.get("t") == "text" and il.get("v"):
            v = str(il["v"]).replace("\r\n", "\n").replace("\r", "\n").replace("\n", LINE_SEP)
            il = {**il, "v": v}
        out.append(il)
    return out


def _cell_em(cell, ratio):
    """칸의 글 폭(em). 줄이 나뉜 칸은 가장 긴 줄의 폭."""
    lines = [0.0]
    for p in cell:
        if isinstance(p, str):
            segs = p.split(LINE_SEP)
            lines[-1] += bg.text_em(segs[0])
            lines.extend(bg.text_em(x) for x in segs[1:])
        else:
            lines[-1] += p.width_em * ratio
    return max(lines)


TABLE_NOWRAP_EM = 4.0   # 이 글자 수까지의 짧은 칸 글은 한 줄에 들어가야 한다(둥/글/다처럼 세로로 쌓이지 않게)
TABLE_MIN_COL_NEED_EM = 1.0   # 빈 열·한 글자 열에 남기는 최소 글 폭
TABLE_FIT_SLACK = 100   # 글 폭 추정 오차 여유
TABLE_PAD_NARROW = 141   # 좁은 표의 칸 좌우 여백
TABLE_GAP_CLEAR = 85   # 넓힌 표와 단 가운데(구분선) 사이에 남기는 거리
TABLE_FONT_FLOOR = 800   # 표 글자 크기 하한(HWPUNIT, 8pt) [anticipate.hwpx]


def _table_max_width(col_w, layout) -> int:
    """좁을 때 표를 넓힐 수 있는 한계. 단이 둘 이상이면 단 사이 간격의 절반까지(가운데 구분선은 넘지 않는다) [anticipate.hwpx]."""
    if layout is None or layout.col_count < 2:
        return int(col_w)
    return int(col_w) + max(0, layout.col_gap // 2 - TABLE_GAP_CLEAR)


def _fit_table(base: list, total: int, max_w: int, font: int):
    """(글자 크기, 열 폭, 칸 좌우 여백). 짧은 칸 글이 한 줄에 들어갈 때까지
    칸 여백 줄이기 → 표 넓히기 → 여백 0 순으로 해 보고, 그래도 안 되면 글자를 1pt씩 줄인다."""
    floor = min(font, TABLE_FONT_FLOOR)
    sizes = [font]
    h = (font - 1) // 100 * 100
    while h > floor:
        sizes.append(h)
        h -= 100
    if sizes[-1] > floor:
        sizes.append(floor)
    tiers = ((total, bg.CELL_MARGIN_X), (total, TABLE_PAD_NARROW), (max_w, TABLE_PAD_NARROW), (max_w, 0))
    for size in sizes:
        for width, pad in tiers:
            need = [round(max(TABLE_MIN_COL_NEED_EM, min(b, TABLE_NOWRAP_EM)) * size) + TABLE_FIT_SLACK + 2 * pad
                    for b in base]
            if sum(need) > width:
                continue
            widths = bg.split_widths([b + 2 * pad / size for b in base], width)
            if any(w < n for w, n in zip(widths, need)):   # 긴 열이 다 가져가면: 최소 폭을 먼저 주고 남는 폭만 나눈다
                want = [max(0, round(b * size) + 2 * pad - n) for b, n in zip(base, need)]
                if not sum(want):
                    want = need
                extra = width - sum(need)
                widths = [n + extra * q // sum(want) for n, q in zip(need, want)]
                widths[-1] += width - sum(widths)
            return size, widths, pad
    return sizes[-1], bg.split_widths(base, max_w), 0


TABLE_EVEN_EM = 6.0   # 머리글 열을 뺀 데이터 열이 모두 이만큼(글자 수) 이하로 짧으면 열 폭을 똑같이 나눈다 [anticipate.hwpx]


def _even_data_cols(base: list) -> list:
    """머리글 열 하나와 짧은 데이터 열 둘 이상이면 데이터 열의 글 폭을 가장 긴 열에 맞춰 같게 한다(들쭉날쭉한 열 폭 방지)."""
    if len(base) < 3 or max(base[1:]) > TABLE_EVEN_EM:
        return base
    return [base[0]] + [max(base[1:])] * (len(base) - 1)


TABLE_COMFY_COLS = 9   # 이 열 수까지는 경고 없이 낸다(머리글 열 + 데이터 8열 표가 한글에서 괜찮다고 확인됨)


def _table_spec(block: dict, bi: int, pid, report: ExportReport, layout):
    """table 블록({"type":"table","rows":[[셀, ...], ...]}; 셀 = 인라인 목록 또는 {"inlines":[...]}) → 표 문단.
    표 폭은 단 폭에서 샘플만큼 줄이되 칸이 좁으면 넓히고(_fit_table), 열 폭은 내용 길이에 비례해 나눈다. 모든 셀은 가운데 정렬.
    행이 짧으면 빈 셀로 채운다. 칸 합치기(merges)는 내보내고, 음영은 아직 지원하지 않는다."""
    path = f"stem[{bi}]"
    col_w = layout.col_w if layout else bg.DEFAULT_COL_W
    font = layout.font_hwp if layout else 1000
    pct = layout.line_spacing_pct if layout else 160
    ratio = _eq_ratio(layout)
    raw = [r for r in (block.get("rows") or []) if r]
    ncols = max((len(r) for r in raw), default=0)
    if not raw or ncols == 0:
        report.add("TABLE_EMPTY", "warn", "내용이 없는 표를 제외함", pid, path)
        return None
    all_rows = block.get("rows") or []
    merges, dropped = clean_merges(all_rows, block.get("merges")) if len(raw) == len(all_rows) else ([], 1 if block.get("merges") else 0)
    if dropped:
        report.add("TABLE_MERGE_INVALID", "warn", f"칸 합치기 {dropped}개가 올바르지 않아 합치지 않음", pid, path)
    span = {(m[0], m[1]): (m[2], m[3]) for m in merges}
    covered = {(i, j) for r0, c0, rs, cs in merges for i in range(r0, r0 + rs) for j in range(c0, c0 + cs)} - set(span)
    rows = []
    for ri, r in enumerate(raw):
        row = [_paragraph_parts(_keep_cell_lines(_cell_inlines(c)), pid, report, float("inf"), f"{path}.rows[{ri}][{ci}]")
               for ci, c in enumerate(r)]
        rows.append(row + [[] for _ in range(ncols - len(row))])
    stats = [[(_cell_em(cell, ratio),
               sum(1 for p in cell if isinstance(p, Equation)),
               any(isinstance(p, Equation) for p in cell)) for cell in row] for row in rows]
    base = [0.0] * ncols
    for ri, s in enumerate(stats):
        for j, st in enumerate(s):
            if (ri, j) in covered:
                continue
            cs = span.get((ri, j), (1, 1))[1]
            for k in range(j, j + cs):   # 가로로 합친 칸의 글 폭은 걸친 열들이 나눠 가진다
                base[k] = max(base[k], st[0] / cs)
    base = _even_data_cols(base)
    total_w = bg.table_width(col_w)
    size, widths, pad = _fit_table(base, total_w, _table_max_width(col_w, layout), font)
    if size < font:
        report.add("TABLE_FONT_SHRUNK", "info", f"표 칸에 맞춰 표 안 글자를 {size / 100:g}pt로 줄임", pid, path)
    text_w = min(widths) - 2 * pad   # 가장 좁은 열의 글 폭
    if ncols > TABLE_COMFY_COLS or text_w < size:   # 다 내되, 한글에서 칸이 좁게 나올 것 같으면 알린다
        report.add("TABLE_NARROW", "warn",
                   f"표가 {ncols}열이고 가장 좁은 열의 글 폭이 {text_w}(글자 한 칸 {int(size)})라 한글에서 칸이 좁게 나올 수 있음", pid, path)
    heights = []
    for ri, s in enumerate(stats):
        use = [(j, st) for j, st in enumerate(s) if (ri, j) not in covered and span.get((ri, j), (1, 1))[0] == 1]
        heights.append(bg.row_height([st for _, st in use],
                                     # row_height는 기본 칸 여백을 빼므로, 줄인 여백만큼 폭을 더해 넘긴다
                                     [sum(widths[j:j + span.get((ri, j), (1, 1))[1]]) + 2 * (bg.CELL_MARGIN_X - pad)
                                      for j, _ in use], size, pct))
    shade, sdropped = clean_shade(all_rows, block.get("shade")) if len(raw) == len(all_rows) else (None, 1 if block.get("shade") else 0)
    if sdropped:
        report.add("TABLE_SHADE_INVALID", "warn", f"표 음영 {sdropped}개가 올바르지 않아 칠하지 않음", pid, path)
    shaded = set()
    if shade:
        srows, scols = set(shade.get("rows") or []), set(shade.get("cols") or [])
        shaded = {(r, c) for r in range(len(rows)) for c in range(ncols)
                  if (r in srows or c in scols) and (r, c) not in covered}
    cap = block.get("caption")
    cap_parts = _paragraph_parts(_cell_inlines(cap), pid, report, float("inf"), f"{path}.caption") if cap else None
    return ParagraphSpec([TablePart(rows, widths, heights, pad_x=pad, merges=merges, shaded=shaded, caption=cap_parts or None,
                                    diagonal=block.get("diagonal") is True,
                                    font_h=size if size < font else 0,
                                    eq_unit=round((layout.eq_font_hwp if layout else font) * size / font) if size < font else 0)],
                         role="table", problem_id=pid)


# ---------------------------------------------------------------- 그림 [설계 11장, 검증 4.7.2]
PX_HWP = 75   # 96dpi 가정 1px ≈ 75 HWPUNIT [검증 4.7]


def _width_hwp(v):
    try:
        mm = float(v)
    except (TypeError, ValueError):
        return None
    return mm_to_hwp(mm) if mm > 0 else None


def _figure_picture(fig: dict, k: int, pid, report: ExportReport, layout, images, default_mm):
    """figure → Picture. 못 찾으면 FIGURE_MISSING(error)을 보고하고 None."""
    where = f"figures[{k}]"
    ref = fig.get("raw_ref") if fig.get("use") == "raw" else fig.get("clean_ref")
    img, why = load_image(images, ref)
    if img is None:
        report.add("FIGURE_MISSING", "error", f"{why} — 문항을 제외함", pid, where)
        return None
    req = _width_hwp(fig.get("width_mm")) or _width_hwp(default_mm) or img.width_px * PX_HWP
    col_w = layout.col_w if layout else float("inf")
    w = min(req, col_w)
    if w < req:  # 단 폭을 넘는 그림은 한글이 줄여 주지 않으므로 비율 유지로 축소 [검증 4.7.2]
        report.add("FIGURE_SHRUNK", "info", f"그림 폭 {req}을 단 폭 {col_w}에 맞춰 줄임", pid, where)
    w = max(1, int(w))
    h = max(1, round(w * img.height_px / img.width_px))
    if layout:
        page_h = layout.page_w if layout.landscape else layout.page_h
        avail = page_h - layout.top - layout.bottom - layout.header - layout.footer
        if h > avail:
            report.add("FIGURE_TALL", "warn", f"그림 높이 {h}가 쪽에서 쓸 수 있는 높이 {avail}(추정)를 넘음", pid, where)
    return Picture(img.png, w, h, 0, img.width_px * PX_HWP, img.height_px * PX_HWP)


# ---------------------------------------------------------------- 소문항
# 분리 규칙은 app/sub_questions.py(읽기 결과 저장 때도 같이 쓴다). split_sub_questions는 여기서도 그대로 가져다 쓸 수 있다.


def _is_sub_head(parts: list) -> bool:
    return bool(parts) and isinstance(parts[0], str) and _SUB_HEAD.match(parts[0]) is not None


_ESSAY_SUB = re.compile(r"\s*\d{1,2}-\d{1,2}[.)]")


def is_essay(problem: dict) -> bool:
    """논술형인가. 저장된 종류(source_kind: essay/normal)가 있으면 그대로 따른다.
    없으면(종류를 저장하기 전에 읽은 문항) 선택지가 없고 `1-1.` 같은 소문항 문단이 있을 때만 논술형으로 본다."""
    kind = problem.get("source_kind")
    if kind in ("essay", "normal"):
        return kind == "essay"
    content = problem.get("content") or {}
    if any((content.get("choices") or {}).get("items") or []):
        return False
    for block in content.get("stem") or []:
        if block.get("type", "paragraph") not in ("paragraph", "sub"):
            continue
        for inl in split_sub_questions(block.get("inlines")):
            first = inl[0] if inl else {}
            v = first.get("v") if first.get("t") == "text" else None
            if isinstance(v, str) and _ESSAY_SUB.match(v):
                return True
    return False


def blank_paragraph() -> ParagraphSpec:
    """문항 간 빈 문단은 문항 밖이라 keep 없음 [검증 4.5]."""
    return ParagraphSpec([], False, False, role="blank")
