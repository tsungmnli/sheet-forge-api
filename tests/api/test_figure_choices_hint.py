"""선택지가 그림으로 읽힌 문제의 안내(hints)."""
from app.api.problems.problem_logic import analyze

FIG = {"id": "f1", "kind": "crop", "raw_ref": "r", "clean_ref": None, "use": "clean", "placement": "after_stem"}
META = {"unsupported_block": "figure_choices"}


def _content(choices=None, figures=(FIG,)):
    return {"stem": [{"type": "paragraph", "inlines": [{"t": "text", "v": "알맞은 것은?"}]}],
            "choices": choices, "figures": list(figures)}


def _kinds(content, meta):
    return [h["kind"] for h in analyze(content, meta)[0]]


def test_hint_when_choices_are_a_figure():
    hints = analyze(_content(), META)[0]
    assert [h["kind"] for h in hints] == ["figure_choices"]
    assert hints[0]["path"] == "" and hints[0]["message"]


def test_no_hint_without_meta_or_other_block():
    assert "figure_choices" not in _kinds(_content(), None)
    assert "figure_choices" not in _kinds(_content(), {})
    assert "figure_choices" not in _kinds(_content(), {"unsupported_block": "other"})


def test_hint_goes_away_after_user_fixes_it():
    filled = {"items": [[{"t": "text", "v": "가"}]]}
    assert "figure_choices" not in _kinds(_content(choices=filled), META)
    assert "figure_choices" not in _kinds(_content(figures=()), META)
