"""B5-2b-2·B5-3a-2: LLM 구조 출력 스키마. 공급자 SDK와 무관한 JSON Schema 조각(어댑터가 responseSchema로 보낸다).
분할 좌표는 이미지 전체를 0~1000으로 정규화한 [ymin, xmin, ymax, xmax]."""
_BOX = {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4}
_BOX_OR_NULL = dict(_BOX, nullable=True)

SEGMENT_SCHEMA = {
    "type": "object",
    "properties": {"problems": {"type": "array", "items": {
        "type": "object",
        "properties": {"number": {"type": "string", "nullable": True},
                       "kind": {"type": "string", "enum": ["essay", "normal"], "nullable": True}, "box_2d": _BOX,
                       "choices_box_2d": _BOX_OR_NULL, "figure_box_2d": _BOX_OR_NULL},
        "required": ["number", "kind", "box_2d", "choices_box_2d", "figure_box_2d"]}}},
    "required": ["problems"],
}

# 읽기 출력(설계 6.3). 조각의 text는 v만, math는 latex만 채우고 나머지는 null.
_INLINE = {"type": "object",
           "properties": {"t": {"type": "string", "enum": ["text", "math", "blank"]},
                          "v": {"type": "string", "nullable": True},
                          "latex": {"type": "string", "nullable": True},
                          # 인쇄된 글 서식. 서식이 있는 글 조각에만 true로 쓴다(없으면 생략)
                          "bold": {"type": "boolean", "nullable": True},
                          "italic": {"type": "boolean", "nullable": True},
                          "underline": {"type": "boolean", "nullable": True},
                          "strike": {"type": "boolean", "nullable": True}},
           "required": ["t", "v", "latex"]}
_PARAGRAPHS = {"type": "array", "items": {"type": "object",
                                          "properties": {"inlines": {"type": "array", "items": _INLINE}},
                                          "required": ["inlines"]}}

# stem 블록: 종류(type)별로 필수 필드가 다르다. anyOf로 나눠서 "paragraphs 없는 box", "inlines 없는 paragraph" 같은 모양을
# 스키마 단계에서 막는다(프롬프트·파서로 뒤에서 고치지 않는다). 표는 행 -> 칸 -> 조각 목록.
_INLINES = {"type": "array", "items": _INLINE}
_BLOCK = {"anyOf": [
    {"type": "object",
     "properties": {"type": {"type": "string", "enum": ["paragraph"]}, "inlines": _INLINES,
                    "points": {"type": "number", "nullable": True}},   # 소문항 줄 끝 배점(그 소문항의 배점). 없으면 null
     "required": ["type", "inlines"]},
    {"type": "object",
     "properties": {"type": {"type": "string", "enum": ["box"]},
                    "title": {"type": "string", "nullable": True},
                    "paragraphs": _PARAGRAPHS,
                    "cols": {"type": "integer", "nullable": True}},   # 사진에서 항목이 두 열이면 2, 세 열이면 3
     "required": ["type", "title", "paragraphs"]},
    {"type": "object",
     "properties": {"type": {"type": "string", "enum": ["table"]},
                    "rows": {"type": "array", "items": {"type": "array", "items": _INLINES}},
                    "caption": _INLINES,
                    "shade": {"type": "object",
                              "properties": {"rows": {"type": "array", "items": {"type": "integer"}},
                                             "cols": {"type": "array", "items": {"type": "integer"}}}},
                    "diagonal": {"type": "boolean"},
                    "merges": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}}},
     "required": ["type", "rows"]},
]}

READ_SCHEMA = {
    "type": "object",
    "properties": {
        "stem": {"type": "array", "items": _BLOCK},
        "choices": dict(_PARAGRAPHS, nullable=True),
        "choices_header": dict(_INLINES, nullable=True),   # 표 모양 선택지의 열 머리글 한 줄. 없으면 null
        "figures": {"type": "array", "items": {
            "type": "object",
            "properties": {"box_2d": _BOX, "placement": {"type": "string", "enum": ["after_stem", "after_choices"]},
                           "after_blocks": {"type": "integer", "nullable": True},   # 그림 바로 위까지 stem에 적은 블록 수. 상자 안 그림이거나 모르면 null
                           "in_box_block": {"type": "integer", "nullable": True},   # 그림이 상자(type=box) 안에 있으면 그 상자의 stem 인덱스(0부터). 상자 밖이면 null
                           "after_box_paragraphs": {"type": "integer", "nullable": True}},   # 상자 안 그림일 때 그림 바로 위까지 상자 안에 적은 문단 수(0부터). 상자 밖이면 null
            "required": ["box_2d", "placement", "after_blocks", "in_box_block", "after_box_paragraphs"]}},
        "uncertain": {"type": "array", "items": {
            "type": "object",
            "properties": {"where": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["where", "reason"]}},
        "unsupported_block": {"type": "string", "nullable": True},
        "points": {"type": "number", "nullable": True},   # 인쇄된 배점 숫자("[4점]" -> 4). 없으면 null
    },
    "required": ["stem", "choices", "choices_header", "figures", "uncertain", "unsupported_block", "points"],
}
