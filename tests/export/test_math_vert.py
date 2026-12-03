"""집합 조건 구분선: mid·middle|·{ 안의 | 는 vert, 절댓값은 |…| 그대로."""
import pytest

from app.export.math.convert import convert


def _s(latex):
    r = convert(latex)
    assert r.ok, r.error
    return " ".join(r.script.split())


@pytest.mark.parametrize("latex", [
    r"\{x \mid x>0\}",
    r"\{x | x>0\}",
    r"\{x \, | \, x>0\}",
    r"\left\{x \middle| x>0\right\}",
    r"\left\{x | x>0\right\}",
    r"\left\{x \middle\mid x>0\right\}",
    r"\{x \in \mathbb{R} | x>0\}",
    r"a \mid b",
])
def test_separator_is_vert(latex):
    assert "vert" in _s(latex)


def test_set_with_absolute_value_condition():
    s = _s(r"\{x | |x|<1\}")
    assert "vert" in s and "|" in s


@pytest.mark.parametrize("latex", [r"|x|", r"\vert x \vert", r"\{|x|, 1\}", r"\{1, |x|\}", r"\{a+|x|\}", r"\left|x\right|"])
def test_absolute_value_stays(latex):
    s = _s(latex)
    assert "vert" not in s and "|" in s


def test_bad_middle_delimiter_is_blocked():
    assert not convert(r"\left\{x \middle/ x>0\right\}").ok
