"""표 칸 합치기(merges) 검사. 읽기·저장·내보내기가 같은 규칙을 쓴다.

merges = [[행, 열, 세로 칸 수, 가로 칸 수], ...] (0부터). rows는 늘 직사각형이고, 합친 묶음의 왼쪽 위 칸에만 글이 있고 나머지 칸은 비어 있다.
"""
def _blank(il) -> bool:
    if isinstance(il, str):
        return not il.strip()
    return isinstance(il, dict) and il.get("t") == "text" and not str(il.get("v") or "").strip()


def _empty(cell) -> bool:
    """칸에 보이는 글이 없는가. 공백뿐인 글 조각만 든 칸도 빈 칸이다(그 때문에 합치기를 버리지 않는다)."""
    if isinstance(cell, dict):
        cell = cell.get("inlines")
    return all(_blank(il) for il in cell or [])


def clean_shade(rows, shade):
    """음영 {"rows":[행 번호...], "cols":[열 번호...]}(0부터) 검사 → ({"rows","cols"} 또는 None, 버린 개수).
    범위 밖·정수가 아닌 값·중복은 버리고, 남은 것이 없으면 None이다. 합친 칸은 왼쪽 위 칸이 속한 줄·열을 따른다."""
    if shade is None:
        return None, 0
    if not isinstance(shade, dict):
        return None, 1
    nrows = len(rows)
    ncols = max((len(r) for r in rows), default=0)
    out, dropped = {}, 0
    for key, lim in (("rows", nrows), ("cols", ncols)):
        vals = shade.get(key) or []
        if not isinstance(vals, list):
            dropped += 1
            continue
        ok = [v for v in vals if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < lim]
        good = sorted(set(ok))
        dropped += len(vals) - len(ok)
        if good:
            out[key] = good
    return (out or None), dropped


def clean_merges(rows, merges):
    """(올바른 merges, 버린 개수). 모양이 틀렸거나 범위를 벗어났거나 다른 묶음과 겹치거나 덮인 칸에 글이 있는 묶음은 버린다(글을 숨기지 않는다)."""
    if not isinstance(merges, list):
        return [], 0 if merges is None else 1
    nrows = len(rows)
    ncols = max((len(r) for r in rows), default=0)
    taken, out, dropped = set(), [], 0
    for m in merges:
        ok = isinstance(m, (list, tuple)) and len(m) == 4 and all(isinstance(x, int) and not isinstance(x, bool) for x in m)
        if ok:
            r, c, rs, cs = m
            ok = r >= 0 and c >= 0 and rs >= 1 and cs >= 1 and rs * cs > 1 and r + rs <= nrows and c + cs <= ncols
        if ok:
            cells = [(i, j) for i in range(r, r + rs) for j in range(c, c + cs)]
            ok = not any(x in taken for x in cells) and all(
                _empty(rows[i][j]) for i, j in cells[1:] if j < len(rows[i]))
        if not ok:
            dropped += 1
            continue
        taken.update(cells)
        out.append([r, c, rs, cs])
    return out, dropped
