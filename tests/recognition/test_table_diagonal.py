"""읽기 파싱이 표의 대각선 머리글 표시(diagonal)를 버리지 않는다."""
from app.recognition.llm.read import _block


def _table(**extra):
    cell = [{"t": "text", "v": "콩 번호\n형질", "latex": None}]
    return {"type": "table", "rows": [[cell, []], [[], []]], **extra}


def test_diagonal_is_kept():
    assert _block(_table(diagonal=True))["diagonal"] is True


def test_diagonal_absent_or_false_adds_no_key():
    assert "diagonal" not in _block(_table())
    assert "diagonal" not in _block(_table(diagonal=False))
