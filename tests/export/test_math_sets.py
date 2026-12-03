"""집합 기호: 부정(\not …)·진부분집합·차집합 변환."""
import pytest

from app.export.math.convert import convert


def _s(latex):
    r = convert(latex)
    assert r.ok, r.error
    return " ".join(r.script.split())


@pytest.mark.parametrize("latex,word", [
    (r"A \not\subset B", "NSUBSET"),
    (r"A \not{\subset} B", "NSUBSET"),
    (r"A \nsubset B", "NSUBSET"),
    ("A ⊄ B", "NSUBSET"),
    (r"A \not\supset B", "NSUPSET"),
    (r"A \nsupset B", "NSUPSET"),
    ("A ⊅ B", "NSUPSET"),
    (r"A \not\subseteq B", "NSUBSETEQ"),
    (r"A \nsubseteq B", "NSUBSETEQ"),
    ("A ⊈ B", "NSUBSETEQ"),
    (r"A \not\supseteq B", "NSUPSETEQ"),
    (r"A \nsupseteq B", "NSUPSETEQ"),
    ("A ⊉ B", "NSUPSETEQ"),
    (r"a \not\ni A", "NOTNI"),
    ("a ∌ A", "NOTNI"),
    (r"a \not\in A", "notin"),
    (r"A \subsetneq B", "⊊"),
    (r"A \supset B", "SUPSET"),
    (r"A \subseteq B", "SUBSETEQ"),
    (r"A \supseteq B", "SUPSETEQ"),
])
def test_set_symbols(latex, word):
    assert word in _s(latex)


@pytest.mark.parametrize("latex", [r"A \setminus B", r"A \smallsetminus B", "A ∖ B"])
def test_set_difference_is_minus(latex):
    assert "-" in _s(latex)


@pytest.mark.parametrize("latex", ["A ⊋ B", r"A \supsetneq B", r"A \not\foo B", r"A \not"])
def test_unverified_negations_stay_blocked(latex):
    assert not convert(latex).ok


def test_not_equal_via_not():
    assert "!=" in _s(r"a \not= b")


def test_cdots_is_verified_and_uppercase():
    s = _s(r"f(1)+f(2)+f(3)+\cdots+f(m)=k")
    assert "CDOTS" in s and "cdots" not in s
