"""내보내기 리포트·만들기 전 점검의 분류와 번호 표시 (웹이 번호 칩과 묶음 제목을 그릴 때 쓴다)."""
import re

CATEGORY_LABELS = {"content": "문제 내용 확인", "layout": "한글에서 줄·크기 확인", "setting": "모양 설정", "info": "참고"}
CATEGORY_ORDER = ("content", "layout", "setting", "info")

_CONTENT = {"UNCONFIRMED", "UNCONFIRMED_BLOCKS", "NOT_CONFIRMED", "DELETED", "FIGURE_MISSING", "UNSUPPORTED_MATH",
            "HWP_FIX_FLAGGED", "SOURCE_NUMBER_MISSING", "SOURCE_NUMBER_DUPLICATE", "SOURCE_LABEL_MISSING",
            "EMPTY_EXPORT", "TABLE_MERGE_INVALID", "TABLE_SHADE_INVALID", "BOX_EMPTY", "TABLE_EMPTY",
            "TITLE_BOX_NO_TITLE"}
_LAYOUT = {"CHOICES_NEAR_LIMIT", "EQ_TOO_WIDE", "FIGURE_TALL", "BOX_TAB_NEAR_LIMIT", "TABLE_NARROW"}
_SETTING = {"PRESET_INVALID", "FOOTER_TALL", "HEADER_MARK_TALL", "NOT_IMPLEMENTED"}


def category_of(code: str, severity: str, has_problem: bool) -> str:
    """info는 항상 '참고'. 모르는 코드는 문제가 딸려 있으면 줄·크기, 아니면 모양 설정으로 둔다."""
    if severity == "info":
        return "info"
    if code in _CONTENT:
        return "content"
    if code in _LAYOUT:
        return "layout"
    if code in _SETTING:
        return "setting"
    return "layout" if has_problem else "setting"


def number_label(number) -> str:
    """'03' → '3번', '7.' → '7번'. 숫자가 아닌 번호('논술1')는 그대로. 비면 ''."""
    s = str(number or "").strip().rstrip(".").strip()
    m = re.fullmatch(r"0*(\d+)", s)
    if m:
        return f"{int(m.group(1))}번"
    return s


def ref_label(number, source_number, position: int) -> str:
    """파일에 들어간 번호 > 원래 번호 > 문제지 안 순서 순으로 보여 준다(빠진 문제는 번호가 없다)."""
    label = number_label(number)
    if label:
        return label
    src = number_label(source_number)
    if src:
        return f"원래 {src}"
    return f"문제지 {position}번째"
