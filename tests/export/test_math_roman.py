"""rm/it 기준(1단계) 테스트. 공백은 무시하고 비교한다."""
import re

import pytest

from app.export.math.convert import convert


def _n(s):
    return re.sub(r"\s+", "", s)


CASES = [
    (r"\triangle ABC", "rm TRIANGLE A B C"),            # 대문자 → rm (끝이면 it 생략)
    (r"\angle A = 30^\circ", "rm angle A it = 30°"),    # rm 뒤에는 it로 되돌림
    (r"\overline{AB}", "bar {rm A B}"),
    (r"x+y", "x+y"),                                     # 소문자 변수는 it
    (r"6cm", "6 rm c m"),                                # 숫자 뒤 단위는 rm
    (r"3cm+x", "3 rm c m it + x"),
    (r"3m", "3 rm m"),                                   # 변수 m이 따로 없으면 한 글자 단위도 rm
    (r"5\mathit{m}", "5{m}"),                              # \mathit은 이탤릭 고정: 변수 m이 없어도 단위로 안 본다
    (r"y=mx-5m", "y=mx-5m"),                             # 같은 식에 변수 m이 있으면 5m은 변수(이탤릭)
    (r"F(x)", "F (x)"),                                  # 함수 이름은 it
    (r"A^{c}", "rm A it ^{rm C it}"),                  # 여집합 A^c: 밑과 C 모두 rm
    (r"\mathrm{AB}+x", "rm A B it + x"),                # 이미 rm이면 그대로
    # 2단계: 합동·프라임
    (r"\triangle ABE \equiv \triangle BCF", "rm TRIANGLE A B E EQUIV TRIANGLE B C F"),
    (r"B'", "rm B prime"),
    (r"B^{\prime}", "rm B prime"),
    (r"A'B'C'", "rm A prime B prime C prime"),
    (r"B'C = 3", "rm B prime C it = 3"),
    (r"F'(x)", "F prime (x)"),                          # 도함수 F'(x)는 it
    (r"x'", "x prime"),
    # 3단계: 닮음·합동
    (r"\triangle ABC \sim \triangle DEF", "rm TRIANGLE A B C SIM TRIANGLE D E F"),
    (r"\triangle ABC \cong \triangle DEF", "rm TRIANGLE A B C CONG TRIANGLE D E F"),
]


def test_variable_anywhere_blocks_single_letter_unit():
    """분수 안의 5m도 식 어딘가에 변수 m이 있으면 단위가 아니다(전부 이탤릭)."""
    r = convert(r"\frac{5m}{2}=mx")
    assert r.ok, r.error
    assert "rm" not in r.script


@pytest.mark.parametrize("latex,expected", CASES)
def test_roman_rule(latex, expected):
    r = convert(latex)
    assert r.ok, r.error
    assert _n(r.script) == _n(expected)
