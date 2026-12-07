"""선택지가 표 모양으로 읽힌 문제의 안내(hints)."""
from app.api.problems.problem_logic import analyze

META = {"unsupported_block": "choices_table"}


def _content(items):
    return {"stem": [{"type": "paragraph", "inlines": [{"t": "text", "v": "알맞은 것은?"}]}],
            "choices": {"items": items} if items else None, "figures": []}


def _kinds(content, meta):
    return [h["kind"] for h in analyze(content, meta)[0]]


def test_hint_when_choices_are_a_table():
    hints = analyze(_content([[{"t": "text", "v": "가    나"}]]), META)[0]
    assert [h["kind"] for h in hints] == ["choices_table"]
    assert hints[0]["path"] == "" and hints[0]["message"]


def test_no_hint_without_meta_or_choices():
    items = [[{"t": "text", "v": "가"}]]
    assert "choices_table" not in _kinds(_content(items), None)
    assert "choices_table" not in _kinds(_content(items), {"unsupported_block": "other"})
    assert "choices_table" not in _kinds(_content(None), META)
