"""LaTeX 토큰화 + 파서(AST). 정규식 치환이 아니라 파서로 만든다(README 4.3 — 중첩 분수·루트 안전성)."""
import re
import contextvars
from dataclasses import dataclass, field
from typing import NamedTuple

from . import vocab


class MathError(Exception):
    def __init__(self, message, pos=None):
        super().__init__(message)
        self.message, self.pos = message, pos


# ---------------------------------------------------------------- 토큰
class Tok(NamedTuple):
    kind: str   # cmd | var | num | sym | lbrace | rbrace | caret | under | amp | dbs | kor | end
    val: str
    pos: int


_NUM = re.compile(r"\d+(?:\.\d+)?")
_KOR = re.compile(r"[^\x00-\x7f]+")
_ASCII_SYMS = set("+-=<>()[]|,.!%:;/'*")


def lex(s: str, base: int = 0) -> list:
    toks, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c == "\\":
            m = re.compile(r"[A-Za-z]+").match(s, i + 1)
            if m:
                toks.append(Tok("cmd", m.group(0), base + i))
                i = m.end()
            elif i + 1 < n and s[i + 1] == "\\":
                toks.append(Tok("dbs", "\\\\", base + i))
                i += 2
            elif i + 1 < n:
                toks.append(Tok("cmd", s[i + 1], base + i))
                i += 2
            else:
                raise MathError("수식이 역슬래시로 끝남", base + i)
        elif c == "{":
            toks.append(Tok("lbrace", c, base + i)); i += 1
        elif c == "}":
            toks.append(Tok("rbrace", c, base + i)); i += 1
        elif c == "^":
            toks.append(Tok("caret", c, base + i)); i += 1
        elif c == "_":
            toks.append(Tok("under", c, base + i)); i += 1
        elif c == "&":
            toks.append(Tok("amp", c, base + i)); i += 1
        elif c.isdigit() and c.isascii():
            m = _NUM.match(s, i)
            toks.append(Tok("num", m.group(0), base + i)); i = m.end()
        elif c.isascii() and c.isalpha():
            toks.append(Tok("var", c, base + i)); i += 1
        elif c in vocab.UNICODE_CMD:
            toks.append(Tok("cmd", vocab.UNICODE_CMD[c], base + i)); i += 1
        elif c == "°":
            toks.append(Tok("sym", "°", base + i)); i += 1
        elif c.isascii() and c in _ASCII_SYMS:
            toks.append(Tok("sym", c, base + i)); i += 1
        elif not c.isascii():
            m = _KOR.match(s, i)
            run = m.group(0)
            j = 0
            while j < len(run) and run[j] not in vocab.UNICODE_CMD and run[j] != "°":
                j += 1
            if j == 0:  # 첫 글자가 기호(위에서 처리됨)일 수 없지만 방어
                raise MathError(f"지원하지 않는 문자: {c}", base + i)
            toks.append(Tok("kor", run[:j], base + i)); i += j
        else:
            raise MathError(f"지원하지 않는 문자: {c!r}", base + i)
    return toks


# ---------------------------------------------------------------- 노드
@dataclass
class Num:
    s: str


@dataclass
class Var:
    c: str


@dataclass
class Sym:
    script: str
    name: str = ""          # LaTeX 명령 이름(어휘표 키) 또는 리터럴 문자
    role: str = ""          # open | close | bar | comma | ""
    pos: int = 0


@dataclass
class Func:
    name: str


@dataclass
class Frac:
    num: list
    den: list


@dataclass
class Sqrt:
    body: list
    index: list | None = None


@dataclass
class Script:
    base: object            # 노드 또는 None(앞 요소 없음)
    sub: list | None = None
    sup: list | None = None


@dataclass
class Group:
    body: list


@dataclass
class ItGroup(Group):
    """\\mathit{…}: 이탤릭(변수)으로 고정한다. 단위·대문자 rm 규칙이 안을 건드리지 않는다."""


@dataclass
class Delim:
    open: str               # 스크립트 표기: ( [ lbrace |
    close: str
    body: list
    explicit: bool = False  # \left … \right


@dataclass
class TextN:
    s: str
    roman: bool = False


@dataclass
class Rm:
    body: list


@dataclass
class Cases:
    rows: list              # rows → cells → nodes


@dataclass
class Matrix:
    kind: str               # matrix | pmatrix | bmatrix | dmatrix
    rows: list              # rows → cells → nodes


@dataclass
class Binom:
    top: list
    bottom: list


@dataclass
class Deco:
    kind: str               # bar | arch | vec | dyad | dot | under | hat | bold
    body: list


@dataclass
class Space:
    script: str


@dataclass
class Ctx:
    documented: list = field(default_factory=list)   # (이름, 위치)
    warnings: list = field(default_factory=list)


