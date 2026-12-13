"""읽기 결과 글 조각의 서식(bold·italic·underline·strike) 나르기.
글을 쪼개거나 합치는 보정 단계에서 서식이 사라지지 않게 하는 작은 도구들."""
from ...export.hwpx.text_style import style_mask

KEYS = ("bold", "italic", "underline", "strike")


def styled(piece: dict, src: dict) -> dict:
    """src(글 조각)의 켜진 서식을 piece(글 조각)에 복사한다. 수식·빈칸이면 그대로 둔다."""
    if piece.get("t") != "text":
        return piece
    return {**piece, **{k: True for k in KEYS if src.get(k) is True}}


def carry(src: dict, pieces: list) -> list:
    return [styled(p, src) for p in pieces]


def same_style(a: dict, b: dict) -> bool:
    return style_mask(a) == style_mask(b)
