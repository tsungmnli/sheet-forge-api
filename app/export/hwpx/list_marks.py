"""한글로 내보낼 때 목록 번호가 되는 문단을 찾는다(웹이 문단 옆에 보여 주는 용도). DB·저장 없음, 읽을 때마다 계산한다.

판정은 내보내기와 같은 함수(detect_list_item → resolve_lists, 상자는 _group_list_lines)를 쓴다.
그래서 웹에서 새로 쓴 `(i)` `(ii)`도 기존 문항과 같은 규칙으로 판정된다: 표식이 문단 맨 앞에 있고,
같은 종류가 1부터 차례로 2개 이상 바로 이어질 때만 목록이다(표·상자·소문항이 끼면 끊긴다).
내보내기처럼 조각을 만들지 않고 목록 판정에 필요한 모양(role·표식 종류·번호·첫 글자)만 맞춘 가벼운 문단으로 돌린다.
결과: [{"path": 첫 조각 경로, "kind": "list", "label": 표식 글자, "group": 같은 목록 번호(1부터)}]
"""
import re

from ...sub_questions import SUB_HEAD, split_sub_questions
from .builders import ParagraphSpec, _group_list_lines, _split_inline_lines
from .list_marker import detect_list_item, resolve_lists

_TOKEN = "\x00"                       # 상자 줄이 하나로 묶여도 어느 문단의 줄인지 알아보는 표시
_RESTART = re.compile(r"\.\d+@\d+$")   # 번호가 건너뛰어 다시 시작한 목록 이름 꼬리(같은 목록으로 본다)


def _head_text(inlines) -> str:
    first = inlines[0] if inlines else None
    return str(first.get("v") or "") if isinstance(first, dict) and first.get("t") == "text" else ""


def _box_entries(block: dict, bi: int) -> tuple[list, int]:
    """상자 한 개의 (확정된 목록 문단 항목들, 줄 수). 항목 = (정렬 키, 경로, 표식 글자, 목록 이름)."""
    lines, labels = [], {}
    for k, para in enumerate(block.get("paragraphs") or []):
        inl = para.get("inlines") if isinstance(para, dict) else para
        for chunk in _split_inline_lines(inl) or [inl]:   # 사진에서 줄이 바뀐 자리는 상자 안에서도 줄이 바뀐다
            pic = any(isinstance(il, dict) and il.get("t") == "image" for il in chunk or [])
            cand = None if pic else detect_list_item(chunk, box=True)   # 그림 줄의 ㄱ.은 번호가 아니라 글자로 나간다
            if cand:
                sp = ParagraphSpec([cand.prefix], role="body")
                sp.list_kind, sp.list_value, sp.list_parts = cand.kind, cand.value, [f"{_TOKEN}{k}"]
                labels.setdefault(k, cand.prefix.strip())
            else:
                sp = ParagraphSpec([_head_text(chunk)], role="body")
            lines.append(sp)
    out, seen, entries = _group_list_lines(lines, f"b{bi}"), set(), []
    for sp in out:
        if sp.list_group and sp.parts and isinstance(sp.parts[0], str) and sp.parts[0].startswith(_TOKEN):
            k = int(sp.parts[0][len(_TOKEN):])
            if k not in seen:
                seen.add(k)
                entries.append(((bi, k), f"stem/{bi}/paragraphs/{k}/inlines/0", labels.get(k, ""), sp.list_group))
    return entries, len(out)


def list_marks(content: dict) -> list[dict]:
    entries, specs, owner, labels = [], [], [], {}
    for bi, block in enumerate((content or {}).get("stem") or []):
        kind = block.get("type", "paragraph")
        if kind == "box":
            found, n = _box_entries(block, bi)
            entries.extend(found)
            if n:   # 상자는 본문 목록을 끊는다
                specs.append(ParagraphSpec([], role="box"))
                owner.append(None)
        elif kind == "table":
            specs.append(ParagraphSpec([], role="table"))
            owner.append(None)
        elif kind == "figure":   # 그림 자리표시: 내보내기에서 그림 문단이 되어 본문 목록을 끊는다
            specs.append(ParagraphSpec([], role="figure"))
            owner.append(None)
        elif kind in ("paragraph", "sub"):
            is_sub = kind == "sub"   # 소문항 블록은 목록 후보가 아니다(내보내기와 같다)
            for si, inl in enumerate(split_sub_questions(block.get("inlines"))):
                cand = None if is_sub else detect_list_item(inl)
                head = _head_text(cand.inlines if cand else inl)
                role = "body" if cand else "sub" if is_sub or SUB_HEAD.match(head) else "body"
                sp = ParagraphSpec([head], role=role)
                if cand:
                    sp.list_kind, sp.list_value, sp.list_parts = cand.kind, cand.value, [""]
                    labels[id(sp)] = cand.prefix.strip()
                specs.append(sp)
                owner.append((bi, f"stem/{bi}/inlines/0") if si == 0 else None)
    resolve_lists(specs, "s")
    for sp, own in zip(specs, owner):
        if sp.list_group and own:
            entries.append(((own[0], 0), own[1], labels.get(id(sp), ""), sp.list_group))
    entries.sort(key=lambda e: e[0])
    ids: dict = {}
    return [{"path": path, "kind": "list", "label": label, "group": ids.setdefault(_RESTART.sub("", name), len(ids) + 1)}
            for _, path, label, name in entries]
