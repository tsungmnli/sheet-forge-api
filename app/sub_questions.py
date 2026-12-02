"""소문항 분리 (DB 없음). 내보내기(builders)와 읽기 결과 저장(recognition/llm/content)이 같이 쓴다.

소문항은 stem 안의 {"type":"sub","inlines":[...]} 블록이다. 문단과 모양이 같고, 한글로 내보낼 때 위에 간격이 붙는다.
배점 표지(【2점】 [2점] (2점)) 바로 뒤에 소문항 번호(1-2. (2))가 붙어 있으면 그 자리에서 문단을 나눈다.
사진에서 줄바꿈 없이 이어 인쇄된 소문항을 AI가 한 문단으로 읽었을 때를 위한 안전망이다.
"""
import re

SUB_SPLIT = re.compile(r"(?:(?<=점】)|(?<=점\])|(?<=점\)))\s*(?=\d{1,2}-\d{1,2}[.)]|\(\d{1,2}\))")
SUB_HEAD = re.compile(r"\s*(?:\d{1,2}-\d{1,2}[.)]|\(\d{1,2}\))")


def split_sub_questions(inlines) -> list:
    """한 문단의 inlines를 소문항 앞에서 나눈 inlines 목록. 나눌 곳이 없으면 [inlines] 그대로."""
    out: list = [[]]
    for il in inlines or []:
        v = il.get("v") if il.get("t") == "text" else None
        if not isinstance(v, str):
            out[-1].append(il)
            continue
        pos = 0
        for m in SUB_SPLIT.finditer(v):
            out[-1].append({**il, "v": v[pos:m.start()]})
            out.append([])
            pos = m.end()
        out[-1].append({**il, "v": v[pos:]})
    res = [[x for x in p if not (x.get("t") == "text" and x.get("v") == "")] for p in out]
    res = [p for p in res if p]
    return res or [list(inlines or [])]


def starts_with_sub_head(inlines) -> bool:
    """첫 조각이 글이고 소문항 번호(1-1. (2))로 시작하는가."""
    first = (inlines or [None])[0]
    v = first.get("v") if isinstance(first, dict) and first.get("t") == "text" else None
    return isinstance(v, str) and SUB_HEAD.match(v) is not None


def paragraph_to_blocks(inlines) -> list[dict]:
    """읽기 결과 문단 하나 → stem 블록 목록. 소문항 번호로 시작하는 조각은 type "sub", 나머지는 "paragraph"."""
    return [{"type": "sub" if starts_with_sub_head(p) else "paragraph", "inlines": p} for p in split_sub_questions(inlines)]