# 여는 기호 이름 → 닫는 기호 이름(Sym.name 기준. `\{`·`\}`의 name은 "{"·"}")
_OPEN = {"(": ")", "[": "]", "{": "}", **vocab.FLOOR_CEIL}


class Parser:
    def __init__(self, toks, ctx: Ctx):
        self.t, self.i, self.ctx = list(toks), 0, ctx

    # -- 기본 도우미
    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else Tok("end", "", -1)

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def pos_end(self):
        return self.t[-1].pos + 1 if self.t else 0

    # -- 시퀀스
    def parse_seq(self, stop=("end",), in_set=False):
        nodes = []
        while True:
            tok = self.peek()
            if tok.kind in stop:
                break
            if tok.kind == "rbrace":
                raise MathError("짝이 없는 }", tok.pos)
            if tok.kind in ("caret", "under"):
                nodes.append(self.parse_scripts(None))
                continue
            if tok.kind == "amp" or tok.kind == "dbs":
                raise MathError("& 또는 \\\\는 cases·행렬 안에서만 쓸 수 있음", tok.pos)
            atom = self.parse_atom()
            if atom is None:
                continue
            if self.peek().kind in ("caret", "under"):
                atom = self.parse_scripts(atom)
            nodes.append(atom)
        return pair_delims(nodes, in_set)

    def parse_scripts(self, base):
        sub = sup = None
        while self.peek().kind in ("caret", "under"):
            k = self.next()
            arg = self.parse_arg()
            if k.kind == "caret":
                if sup is not None:
                    raise MathError("위 첨자가 두 번 붙음", k.pos)
                sup = arg
            else:
                if sub is not None:
                    raise MathError("아래 첨자가 두 번 붙음", k.pos)
                sub = arg
        return Script(base, sub, sup)

    def parse_arg(self):
        tok = self.peek()
        if tok.kind == "lbrace":
            self.next()
            body = self.parse_seq(stop=("rbrace",))
            if self.peek().kind != "rbrace":
                raise MathError("{ 가 닫히지 않음", tok.pos)
            self.next()
            return body
        if tok.kind == "end":
            raise MathError("인수가 없음", tok.pos)
        if tok.kind == "num" and len(tok.val) > 1:  # \frac12 처럼 숫자 한 글자만 인수
            self.t[self.i] = Tok("num", tok.val[1:], tok.pos + 1)
            return [Num(tok.val[0])]
        atom = self.parse_atom()
        return [atom] if atom is not None else []

    # -- 원자
    def parse_atom(self):
        tok = self.next()
        k, v = tok.kind, tok.val
        if k == "num":
            return Num(v)
        if k == "var":
            return Var(v)
        if k == "kor":
            self.ctx.warnings.append("TEXT_IN_MATH: 수식 안의 한글은 작게 표시됨")
            return TextN(v)
        if k == "lbrace":
            body = self.parse_seq(stop=("rbrace",))
            if self.peek().kind != "rbrace":
                raise MathError("{ 가 닫히지 않음", tok.pos)
            self.next()
            return Group(body)
        if k == "sym":
            return self.sym(v, tok.pos)
        if k == "cmd":
            return self.command(v, tok)
        raise MathError(f"예상하지 못한 토큰 {v!r}", tok.pos)

    def sym(self, c, pos):
        if c == "°":
            return Sym("°", "°", pos=pos)
        if c in "+-=<>.!%":
            return Sym(c, c, pos=pos)
        if c == ":":   # 비율·대응: 한글 수식에서도 그냥 ':' (sample_eq.hwpx의 `t:(1-t)`, `f:X` 로 확인)
            return Sym(":", ":", pos=pos)
        if c == ",":
            return Sym(",", ",", "comma", pos)
        if c in "([":
            return Sym(c, c, "open", pos)
        if c in ")]":
            return Sym(c, c, "close", pos)
        if c == "|":
            return Sym("|", "|", "bar", pos)
        if c == "'":
            return Sym("prime", "prime", pos=pos)           # 프라임: rm B prime 으로 확인
        self.ctx.documented.append((c, pos))  # ; / * — 렌더링 미확인
        return Sym(c, c, pos=pos)

    def documented(self, script, pos, name):
        self.ctx.documented.append((name, pos))
        return Sym(script, name, pos=pos)

    def command(self, name, tok):
        pos = tok.pos
        name = vocab.ALIASES.get(name, name)
        if name in vocab.SPACE_CMDS:
            s = vocab.SPACE_CMDS[name]
            return Space(s) if s else None
        if name == "displaystyle":
            return None
        if name == "frac":
            return Frac(self.parse_arg(), self.parse_arg())
        if name == "binom":
            return Binom(self.parse_arg(), self.parse_arg())
        if name == "sqrt":
            index = None
            if self.peek().kind == "sym" and self.peek().val == "[":
                self.next()
                idx_toks = []
                while self.peek().kind not in ("end",) and not (self.peek().kind == "sym" and self.peek().val == "]"):
                    idx_toks.append(self.next())
                if self.peek().kind == "end":
                    raise MathError("[ 가 닫히지 않음", pos)
                self.next()
                index = Parser(idx_toks, self.ctx).parse_seq()
            return Sqrt(self.parse_arg(), index)
        if name in ("mathrm", "mathit", "mathbb", "text"):
            return self.text_like(name, tok)
        if name == "textcircled":
            return self.circled(tok)
        if name in ("stackrel", "overset") and self.peek().kind == "lbrace":
            # 호: 수식 편집기(MathLive)의 호 버튼은 \\stackrel{\\frown}{AB}를 낸다 → 한글 arch{rm AB}
            t, i = self.t, self.i
            if i + 2 < len(t) and t[i + 1].kind == "cmd" and t[i + 1].val == "frown" and t[i + 2].kind == "rbrace":
                self.i += 3
                return Deco("arch", self.parse_arg())
        if name in vocab.DECO_CMDS:
            return Deco(vocab.DECO_CMDS[name], self.parse_arg())   # bar·arch·vec·dyad·dot(순환소수)
        if name == "left":
            return self.left_right(pos)
        if name == "right":
            raise MathError("\\left 없는 \\right", pos)
        if name == "begin":
            return self.environment(pos)
        if name == "end":
            raise MathError("\\begin 없는 \\end", pos)
        if name == "mid":      # 집합 조건 구분선 {x | …}: 한글 vert (절댓값 |x|과 다르다)
            return Sym("vert", "mid", pos=pos)
        if name == "middle":   # \left\{ x \middle| … \right\}
            nxt = self.next()
            v = vocab.ALIASES.get(nxt.val, nxt.val) if nxt.kind == "cmd" else nxt.val
            if (nxt.kind == "sym" and v == "|") or (nxt.kind == "cmd" and v in ("|", "mid")):
                return Sym("vert", "mid", pos=pos)
            raise MathError("지원하지 않는 \\middle 구분자", pos)
        if name == "not":
            return self.negation(tok)
        if name in vocab.NEG_DIRECT:
            script, nm = vocab.NEG[vocab.NEG_DIRECT[name]]
            return Sym(script, nm, pos=pos)
        if name in vocab.FUNCS:
            if vocab.FUNCS[name] == vocab.DOCUMENTED:
                self.ctx.documented.append((name, pos))
            return Func(name)
        if name in vocab.SYMBOLS:
            script, status = vocab.SYMBOLS[name]
            if status == vocab.DOCUMENTED:
                self.ctx.documented.append((name, pos))
            role = ("open" if name == "{" or name in vocab.FLOOR_CEIL
                    else "close" if name == "}" or name in vocab.FLOOR_CEIL.values() else "")
            return Sym(script, name, role, pos)
        if name in ("%",):
            return Sym("%", "%", pos=pos)
        if name == "|":
            return Sym("|", "|", "bar", pos)
        raise MathError(f"지원하지 않는 명령 \\{name}", pos)

    # -- \not\subset · \not{\subset} · \not=
    def negation(self, tok):
        t, i = self.t, self.i
        grp = i + 2 < len(t) and t[i].kind == "lbrace" and t[i + 1].kind == "cmd" and t[i + 2].kind == "rbrace"
        nxt = t[i + 1] if grp else (t[i] if i < len(t) else None)
        if nxt is None:
            raise MathError("\\not 뒤에 기호가 없음", tok.pos)
        if not grp and nxt.kind == "sym" and nxt.val == "=":
            self.i += 1
            return Sym("!=", "ne", pos=tok.pos)
        hit = vocab.NEG.get(vocab.ALIASES.get(nxt.val, nxt.val)) if nxt.kind == "cmd" else None
        if hit is None:
            raise MathError(f"지원하지 않는 부정 기호 \\not{nxt.val}", tok.pos)
        self.i += 3 if grp else 1
        return Sym(hit[0], hit[1], pos=tok.pos)

    # -- \text · \mathrm · \mathbb
    def text_like(self, name, tok):
        arg_tok = self.peek()
        if arg_tok.kind != "lbrace":
            raise MathError(f"\\{name}에는 {{…}}가 필요함", tok.pos)
        self.next()
        parts = []
        depth = 1
        while True:
            t = self.next()
            if t.kind == "end":
                raise MathError("{ 가 닫히지 않음", arg_tok.pos)
            if t.kind == "lbrace":
                depth += 1
            elif t.kind == "rbrace":
                depth -= 1
                if depth == 0:
                    break
            parts.append(t)
        sub = Parser(parts, self.ctx).parse_seq() if name != "text" else None
        if name == "text":
            text = _tokens_text(parts)
            if text.isascii() and text.replace(" ", "").isalpha():
                return Rm([Var(ch) for ch in text.replace(" ", "")])
            self.ctx.warnings.append("TEXT_IN_MATH: 수식 안의 글자는 따옴표 문자열로 방출")
            return TextN(text)
        if name == "mathit":
            return ItGroup(sub)
        if name == "mathrm" and isinstance(sub, list) and len(sub) == 1 and isinstance(sub[0], Rm):
            return sub[0]   # \operatorname{\mathrm{cm}}처럼 겹친 것은 한 번만
        return Rm(sub)

    # -- \textcircled
    def circled(self, tok):
        parts = []
        if self.peek().kind == "lbrace":
            self.next()
            while self.peek().kind not in ("rbrace", "end"):
                parts.append(self.next())
            if self.next().kind != "rbrace":
                raise MathError("{ 가 닫히지 않음", tok.pos)
        char = _CIRCLED.get(_tokens_text(parts))
        if char is None:
            raise MathError("\\textcircled는 숫자(1~20)·ㄱ~ㅎ·가~하·영문자 하나만 지원함", tok.pos)
        return Sym(char, "textcircled", pos=tok.pos)

    # -- \left … \right
    def left_right(self, pos):
        o = self.next()
        open_s = _delim_script(o, pos, "open")
        body_toks, depth = [], 1
        while True:
            t = self.next()
            if t.kind == "end":
                raise MathError("\\left에 맞는 \\right가 없음", pos)
            if t.kind == "cmd" and t.val == "left":
                depth += 1
            if t.kind == "cmd" and t.val == "right":
                depth -= 1
                if depth == 0:
                    break
            body_toks.append(t)
        c = self.next()
        close_s = _delim_script(c, pos, "close")
        body = Parser(body_toks, self.ctx).parse_seq(in_set=open_s == "lbrace")
        if open_s is None or close_s is None:   # \\left. \\right. : 안 보이는 쪽은 떼고 보이는 쪽만 일반 괄호로 쓴다
            for s_, role in ((open_s, "open"), (close_s, "close")):
                if s_ is not None and s_ not in ("(", "[", ")", "]", "|"):
                    raise MathError("지원하지 않는 \\left/\\right 구분자: 안 보이는 구분자(.)와 짝지은 %s" % s_, pos)
            self.ctx.warnings.append("PAREN_UNPAIRED: 안 보이는 \\left./\\right.는 크기 맞춤 없는 일반 괄호로 바꿈")
            nodes = list(body)
            if open_s is not None:
                nodes.insert(0, Sym(open_s, open_s, "bar" if open_s == "|" else "open", pos))
            if close_s is not None:
                nodes.append(Sym(close_s, close_s, "bar" if close_s == "|" else "close", pos))
            return Group(nodes)
        return Delim(open_s, close_s, body, explicit=True)

    # -- \begin{cases|matrix…} … \end{…}
    def environment(self, pos):
        if not (self.peek().kind == "lbrace"):
            raise MathError("\\begin 뒤에 환경 이름이 없음", pos)
        self.next()
        name = ""
        while self.peek().kind == "var":
            name += self.next().val
        if self.next().kind != "rbrace":
            raise MathError("환경 이름이 잘못됨", pos)
        if name != "cases" and name not in vocab.MATRIX_ENVS:
            raise MathError(f"지원하지 않는 환경 {name}", pos)
        body, depth = [], 1
        while True:
            t = self.next()
            if t.kind == "end":
                raise MathError(f"\\end{{{name}}}가 없음", pos)
            if t.kind == "cmd" and t.val == "begin":
                depth += 1
            if t.kind == "cmd" and t.val == "end":
                depth -= 1
                if depth == 0:
                    break
            body.append(t)
        while self.peek().kind in ("lbrace", "var", "rbrace") and self.peek().kind != "end":
            tk = self.next()
            if tk.kind == "rbrace":
                break
        rows, row, cell, nest = [], [], [], 0
        for t in body:
            if t.kind == "lbrace" or (t.kind == "cmd" and t.val == "begin"):
                nest += 1
            elif t.kind == "rbrace" or (t.kind == "cmd" and t.val == "end"):
                nest -= 1
            if nest:                      # 안쪽 {…}·환경의 &와 \\는 안쪽 것이다
                cell.append(t)
            elif t.kind == "dbs":
                row.append(cell); rows.append(row); row, cell = [], []
            elif t.kind == "amp":
                row.append(cell); cell = []
            else:
                cell.append(t)
        if cell or row:
            row.append(cell); rows.append(row)
        rows = [[Parser(c, self.ctx).parse_seq() for c in r] for r in rows if any(r)]
        if name in vocab.MATRIX_ENVS:
            return Matrix(vocab.MATRIX_ENVS[name], rows)
        if any(len(r) > 1 for r in rows):
            self.ctx.warnings.append("CASES_AMP_AS_SPACE: cases의 &는 공백(~~)으로 방출함 [제안]")
        return Cases(rows)


