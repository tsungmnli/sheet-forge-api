"""그림 AI 복원 프롬프트 v5: 선택지 그림·연결형 규칙."""
from app.recognition.llm.figure_redraw import PROMPT_PATH, PROMPT_VERSION


def test_prompt_v5_has_choices_figure_rules():
    assert PROMPT_VERSION == "figure_master_v6" and PROMPT_PATH.name == "figure_master_v6.md"
    text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "[선택지 그림]" in text
    assert text.index("[그래프]") < text.index("[선택지 그림]") < text.index("[연결형]") < text.index("[색칠 영역]")


def test_prompt_v5_connect_rules_keep_text_and_do_not_invent_lines():
    text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "글자를 고치거나 다듬거나 바로잡지 말고" in text
    assert "없으면 새로 만들지 마" in text
    assert "가장자리가 밝아지거나" in text


def test_prompt_v6_keeps_geometry_and_reads_region_letters():
    text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "새로 작도하지 마" in text
    assert "그 영역에 적힌 글자" in text
