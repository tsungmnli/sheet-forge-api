"""hwp_equation_check_3.hwpx에서 한글 렌더링을 확인한 표기."""
import pytest

from app.export.math.convert import convert


@pytest.mark.parametrize("latex,script", [
    (r"\Delta", "rm DELTA"),
    (r"10 \mod 3", "10 ` mod ` 3"),
    (r"a \leqq b", "a ≦ b"),
    (r"a \mp b", "a MINUSPLUS b"),
    (r"p \Leftarrow q", "p ` LARROW ` q"),
    (r"p \leftrightarrow q", "p ` lrarrow ` q"),
    (r"\lfloor x \rfloor", "LEFT ⌊ x RIGHT ⌋"),
    (r"\left\lceil x \right\rceil", "LEFT ⌈ x RIGHT ⌉"),
    (r"\begin{bmatrix} a & b \\ c & d \end{bmatrix}", "bmatrix{a & b # c & d}"),
    (r"\begin{vmatrix} a & b \\ c & d \end{vmatrix}", "dmatrix{a & b # c & d}"),
    (r"\binom{n}{r}", "binom {n} {r}"),
    (r"\underline{x}", "under {x}"),
    (r"\mathbf{a}", "bold {a}"),
    (r"\widehat{ABC}", "hat {rm A B C}"),
    (r"p \Rightarrow q", "p ` RARROW ` q"),
    (r"p \Leftrightarrow q", "p ` LRARROW ` q"),
])
def test_check3_scripts(latex, script):
    r = convert(latex)
    assert r.ok, r.error
    assert r.script == script