def _tokens_text(toks):
    """\\text{…} 안의 토큰을 문자열로 되돌린다. 렉서는 공백을 버리므로 토큰 사이 간격(pos)으로 공백을 복원한다."""
    out, end = [], None
    for t in toks:
        if end is not None and t.pos > end:
            out.append(" ")
        if t.kind in ("var", "num", "kor", "sym"):
            out.append(t.val)
            end = t.pos + len(t.val)
        elif t.kind in ("lbrace", "rbrace"):
            end = t.pos + 1
        elif t.kind == "cmd" and t.val == " ":
            out.append(" ")
            end = None
        else:
            end = None
    return "".join(out)


# \textcircled{…} → 원문자 한 글자
_CIRCLED = {**{str(n): chr(0x2460 + n - 1) for n in range(1, 21)},                        # ①~⑳
            **{c: chr(0x3260 + i) for i, c in enumerate("ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ")},      # ㉠~㉭
            **{c: chr(0x326E + i) for i, c in enumerate("가나다라마바사아자차카타파하")},      # ㉮~㉻
            **{chr(ord("a") + i): chr(0x24D0 + i) for i in range(26)},                    # ⓐ~ⓩ
            **{chr(ord("A") + i): chr(0x24B6 + i) for i in range(26)}}                    # Ⓐ~Ⓩ
