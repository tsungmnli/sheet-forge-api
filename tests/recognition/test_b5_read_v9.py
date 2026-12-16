"""B5-5c~: read_v30 프롬프트와 읽기 스키마의 box·table 블록 (LLM 호출 없음)."""
from app.recognition.llm.read import PROMPT_PATH, PROMPT_VERSION, load_prompt
from app.recognition.llm.schemas import READ_SCHEMA


def test_prompt_version_and_placeholder():
    assert PROMPT_VERSION == "read_v46"
    assert PROMPT_PATH.name == "read_v46.md"
    assert PROMPT_PATH.read_text(encoding="utf-8").count("{{VOCAB}}") == 1
    text = load_prompt()
    assert "{{VOCAB}}" not in text and "\r" not in text
    assert "in_box_block" in text and "after_box_paragraphs" in text


def test_prompt_describes_box_and_table_blocks():
    text = load_prompt()
    for key in ("type=box", "type=table", "rows", "title", "unsupported_block"):
        assert key in text
    assert "(6번 규칙)" in text and "<보기> 상자의 줄마다다" not in text


def test_schema_stem_blocks():
    blocks = {b["properties"]["type"]["enum"][0]: b for b in READ_SCHEMA["properties"]["stem"]["items"]["anyOf"]}
    assert list(blocks) == ["paragraph", "box", "table"]
    assert blocks["paragraph"]["required"] == ["type", "inlines"]
    assert blocks["box"]["required"] == ["type", "title", "paragraphs"]   # title만 있는 box는 스키마에서 막는다
    assert blocks["box"]["properties"]["title"]["nullable"] is True
    assert blocks["box"]["properties"]["paragraphs"]["items"]["required"] == ["inlines"]
    assert blocks["table"]["required"] == ["type", "rows"]
    assert blocks["table"]["properties"]["rows"]["items"]["items"]["items"]["required"] == ["t", "v", "latex"]   # 행 -> 칸 -> 조각


def test_prompt_keeps_blanks_hangul_formula_and_display_lines():
    text = load_prompt()
    assert "□" in text and "(   )" in text
    assert "\\\\frac{\\\\text{(거리)}}{\\\\text{(시간)}}" in text and "절대 math에 넣지 않는다" not in text
    assert "수식만 있는 줄(3번 규칙)" in text


def test_prompt_turns_figure_choices_into_one_figure():
    text = load_prompt()
    assert "figure_choices" in text and "그림을 글로 설명하지 않는다" in text


def test_prompt_has_vertical_header_merge_example():
    text = load_prompt()
    assert "[0,0,2,1]로 적고 아래 칸은 []로 둔다" in text
    assert "확신이 없으면 합치지 말고" in text   # 보수 규칙 유지


def test_prompt_has_cell_line_break_rule():
    assert "줄바꿈 \\n을 쓴다" in load_prompt()


def test_vocab_has_set_symbols_but_not_unrenderable_negations():
    from app.recognition.llm.read import vocab_text
    v = vocab_text()
    for k in (r"\setminus", r"\subsetneq", r"\supseteq", r"\not\subset", r"\mid"):
        assert k in v
    assert r"\nsubset" not in v


def test_prompt_limits_line_breaks_to_list_marker_paragraphs():
    text = load_prompt()
    assert "목록 표식 문단 안에서 수식 조각 앞뒤로 줄이 바뀌면" in text
    assert "그 밖의 모든 문단에는" in text and "으로 내분하는 점의 좌표는" in text
    assert "수식 조각 앞뒤에서 줄이 바뀌면 이웃한 text 조각" not in text   # v24의 넓은 예외 문장


def test_prompt_turns_matching_problem_into_one_figure():
    text = load_prompt()
    assert "선 잇기 문제" in text and "그림 하나로 figures에 넣고" in text
    assert text.index("4. 그림(도형·그래프)") < text.index("선 잇기 문제") < text.index("5. 글자가 가려지거나")


def test_prompt_difficulty_mark_and_figure_in_box():
    text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "난이도 표시" in text
    assert text.index("4. 그림(도형·그래프)") < text.index("상자 안의 그림과 글") < text.index("5. 글자가 가려지거나")


def test_vocab_lists_segment_line_and_ray_marks():
    from app.recognition.llm.read import vocab_text
    v = vocab_text()
    assert "\\overleftrightarrow" in v and "\\overrightarrow" in v   # 직선·반직선을 막대(선분)로 뭉개지 않게 허용 어휘에 둔다
