"""토큰 사용량 합산. DB·웹 프레임워크에 기대지 않는 순수 함수라 따로 시험할 수 있다.

rows: (page_id, call, model, status)로 묶은 합계 dict. pages: (page_id, order, deleted) 목록(사진 순서대로).
항상 total == pages의 total 합 + unassigned.
price: row(model 포함) → 비용(USD) 또는 None(단가 모름). 넘기지 않으면 모든 호출을 단가 모름으로 센다.
"""

# image_output_tokens는 output_tokens의 일부라 total_tokens에 다시 더하지 않는다
_SUMS = ("calls", "input_tokens", "output_tokens", "thinking_tokens", "image_output_tokens", "latency_ms")
_TOKENS = ("input_tokens", "output_tokens", "thinking_tokens")
# 응답을 끝까지 받지 못해, 공급자 쪽에서 토큰을 썼는지 서버가 알 수 없는 결과
_UNKNOWN = ("timeout", "network", "bad_response", "error")


def _total(rows, price=None) -> dict:
    out = {k: sum(int(r[k] or 0) for r in rows) for k in _SUMS}
    # 공급자 응답에서 생각 토큰은 출력 토큰과 따로 오므로 셋을 더한다
    out["total_tokens"] = out["input_tokens"] + out["output_tokens"] + out["thinking_tokens"]
    # 아래 셋은 위 합계의 일부를 따로 센 값이다(더하지 않는다)
    failed = [r for r in rows if r["status"] != "ok"]
    out["failed_calls"] = sum(int(r["calls"]) for r in failed)
    out["failed_tokens"] = sum(int(r[k] or 0) for r in failed for k in _TOKENS)
    out["unknown_calls"] = sum(int(r["calls"]) for r in failed
                               if r["status"] in _UNKNOWN and not any(int(r[k] or 0) for k in _TOKENS))
    # 비용: 단가를 아는 호출만 더하고, 모르는 호출 수는 따로 알린다(0원으로 속이지 않는다)
    cost, unpriced = 0.0, 0
    for r in rows:
        c = price(r) if price is not None else None
        if c is None:
            unpriced += int(r["calls"] or 0)
        else:
            cost += c
    out["cost_usd"] = round(cost, 6)
    out["unpriced_calls"] = unpriced
    return out


def sum_rows(rows, price=None) -> dict:
    """행(calls·토큰·status 등을 가진 dict) 목록의 합계. 시험지 합계와 같은 계산이다."""
    return _total(list(rows), price)


def _grouped(rows, keys, price=None) -> list:
    groups = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in keys), []).append(r)
    return [{**dict(zip(keys, key)), **_total(groups[key], price)} for key in sorted(groups)]


def build_exam_usage(exam_id: str, pages, rows, price=None) -> dict:
    rows = list(rows)
    by_page = {}
    for r in rows:
        by_page.setdefault(r["page_id"], []).append(r)

    def item(page_id, order, deleted):
        mine = by_page.get(page_id, [])
        return {"page_id": page_id, "order": order, "deleted": deleted,
                "total": _total(mine, price), "by_call": _grouped(mine, ("call",), price)}

    known = {page_id for page_id, _, _ in pages}
    # 지운 사진은 쓴 토큰이 있을 때만 보여 준다(합계가 맞아야 한다)
    items = [item(page_id, order, deleted) for page_id, order, deleted in pages
             if not deleted or page_id in by_page]
    # 영구 삭제돼 사진 행이 없는 기록
    items += [item(page_id, None, True) for page_id in sorted(k for k in by_page if k is not None and k not in known)]
    return {"exam_id": exam_id, "total": _total(rows, price), "pages": items,
            "unassigned": _total(by_page.get(None, []), price),
            "by_model": _grouped(rows, ("call", "model"), price),
            "by_status": _grouped(rows, ("status",), price),
            # 예전 기록에는 실패 호출이 빠져 있고, 응답을 못 받은 호출의 토큰과 저장 실패분은 알 수 없다
            "coverage": "partial"}


_SORTS = {
    "cost": lambda e: (-e["total"]["cost_usd"], -e["total"]["total_tokens"], e["exam_id"]),
    "tokens": lambda e: (-e["total"]["total_tokens"], -e["total"]["cost_usd"], e["exam_id"]),
    "recent": lambda e: ("" if e["last_used_at"] is None else e["last_used_at"], e["exam_id"]),
}


def build_exam_comparison(rows, meta: dict, price=None, sort: str = "cost", limit: int = 50) -> dict:
    """시험지끼리 사용량 비교(목록). rows: (exam_id, call, model, status)로 묶은 합계 + last_at(ISO 문자열).
    meta: {exam_id: {title, student, state, page_count}}. 정렬한 앞쪽 limit개만 exams에 두고 나머지는 others로 합친다.
    항상 total == exams의 total 합 + others + unassigned."""
    rows = list(rows)
    by_exam = {}
    for r in rows:
        by_exam.setdefault(r["exam_id"], []).append(r)
    items = []
    for exam_id, mine in by_exam.items():
        if exam_id is None:
            continue
        m = meta.get(exam_id) or {}
        total = _total(mine, price)
        pages = int(m.get("page_count") or 0)
        lasts = [r["last_at"] for r in mine if r.get("last_at")]
        items.append({"exam_id": exam_id, "title": m.get("title"), "student": m.get("student"),
                      "state": m.get("state") or "purged", "page_count": pages, "total": total,
                      "by_call": _grouped(mine, ("call",), price),
                      # 사진 한 장당 비용: 사진 수가 다른 시험지끼리 견주기 위한 값(지운 사진은 세지 않는다)
                      "cost_per_page_usd": round(total["cost_usd"] / pages, 6) if pages else None,
                      "last_used_at": max(lasts) if lasts else None})
    items.sort(key=_SORTS[sort])
    if sort == "recent":
        items.reverse()
    shown, rest = items[:limit], items[limit:]
    rest_rows = [r for e in rest for r in by_exam[e["exam_id"]]]
    return {"sort": sort, "total": _total(rows, price), "exams": shown,
            "others": {"exam_count": len(rest), "total": _total(rest_rows, price)},
            "unassigned": _total(by_exam.get(None, []), price)}