_CIRCLED_PIECE = re.compile(r"\\textcircled\s*\{\s*([^{}\s]+)\s*\}|([①-⑳㉠-㉻ⓐ-ⓩⒶ-Ⓩ])|(\\sim(?![A-Za-z]))|(,)|(\\(?:to|rightarrow|longrightarrow)(?![A-Za-z]))|\\[ ,;:!]|[\s~]")


_SLASHED_CIRCLED = re.compile(r"(?<!\\)\\(?=[①-⑳㉠-㉻ⓐ-ⓩⒶ-Ⓩ])")


def unslash_circled(latex: str) -> str:
    """원문자 앞에 잘못 붙은 역슬래시(\\㉠)를 뗀다. 그런 명령은 없어서 편집기에서 빨갛게 보인다."""
    return _SLASHED_CIRCLED.sub("", latex)


def circled_text(latex: str):
    """원문자와 물결·쉼표·화살표만 있는 수식(①∼⑤, ㉠ → ㉡)이면 그대로 쓸 글, 아니면 None. 이런 것은 수식이 아니라 글로 내보낸다."""
    latex = unslash_circled(latex)
    out, pos, found = [], 0, False
    while pos < len(latex):
        m = _CIRCLED_PIECE.match(latex, pos)
        if not m:
            return None
        if m.group(1) is not None:
            if m.group(1) not in _CIRCLED:
                return None
            out.append(_CIRCLED[m.group(1)])
            found = True
        elif m.group(2):
            out.append(m.group(2))
            found = True
        elif m.group(3):
            out.append("~")
        elif m.group(4):
            out.append(", ")
        elif m.group(5):
            out.append(" → ")
        pos = m.end()
    return "".join(out) if found else None


