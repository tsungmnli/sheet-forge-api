"""그림 AI 복원 프롬프트 v4: 선택지 그림 규칙."""
from app.recognition.llm.figure_redraw import PROMPT_PATH, PROMPT_VERSION


def test_prompt_v4_has_choices_figure_rules():
    assert PROMPT_VERSION == "figure_master_v4" and PROMPT_PATH.name == "figure_master_v4.md"
    text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "[선택지 그림]" in text
    assert text.index("[그래프]") < text.index("[선택지 그림]") < text.index("[색칠 영역]")
