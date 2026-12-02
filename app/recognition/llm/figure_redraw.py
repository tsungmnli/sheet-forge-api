"""그림 AI 복원: 마스터 프롬프트 + 선생님 한 줄 메모 -> 이미지 모델 1회 -> 새 그림.

프롬프트(figure_master_v1~)는 모델 비교 도구의 'M 마스터 + 한 줄 메모' 조건에서 옮겼다. 문장을 고치면 버전을 올린다.
비교 도구처럼 생성 설정(해상도·온도 등)과 안전 설정은 보내지 않는다. 결과는 틀릴 수 있어 자동으로 적용하지 않는다."""
import re
from pathlib import Path

from .. import meter
from ..ports import LlmLimits

PROMPT_VERSION = "figure_master_v3"
PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / (PROMPT_VERSION + ".md")
MAX_MEMO = 300
_BLANK = re.compile(r"_{3,}")   # 메모 칩의 빈칸(___). 채우지 않은 채로 AI에 보내지 않는다
DEFAULT_TIMEOUT_S = 180.0


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n")


def clean_memo(memo: str | None) -> str:
    """메모는 한 줄이다. 줄바꿈·연속 공백을 한 칸으로 줄여, 메모가 프롬프트의 새 항목처럼 보이지 않게 한다."""
    text = " ".join((memo or "").split())
    if _BLANK.search(text):
        raise ValueError("메모의 빈칸(___)을 채우거나 그 문장을 지워 주세요.")
    if len(text) > MAX_MEMO:
        raise ValueError(f"메모는 {MAX_MEMO}자까지 쓸 수 있어요.")
    return text


def build_prompt(memo: str | None = None) -> str:
    """메모가 없으면 메모 줄 자체를 붙이지 않는다."""
    text = clean_memo(memo)
    return load_prompt() + (f"\n\n선생님 메모: {text}" if text else "")


class RealRedrawer:
    """작업자가 쓰는 그림 복원기. 모델·제한 시간을 들고 있어 호출하는 쪽은 (그림, 메모)만 넘긴다."""

    def __init__(self, client, model: str, limits: LlmLimits | None = None):
        self.client, self.model, self.limits = client, model, limits

    def redraw(self, image: bytes, memo: str | None = None):
        return redraw(self.client, self.model, image, memo, limits=self.limits)


def redraw(client, model: str, image: bytes, memo: str | None = None, *, limits: LlmLimits | None = None):
    """ImageResult를 돌려준다. 실패하면 LlmError.
    과금이 큰 호출이라 자동 재시도를 하지 않는다(retries=0). 다시 만들지는 사람이 정한다."""
    limits = limits or LlmLimits(timeout_s=DEFAULT_TIMEOUT_S, retries=0)
    prompt = build_prompt(memo)
    with meter.labeled("redraw"):
        return client.generate_image(model, image, prompt, limits)