_DELIM_ALIAS = {"lparen": "(", "rparen": ")", "lbrack": "[", "rbrack": "]", "lvert": "|", "rvert": "|"}


def _delim_script(tok, pos, role):
    v = tok.val
    if tok.kind == "sym" and v == ".":   # 안 보이는 구분자
        return None
    if tok.kind == "cmd" and v in _DELIM_ALIAS:
        return _DELIM_ALIAS[v]
    if tok.kind == "cmd" and (v in vocab.FLOOR_CEIL or v in vocab.FLOOR_CEIL.values()):
        return vocab.SYMBOLS[v][0]
    if tok.kind == "sym" and v in "([":
        return v
    if tok.kind == "sym" and v in ")]":
        return v
    if tok.kind == "sym" and v == "|":
        return "|"
    if tok.kind == "cmd" and vocab.ALIASES.get(v, v) in ("{", "}"):
        return "lbrace" if vocab.ALIASES.get(v, v) == "{" else "rbrace"
    if tok.kind == "cmd" and v == "|":
        raise MathError("\\left\\| (이중선)은 지원하지 않음", pos)
    shown = ("\\" + v) if tok.kind == "cmd" else v
    raise MathError("지원하지 않는 \\left/\\right 구분자: %s" % shown, pos)


# ---------------------------------------------------------------- 괄호 짝짓기
def _closer_key(n):
    s = n.base if isinstance(n, Script) else n
    if isinstance(s, Sym) and s.role == "close":
        return s
    return None


_SET_OPEN = Sym("lbrace", "set", "open")   # \left\{ … \right\} 본문에서 이미 열려 있는 { 를 대신하는 표시


