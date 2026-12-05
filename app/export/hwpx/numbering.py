"""목록 번호(문단 번호) 정의 만들기 [anticipate.hwpx · sample.hwpx 기준].

한글의 문단 번호는 header.xml의 hh:numbering(번호 모양)과 문단 모양(paraPr)의 `hh:heading type="NUMBER" idRef=…`로
이어진다. 번호 글자는 한글이 붙이므로 본문에는 번호를 넣지 않고(수식도 아님), 내어쓰기도 한글이 자동으로 한다
(문단 모양의 들여쓰기·왼쪽 여백은 0, 번호 모양의 autoIndent=1).
같은 번호 정의를 다시 쓰면 번호가 이어지므로, 목록마다 새 정의(start=1)를 만들어 처음부터 다시 센다
(샘플에서 '새 번호로 시작'한 정의가 start=1인 사본인 것을 따른다).
"""

# 종류 → (번호 형식 numFormat, 번호 글자 모양(^1이 번호 자리), 정렬, checkable). 값은 샘플의 같은 모양 번호 정의를 따른다.
LIST_KINDS = {
    "roman_paren":  ("ROMAN_SMALL", "(^1)", "RIGHT", 1),    # (i) (ii) — anticipate.hwpx
    "hangul_paren": ("HANGUL_SYLLABLE", "(^1)", "LEFT", 0),  # (가) (나)
    "latin_paren":  ("LATIN_SMALL", "(^1)", "LEFT", 1),      # (a) (b)
    "digit_dot":    ("DIGIT", "^1.", "LEFT", 0),             # 1. 2.
    "digit_close":  ("DIGIT", "^1)", "LEFT", 0),             # 1) 2)
    "hangul_dot":   ("HANGUL_SYLLABLE", "^1.", "LEFT", 0),   # 가. 나.
    "hangul_close": ("HANGUL_SYLLABLE", "^1)", "LEFT", 0),   # 가) 나)
    "jamo_dot":     ("HANGUL_JAMO", "^1.", "LEFT", 0),       # ㄱ. ㄴ.
    "jamo_close":   ("HANGUL_JAMO", "^1)", "LEFT", 0),       # ㄱ) ㄴ)
    "jamo_paren":   ("HANGUL_JAMO", "(^1)", "LEFT", 0),      # (ㄱ) (ㄴ) — sample.hwpx 번호 7
    "circled":      ("CIRCLED_DIGIT", "^1", "LEFT", 1),      # ① ②
}

# 2~10수준: anticipate.hwpx의 (i) 번호 정의 그대로(목록은 1수준만 쓴다)
_LEVELS_2_10 = (
    '<hh:paraHead start="1" level="2" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="HANGUL_SYLLABLE" charPrIDRef="4294967295" checkable="0">^2.</hh:paraHead>'
    '<hh:paraHead start="1" level="3" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="DIGIT" charPrIDRef="4294967295" checkable="0">^3)</hh:paraHead>'
    '<hh:paraHead start="1" level="4" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="HANGUL_SYLLABLE" charPrIDRef="4294967295" checkable="0">^4)</hh:paraHead>'
    '<hh:paraHead start="1" level="5" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="DIGIT" charPrIDRef="4294967295" checkable="0">(^5)</hh:paraHead>'
    '<hh:paraHead start="1" level="6" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="HANGUL_SYLLABLE" charPrIDRef="4294967295" checkable="0">(^6)</hh:paraHead>'
    '<hh:paraHead start="1" level="7" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="CIRCLED_DIGIT" charPrIDRef="4294967295" checkable="1">^7</hh:paraHead>'
    '<hh:paraHead start="1" level="8" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="CIRCLED_HANGUL_SYLLABLE" charPrIDRef="4294967295" checkable="1">^8</hh:paraHead>'
    '<hh:paraHead start="1" level="9" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="DIGIT" charPrIDRef="4294967295" checkable="0"/>'
    '<hh:paraHead start="1" level="10" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="DIGIT" charPrIDRef="4294967295" checkable="0"/>'
)


def numbering_xml(num_id: int, kind: str, start: int = 1) -> str:
    fmt, text, align, checkable = LIST_KINDS[kind]
    head = (f'<hh:paraHead start="{start}" level="1" align="{align}" useInstWidth="1" autoIndent="1" widthAdjust="0" '
            f'textOffsetType="PERCENT" textOffset="50" numFormat="{fmt}" charPrIDRef="4294967295" '
            f'checkable="{checkable}">{text}</hh:paraHead>')
    return f'<hh:numbering id="{num_id}" start="{start}">{head}{_LEVELS_2_10}</hh:numbering>'


BULLET_PREFIX = "bullet:"   # 목록 종류가 "bullet:●"처럼 이 접두어로 시작하면 글머리표(번호 정의가 아니라 글머리표 정의를 쓴다)


def is_bullet(kind: str) -> bool:
    return kind.startswith(BULLET_PREFIX)


def bullet_xml(bullet_id: int, char: str) -> str:
    """글머리표 정의 [sample.hwpx hh:bullet과 같은 모양: 문자 글머리표, 수준 0, 내어쓰기 자동]."""
    return (f'<hh:bullet id="{bullet_id}" char="{char}" useImage="0"><hh:paraHead level="0" align="LEFT" useInstWidth="0" '
            'autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50" numFormat="DIGIT" '
            'charPrIDRef="4294967295" checkable="0"/></hh:bullet>')
