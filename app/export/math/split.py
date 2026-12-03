"""수식 LaTeX 안의 한글을 글자 조각으로 떼어 낸다(내보내기 전용).

한글 수식 편집기는 수식 안의 한글을 작게 그린다. 그래서 최상위에 있는 한글 낱말은 수식에서 빼
본문 글자로 내보낸다: `\\{x \\mid x는 짝수\\}` → 수식 `\\{x \\mid x` + 글자 `는 짝수` + 수식 `\\}`.
저장값(LaTeX)은 바꾸지 않는다. `\\{ \\}`는 묶음이 아니라 글자 괄호라서 깊이를 세지 않는다.
분수·근호·`{…}`·`\\text{}`·`\\left…\\right`·환경 안의 한글은 구조가 깨지므로 그대로 둔다.
"""
import re

from . import vocab

_CMD = re.compile(r"[A-Za-z]+")


def _is_hangul(c: str) -> bool:
    return ord(c) > 127 and c not in vocab.UNICODE_CMD and c != "°"


def _hangul_ahead(s: str, j: int) -> bool:
    while j < len(s) and s[j] == " ":
        j += 1
    return j < len(s) and _is_hangul(s[j])


def split_hangul(latex: str) -> list:
    """[("math", LaTeX) | ("text", 글자), ...]. 최상위 한글이 없으면 [("math", latex)] 그대로."""
    s, n, i = latex, len(latex), 0
    depth = left = env = 0
    pieces: list = []
    buf: list = []

    def flush():
        m = "".join(buf).strip()
        buf.clear()
        if m:
            pieces.append(("math", m))

    while i < n:
        c = s[i]
        if c == "\\":
            m = _CMD.match(s, i + 1)
            if m:
                name = m.group(0)
                left += (name == "left") - (name == "right")
                env += (name == "begin") - (name == "end")
                buf.append(s[i:m.end()])
                i = m.end()
            else:
                buf.append(s[i:i + 2])   # \{ \} \, \\ 등
                i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        if _is_hangul(c) and depth == 0 and left == 0 and env == 0:
            j = i
            while j < n and (_is_hangul(s[j]) or (s[j] == " " and _hangul_ahead(s, j))):
                j += 1
            flush()
            pieces.append(("text", s[i:j]))
            i = j
            continue
        buf.append(c)
        i += 1
    flush()
    if not any(k == "text" for k, _ in pieces):
        return [("math", latex)]
    return pieces