def _operand_like(n):
    """앞에 이게 있으면 | 는 절댓값의 여는 선이 아니라 집합 조건 구분선이다."""
    if isinstance(n, Sym):
        return n.role == "close" or n.name in ("infty", "emptyset", "prime", "°")
    return isinstance(n, (Num, Var, Rm, TextN, Script, Group, Delim, Frac, Sqrt, Deco, Matrix, Binom))


def _is_set_separator(out, stack):
    if not stack or stack[-1][1].role != "open" or stack[-1][1].name not in ("{", "set"):
        return False
    prev = next((m for m in reversed(out) if not isinstance(m, Space)), None)
    return prev is not None and _operand_like(prev)


def pair_delims(nodes, in_set=False):
    """일반 괄호·대괄호·{ }·절댓값을 Delim으로 묶는다(높이가 있으면 변환 단계에서 LEFT/RIGHT로 승격).
    { 바로 안에서 피연산자 뒤에 오는 | 는 집합 조건 구분선(vert)이다: {x | x>0}. {|x|, 1}·{1, |x|}은 절댓값이다."""
    out, stack = [], []   # stack: (out 위치, 여는 Sym)
    if in_set:
        stack.append((-1, _SET_OPEN))
    for n in nodes:
        if isinstance(n, Sym) and n.role == "open":
            stack.append((len(out), n))
            out.append(n)
            continue
        if isinstance(n, Sym) and n.role == "bar":
            if stack and stack[-1][1].role == "bar":
                idx, o = stack.pop()
                out[idx:] = [Delim("|", "|", out[idx + 1:])]
            elif _is_set_separator(out, stack):
                out.append(Sym("vert", "mid", pos=n.pos))
            else:
                stack.append((len(out), n))
                out.append(n)
            continue
        cl = _closer_key(n)
        if cl is not None and stack:
            idx, o = stack[-1]
            if o.role == "open" and _OPEN.get(o.name) == cl.name:
                stack.pop()
                d = Delim(o.script, cl.script, out[idx + 1:], explicit=o.name in vocab.FLOOR_CEIL)
                out[idx:] = [Script(d, n.sub, n.sup) if isinstance(n, Script) else d]
                continue
        out.append(n)
    return out


def _repair_tokens(toks, ctx):
    """수식 조각 하나에서 짝이 갈라진 괄호를 일반 괄호로 돌린다. 한글로 쪼개진 조각이나 직접 입력한 수식에서 자주 생긴다.
    - 짝 없는 \\left X / \\right X: \\left·\\right를 떼고 X만 일반 괄호로 쓴다(크기 자동 맞춤은 없다). \\left. 처럼 안 보이는 쪽은 뗀다.
    - 짝 없는 raw { }: 글자 괄호 \\{ \\}로 읽는다(LaTeX 그룹이 아니다)."""
    drop, stack = set(), []
    for i, t in enumerate(toks):
        if t.kind == "cmd" and t.val == "left":
            stack.append(i)
        elif t.kind == "cmd" and t.val == "right":
            if stack:
                stack.pop()
            else:
                drop.add(i)
    drop.update(stack)
    if drop:
        for i in sorted(drop):
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if nxt is not None and nxt.kind == "sym" and nxt.val == ".":   # \left. \right. : 안 보이는 괄호
                drop.add(i + 1)
        toks = [t for i, t in enumerate(toks) if i not in drop]
        ctx.warnings.append("PAREN_UNPAIRED: 짝이 없는 \\left/\\right는 크기 맞춤 없는 일반 괄호로 바꿈")
    opens, bad = [], set()
    for i, t in enumerate(toks):
        if t.kind == "lbrace":
            opens.append(i)
        elif t.kind == "rbrace":
            if opens:
                opens.pop()
            else:
                bad.add(i)
    bad.update(opens)
    if bad:
        toks = [Tok("cmd", "{" if t.kind == "lbrace" else "}", t.pos) if i in bad else t for i, t in enumerate(toks)]
        ctx.warnings.append("BRACE_LITERAL: 짝이 없는 { } 는 글자 괄호 \\{ \\}로 읽음")
    return toks


def parse(latex: str, ctx: Ctx):
    toks = _repair_tokens(lex(latex), ctx)
    p = Parser(toks, ctx)
    nodes = p.parse_seq()
    return romanize(nodes)


# ---------------------------------------------------------------- 로마체(rm)·이탤릭체(it) 기준
# 기준(1단계):
#  1) 영문 대문자 변수(점·도형 이름: A, B, ABC)와 그리스 대문자는 rm. 단, 함수·첨자 기반(F(x), A^c, C_r)은 it로 둔다.
#  2) 숫자 바로 뒤에 오는 단위(cm, km, kg, m^2 …)는 rm.
#  3) 도형 기호(각·삼각형·합동·닮음…)가 대문자 사이에 끼면 한 번의 rm으로 이어서 묶는다.
#  4) 그 밖의 소문자 변수(x, y, n …)는 it. rm 뒤에는 it로 되돌린다(emit이 처리).
_GEO_CONNECT = frozenset({"angle", "triangle", "equiv", "cong", "sim", "parallel", "perp"})
UNITS = frozenset({"mm", "cm", "m", "km", "mg", "g", "kg", "ml", "l", "s"})


