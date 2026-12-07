"""짝이 갈라진 괄호는 지원 안 함이 아니라 일반 괄호로 변환된다 (한글로 쪼개진 수식 조각, 직접 입력한 { })."""
import pytest

from app.export.math.convert import convert


@pytest.mark.parametrize("latex", ["(", ")", "[", "]", "\\{", "\\}", "{", "}", "\\left(", "\\right)", "\\left\\{", "\\right\\}", "\\left[", "\\right]"])
def test_single_delimiter_piece_converts(latex):
    r = convert(latex)
    assert r.ok, (latex, r.error)
    assert r.script.strip() != ""


def test_unpaired_left_right_warn_and_drop_size_commands():
    r = convert("\\left( x+1")
    assert r.ok and "\\left" not in r.script.upper() and "LEFT" not in r.script
    assert any(w.startswith("PAREN_UNPAIRED") for w in r.warnings)


def test_paired_left_right_unchanged():
    r = convert("\\left( x \\right)")
    assert r.ok and "LEFT" in r.script and not any(w.startswith("PAREN_UNPAIRED") for w in r.warnings)


def test_raw_braces_become_literal_only_when_unmatched():
    r = convert("x}")
    assert r.ok and any(w.startswith("BRACE_LITERAL") for w in r.warnings)
    r = convert("\\frac{a}{b}")
    assert r.ok and not any(w.startswith("BRACE_LITERAL") for w in r.warnings)
