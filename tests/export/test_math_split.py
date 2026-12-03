"""수식 안 최상위 한글을 글자 조각으로 떼어 내기(내보내기 전용)."""
import pytest

from app.export.hwpx.builders import Equation, _paragraph_parts
from app.export.hwpx.report import ExportReport
from app.export.math.split import split_hangul


def test_set_with_hangul_condition_is_split_around_braces():
    assert split_hangul(r"\{x \mid x는 짝수\}") == [
        ("math", r"\{x \mid x"), ("text", "는 짝수"), ("math", r"\}")]


def test_hangul_after_math():
    assert split_hangul("3x는") == [("math", "3x"), ("text", "는")]


@pytest.mark.parametrize("latex", [
    r"x \in A",
    r"\frac{\text{(거리)}}{\text{(시간)}}",
    r"\left\{x \mid x는 짝수\right\}",
    r"\text{가}x",
    r"\begin{cases}x \\ 가\end{cases}",
    r"\sqrt{가}",
    "x ∈ A",
    "30°",
])
def test_structures_and_plain_math_are_left_alone(latex):
    assert split_hangul(latex) == [("math", latex)]


def test_hangul_after_structure():
    assert split_hangul(r"\sqrt{가}나") == [("math", r"\sqrt{가}"), ("text", "나")]


def _parts(il):
    return _paragraph_parts([il], "p1", ExportReport(), float("inf"))


def test_builder_emits_equation_text_equation():
    parts = _parts({"t": "math", "latex": r"\{x \mid x는 짝수\}"})
    assert [type(p) for p in parts] == [Equation, str, Equation]
    assert parts[1] == "는 짝수"
    assert "vert" in parts[0].script and "rbrace" in parts[2].script


def test_builder_keeps_plain_math_and_hwp_fix():
    assert [type(p) for p in _parts({"t": "math", "latex": "x+1"})] == [Equation]
    fixed = _parts({"t": "math", "latex": "x는", "hwp_fix": True})
    assert len(fixed) == 1 and isinstance(fixed[0], str)