def _is_greek_upper(n):
    return isinstance(n, Sym) and n.name in vocab.GREEK_UPPER


def _is_upper(n):
    if _is_greek_upper(n):
        return True
    return isinstance(n, Var) and n.c.isascii() and n.c.isupper()


def _is_func_like(nodes, i):
    """대문자 뒤에 ( 가 오면 함수 이름(F(x))으로 본다."""
    j = i + 1
    while j < len(nodes) and _is_prime(nodes[j]):    # F'(x), F''(x)
        j += 1
    if j >= len(nodes):
        return False
    nx = nodes[j]
    return isinstance(nx, Delim) and nx.open == "(" or (isinstance(nx, Sym) and nx.role == "open")


def _eligible(nodes, i):
    return _is_greek_upper(nodes[i]) or (_is_upper(nodes[i]) and not _is_func_like(nodes, i))


def _is_prime(n):
    return isinstance(n, Sym) and n.name == "prime"


def _is_connect(n):
    return isinstance(n, Sym) and n.name in _GEO_CONNECT


def _letter_of(n):
    """영문 변수 한 글자(또는 그 글자를 밑으로 하는 위첨자·아래첨자 조각)의 소문자. 아니면 None."""
    if isinstance(n, Script):
        n = n.base
    return n.c.lower() if isinstance(n, Var) and n.c.isascii() and n.c.isalpha() else None


def _unit_run(nodes, i):
    """숫자 nodes[i] 뒤에 붙은 영문자 조각들과 그 다음 위치(끝은 포함하지 않음)."""
    j, run = i + 1, []
    while j < len(nodes):
        n = nodes[j]
        if _letter_of(n) is None:
            break
        run.append(n)
        j += 1
        if isinstance(n, Script):
            break
    return run, j


def _find_unit_runs(nodes):
    """이 단계에서 숫자 뒤에 붙은 단위 후보: {숫자 위치: (글자 조각들, 끝 위치, 글자)}과 그 조각들의 위치 집합."""
    runs, in_run = {}, set()
    for i, n in enumerate(nodes):
        if isinstance(n, Num):
            run, end = _unit_run(nodes, i)
            letters = "".join(_letter_of(r) for r in run)
            if run and letters in UNITS:
                runs[i] = (run, end, letters)
                in_run.update(range(i + 1, end))
    return runs, in_run


def _node_children(n):
    """노드 안쪽의 글 목록들(분수의 분자·분모, 괄호 안, 첨자 …). \\mathit·\\mathrm 안은 보지 않는다."""
    if isinstance(n, ItGroup):
        return []
    if isinstance(n, Frac):
        return [n.num, n.den]
    if isinstance(n, Sqrt):
        return [n.body] + ([n.index] if n.index else [])
    if isinstance(n, Script):
        base = [[n.base]] if n.base is not None and not isinstance(n.base, (Var, Rm)) else []
        return base + [x for x in (n.sub, n.sup) if x]
    if isinstance(n, (Group, Delim, Deco)):
        return [n.body]
    if isinstance(n, (Matrix, Cases)):
        return [c for r in n.rows for c in r]
    if isinstance(n, Binom):
        return [n.top, n.bottom]
    return []


def _scan_vars(nodes, acc=None):
    """식 전체(분수·괄호 안까지)에서 단위가 아닌 변수로 쓰인 영문자(소문자)."""
    acc = set() if acc is None else acc
    _, in_run = _find_unit_runs(nodes)
    for k, n in enumerate(nodes):
        if k not in in_run and _letter_of(n):
            acc.add(_letter_of(n))
        for child in _node_children(n):
            _scan_vars(child, acc)
    return acc


_UNIT_VARS = contextvars.ContextVar("unit_vars", default=None)


def _wrap_units(nodes):
    """숫자 뒤 단위(cm, kg, 5m …)는 직립(rm)으로 감싼다.
    한 글자 단위(m, g, l, s)는 식 전체에 그 글자가 변수로도 쓰였으면 단위로 보지 않는다(y=mx-5m, \\frac{5m}{2}=mx의 5m은 변수)."""
    runs, _ = _find_unit_runs(nodes)
    variables = _UNIT_VARS.get()
    if variables is None:
        variables = _scan_vars(nodes)
    out, i = [], 0
    while i < len(nodes):
        out.append(nodes[i])
        if i in runs:
            run, end, letters = runs[i]
            if len(letters) > 1 or letters not in variables:
                out.append(Rm(run))
                i = end
                continue
        i += 1
    return out


