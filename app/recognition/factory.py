"""B5-2c: 설정 -> PageProcessor. RECOGNITION_ENGINE=fake(기본) | real."""
import logging

from .fake import FakePageProcessor
from .ports import LlmLimits

log = logging.getLogger("sheet_forge.worker")


def build_processor(settings, client=None):
    engine = (settings.recognition_engine or "fake").strip().lower()
    if engine == "fake":
        log.warning("가짜 PageProcessor로 실행 중입니다(SHEET_FORGE_RECOGNITION_ENGINE=real로 바꾸면 실제 보정·분할을 씁니다).")
        return FakePageProcessor()
    if engine != "real":
        raise SystemExit("SHEET_FORGE_RECOGNITION_ENGINE은 fake 또는 real이어야 해요.")
    if client is None:
        if not settings.llm_api_key:
            raise SystemExit("SHEET_FORGE_RECOGNITION_ENGINE=real이면 SHEET_FORGE_LLM_API_KEY가 필요해요.")
        from .llm.client import GeminiClient
        client = GeminiClient(settings.llm_api_key, safety_threshold=settings.llm_safety_threshold)
    from .processor import RealPageProcessor
    limits = LlmLimits(timeout_s=float(settings.llm_timeout_s), max_output_tokens=8192)
    return RealPageProcessor(client, settings.segment_model, long_side=settings.segment_image_long_side, limits=limits)


# ---- B5-3b-4b-1: Recognizer ----
READ_MAX_OUTPUT = 2000   # 설계 6.3: 실측 최대 1,220토큰


def thinking_extra(model: str) -> dict:
    """설계 6.3: 추론 최소. 3.8 계열은 budget=0, 그 밖(3.5 계열)은 level=minimal. 키 이름이 공급자와 안 맞으면 호출이 400(bad_request)이 된다."""
    if "3.8" in model:
        return {"thinkingConfig": {"thinkingBudget": 0}}
    return {"thinkingConfig": {"thinkingLevel": "minimal"}}


def build_recognizer(settings, client=None):
    engine = (settings.recognition_engine or "fake").strip().lower()
    if engine == "fake":
        from .fake import FakeRecognizer
        log.warning("가짜 Recognizer로 실행 중입니다(SHEET_FORGE_RECOGNITION_ENGINE=real로 바꾸면 실제 읽기를 씁니다).")
        return FakeRecognizer()
    if engine != "real":
        raise SystemExit("SHEET_FORGE_RECOGNITION_ENGINE은 fake 또는 real이어야 해요.")
    if client is None:
        if not settings.llm_api_key:
            raise SystemExit("SHEET_FORGE_RECOGNITION_ENGINE=real이면 SHEET_FORGE_LLM_API_KEY가 필요해요.")
        from .llm.client import GeminiClient
        client = GeminiClient(settings.llm_api_key, safety_threshold=settings.llm_safety_threshold)
    from .llm.recognizer import RealRecognizer

    def limits(model, timeout_s):
        return LlmLimits(timeout_s=float(timeout_s), max_output_tokens=READ_MAX_OUTPUT,
                         generation_extra=thinking_extra(model))

    return RealRecognizer(client, settings.read_model, settings.reread_model,
                          limits=limits(settings.read_model, settings.llm_timeout_s),
                          high_limits=limits(settings.reread_model, settings.reread_timeout_s))


# ---- 그림 AI 복원 ----
def build_redrawer(settings, client=None):
    """그림 AI 복원기. fake는 모델을 부르지 않고(과금 없음), real은 이미지 모델을 1회 부른다(과금).
    FIGURE_ENGINE이 비어 있으면 RECOGNITION_ENGINE을 따른다. 읽기는 real, 그림만 fake로 둘 수 있다(웹 화면 개발용)."""
    engine = (settings.figure_engine or settings.recognition_engine or "fake").strip().lower()
    if engine == "fake":
        from .fake import FakeRedrawer
        log.warning("가짜 그림 복원기로 실행 중입니다(과금 없음, 테두리=%s 토큰=%s 지연=%dms 실패=%s). "
                    "SHEET_FORGE_FIGURE_ENGINE=real이면 실제 이미지 모델을 부릅니다.", settings.fake_redraw_mark,
                    settings.fake_redraw_tokens, settings.fake_redraw_delay_ms, settings.fake_redraw_fail or "없음")
        return FakeRedrawer(mark=settings.fake_redraw_mark, tokens=settings.fake_redraw_tokens,
                            delay_ms=settings.fake_redraw_delay_ms, fail=settings.fake_redraw_fail)
    if engine != "real":
        raise SystemExit("SHEET_FORGE_FIGURE_ENGINE(또는 RECOGNITION_ENGINE)은 fake 또는 real이어야 해요.")
    if client is None:
        if not settings.llm_api_key:
            raise SystemExit("SHEET_FORGE_RECOGNITION_ENGINE=real이면 SHEET_FORGE_LLM_API_KEY가 필요해요.")
        from .llm.client import GeminiClient
        client = GeminiClient(settings.llm_api_key, safety_threshold=settings.llm_safety_threshold)
    from .llm.figure_redraw import RealRedrawer
    # 과금이 큰 호출이라 자동 재시도(retries)를 하지 않는다. 다시 만들지는 선생님이 정한다.
    return RealRedrawer(client, settings.figure_model, LlmLimits(timeout_s=float(settings.figure_timeout_s), retries=0))


# ---- B5-4c: FigureCleaner ----
def build_cleaner(settings):
    """그림 정리기. fake(기본)는 정리 없이 원본을 돌려주고, real은 OpenCV 정리기를 쓴다(LLM 키 불필요)."""
    engine = (settings.recognition_engine or "fake").strip().lower()
    if engine == "fake":
        from .fake import FakeFigureCleaner
        log.warning("가짜 FigureCleaner로 실행 중입니다(SHEET_FORGE_RECOGNITION_ENGINE=real로 바꾸면 실제 그림 정리를 씁니다).")
        return FakeFigureCleaner()
    if engine != "real":
        raise SystemExit("SHEET_FORGE_RECOGNITION_ENGINE은 fake 또는 real이어야 해요.")
    from .vision.figure_clean import FigureCleaner
    return FigureCleaner()