def _wrap_upper(nodes):
    out, i, n = [], 0, len(nodes)
    while i < n:
        starts = _eligible(nodes, i) or (_is_connect(nodes[i]) and i + 1 < n and
                                         (_eligible(nodes, i + 1) or _is_connect(nodes[i + 1])))
        if not starts:
            out.append(nodes[i]); i += 1
            continue
        j = i
        while j < n:
            if _eligible(nodes, j) or _is_connect(nodes[j]):
                j += 1
            elif _is_prime(nodes[j]) and j > i and (_is_upper(nodes[j - 1]) or _is_prime(nodes[j - 1])):
                j += 1                                   # B' → rm B prime (프라임은 rm 안에 포함)
            else:
                break
        run = nodes[i:j]
        while run and _is_connect(run[-1]):      # 끝의 기호는 rm 밖으로
            run.pop(); j -= 1
        if any(_is_upper(x) for x in run):
            out.append(Rm(run))
        else:
            out.extend(nodes[i:j])
        i = max(j, i + 1)
    return out


def romanize(nodes):
    """AST 전체에 rm/it 기준을 적용한다. 이미 Rm인 노드(\\mathrm)는 건드리지 않는다."""
    token = _UNIT_VARS.set(_scan_vars(nodes)) if _UNIT_VARS.get() is None else None   # 식 전체의 변수는 맨 바깥에서 한 번만 센다
    try:
        return _wrap_upper(_wrap_units(_flatten_primes([_descend(n) for n in nodes])))
    finally:
        if token is not None:
            _UNIT_VARS.reset(token)


def _flatten_primes(nodes):
    """B^{\\prime}, B^{'} 처럼 프라임만 윗첨자로 달린 형태를 B' 와 같은 B prime 나열로 편다."""
    out = []
    for n in nodes:
        if (isinstance(n, Script) and isinstance(n.base, Var) and n.sub is None and n.sup
                and all(_is_prime(x) for x in n.sup)):
            out.append(n.base)
            out.extend(n.sup)
        else:
            out.append(n)
    return out


_SET_OPS = frozenset({"cup", "cap", "setminus"})


def _set_like(nodes):
    """대문자 집합 이름과 집합 연산만으로 된 목록(A, A∪B …)."""
    return (any(_is_upper(x) for x in nodes)
            and all(_is_upper(x) or (isinstance(x, Sym) and x.name in _SET_OPS) for x in nodes))


def _is_complement(n):
    """여집합 표기: 밑이 대문자 집합(A, (A∪B))이고 첨자가 c나 C 하나뿐인 A^c·A^C.
    밑이 소문자인 x^c는 지수라서 해당 없다. 사진에서 소문자 c로 읽히는 일이 있어 c·C를 같게 본다."""
    if not isinstance(n, Script) or n.sub is not None or not n.sup or len(n.sup) != 1:
        return False
    s = n.sup[0]
    s = s.body[0] if isinstance(s, Rm) and len(s.body) == 1 else s
    if not (isinstance(s, Var) and s.c in ("c", "C")):
        return False
    b = n.base
    if isinstance(b, Rm):
        b = b.body[0] if len(b.body) == 1 else None
    if isinstance(b, Var):
        return b.c.isascii() and b.c.isupper()
    return isinstance(b, Delim) and b.open == "(" and _set_like(b.body)


def _descend(n):
    if isinstance(n, Frac):
        return Frac(romanize(n.num), romanize(n.den))
    if isinstance(n, Sqrt):
        return Sqrt(romanize(n.body), romanize(n.index) if n.index else n.index)
    if isinstance(n, Script):
        if _is_complement(n):   # 여집합 A^C: 밑과 C 모두 rm(대문자 집합 이름과 같은 규칙)
            base = n.base if isinstance(n.base, Rm) else (Rm([n.base]) if isinstance(n.base, Var) else _descend(n.base))
            return Script(base, None, [Rm([Var("C")])])
        base = n.base if n.base is None or isinstance(n.base, (Var, Rm)) else _descend(n.base)
        return Script(base, romanize(n.sub) if n.sub else n.sub, romanize(n.sup) if n.sup else n.sup)
    if isinstance(n, ItGroup):
        return n
    if isinstance(n, Group):
        return Group(romanize(n.body))
    if isinstance(n, Delim):
        return Delim(n.open, n.close, romanize(n.body), n.explicit)
    if isinstance(n, Deco):
        return Deco(n.kind, romanize(n.body))
    if isinstance(n, Matrix):
        return Matrix(n.kind, [[romanize(c) for c in r] for r in n.rows])
    if isinstance(n, Binom):
        return Binom(romanize(n.top), romanize(n.bottom))
    if isinstance(n, Cases):
        return Cases([[romanize(c) for c in r] for r in n.rows])
    return n
