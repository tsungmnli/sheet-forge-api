"""LaTeX → 한글 수식 스크립트 어휘표 (README 4.3.1).

본 제품은 한글과컴퓨터의 글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.

status
  verified   사용자가 한글에서 렌더링을 확인한 표기(수식 갤러리 v1·v2, sample_symbols.hwpx, hwp_equation_check_2·3.hwpx).
  documented 한컴 공식 문서 기준이지만 렌더링 미확인. 기본값에서는 변환기가 막는다(6.7 방출 정책).
"""
VERIFIED = "verified"
DOCUMENTED = "documented"

# 문서 표기를 우선한다(README 4.3.1). 함수명은 소문자만 유효(LOG·LN·LIM은 이탤릭 글자로 렌더링됨).
SYMBOLS = {
    # 관계·연산
    "le": ("LEQ", VERIFIED), "ge": ("GEQ", VERIFIED), "ne": ("!=", VERIFIED),
    "pm": ("PLUSMINUS", VERIFIED), "times": ("times", VERIFIED), "div": ("DIVIDE", VERIFIED),
    "cdot": ("cdot", VERIFIED), "circ": ("CIRC", VERIFIED),
    "infty": ("inf", VERIFIED), "therefore": ("therefore", VERIFIED),
    "cdots": ("CDOTS", VERIFIED),      # 가운데 점 ⋯. 한글에서는 대문자 CDOTS (소문자 cdots 아님)
    "to": ("->", VERIFIED), "Rightarrow": ("RARROW", VERIFIED), "Leftrightarrow": ("LRARROW", VERIFIED),
    "forall": ("FORALL", VERIFIED),
    # 집합
    "in": ("IN", VERIFIED), "notin": ("notin", VERIFIED), "subset": ("SUBSET", VERIFIED),
    "cup": ("cup", VERIFIED), "cap": ("cap", VERIFIED), "emptyset": ("EMPTYSET", VERIFIED),
    "supset": ("SUPSET", VERIFIED), "subseteq": ("SUBSETEQ", VERIFIED), "supseteq": ("SUPSETEQ", VERIFIED),
    "subsetneq": ("⊊", VERIFIED),      # 한글 수식 명령이 없어 특수문자 그대로 쓴다
    "setminus": ("-", VERIFIED),       # 차집합: A - B
    "{": ("lbrace", VERIFIED), "}": ("rbrace", VERIFIED),
    # 기하. 평행·수직은 sample.hwpx(`bar{rm AB} ⫽ bar{rm CD}`, `bar {rm AB} BOT bar {rm CD}`)로 확인했다.
    # 평행은 VERT(‖)가 아니라 유니코드 ⫽(U+2AFD)다.
    "angle": ("angle", VERIFIED), "triangle": ("TRIANGLE", VERIFIED),   # rm 안에서는 대문자 TRIANGLE(△ABC)
    "equiv": ("EQUIV", VERIFIED),      # 합동: rm TRIANGLE ABE EQUIV TRIANGLE BCF
    "prime": ("prime", VERIFIED),      # B' → rm B prime
    "perp": ("BOT", VERIFIED), "parallel": ("⫽", VERIFIED),
    # 사각형·빈칸 □는 한글 수식 명령이 없어 특수문자 그대로 쓴다(□ rm ABCD). \square는 같은 뜻의 다른 표기
    "Box": ("□", VERIFIED), "square": ("□", VERIFIED),
    "blankbox": ("§BOX§", VERIFIED),   # \boxed{\text{(가)}}의 자리표시(blank_box.py). 변환 끝에 BOX{~ ~}로 채운다
    # 큰 연산자 (아래·위 첨자와 함께 쓰임)
    "sum": ("sum", VERIFIED), "int": ("int", VERIFIED),
    # 그리스 소문자
    "alpha": ("alpha", VERIFIED), "beta": ("beta", VERIFIED), "theta": ("theta", VERIFIED), "pi": ("pi", VERIFIED),
    "exists": ("EXIST", VERIFIED), "wedge": ("WEDGE", VERIFIED), "vee": ("VEE", VERIFIED),
    "sim": ("SIM", VERIFIED),          # 닮음: TRIANGLE rm ABC SIM TRIANGLE DEF (한글 확인)
    "cong": ("CONG", VERIFIED),        # 합동(≅). 한글 입력은 ~= 이지만 거의 안 쓰여 CONG으로 둠
    "approx": ("APPROX", VERIFIED),
    "because": ("BECAUSE", VERIFIED), "ldots": ("LDOTS", VERIFIED),
    "prod": ("PROD", VERIFIED),
    # 한글 명령이 없거나 명령이 통하지 않아 특수문자 그대로 쓰는 부등호
    "leqq": ("≦", VERIFIED), "geqq": ("≧", VERIFIED), "lneqq": ("≨", VERIFIED), "gneqq": ("≩", VERIFIED),
    # 화살표·점·기타. 대소문자가 뜻을 가른다: LRARROW는 ⇔, lrarrow는 ↔
    "mp": ("MINUSPLUS", VERIFIED), "bigcirc": ("BIGCIRC", VERIFIED),          # ◯ 문자는 세로로 긴 타원이 된다
    "Leftarrow": ("LARROW", VERIFIED), "leftrightarrow": ("lrarrow", VERIFIED),
    "nabla": ("NABLA", VERIFIED), "partial": ("PARTIAL", VERIFIED),
    "vdots": ("VDOTS", VERIFIED), "ddots": ("DDOTS", VERIFIED),
    # 바닥·천장. 짝을 이루면 LEFT ⌊ … RIGHT ⌋
    "lfloor": ("⌊", VERIFIED), "rfloor": ("⌋", VERIFIED), "lceil": ("⌈", VERIFIED), "rceil": ("⌉", VERIFIED),
}
for _g in ("gamma", "delta", "epsilon", "zeta", "eta", "iota", "kappa", "lambda", "mu", "nu", "xi",
           "rho", "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega"):
    SYMBOLS[_g] = (_g, VERIFIED)
# 그리스 대문자: 한글은 대문자 이름이 대문자 글자를 낸다. 영문 대문자처럼 rm으로 묶는다(parser.romanize).
GREEK_UPPER = ("Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Phi", "Psi", "Omega")
for _g in GREEK_UPPER:
    SYMBOLS[_g] = (_g.upper(), VERIFIED)
# 앞뒤에 얇은 공백(`)을 넣는 기호·함수
SPACED_SYMS = {"Leftarrow", "leftrightarrow", "Rightarrow", "Leftrightarrow",
               "mid"}   # mid = 집합 조건 구분선 {x | …}의 vert. 붙으면 답답해서 앞뒤에 얇은 공백을 둔다
SPACED_FUNCS = {"mod"}
# 짝 구분자와 행렬 환경(LaTeX 이름 → 한글 명령)
FLOOR_CEIL = {"lfloor": "rfloor", "lceil": "rceil"}
MATRIX_ENVS = {"matrix": "matrix", "pmatrix": "pmatrix", "bmatrix": "bmatrix", "vmatrix": "dmatrix"}

# 부정 집합 기호. 어휘표(SYMBOLS)에 넣지 않는 이유: 허용 어휘에 \nsubset을 올리면 웹 미리보기(KaTeX)가 못 그린다.
# 인식 결과·웹 편집기는 \not\subset 꼴로 쓰고, \nsubset 같은 변형도 여기서 받는다. 값: (한글 스크립트, 이름).
NEG = {
    "subset": ("NSUBSET", "nsubset"), "supset": ("NSUPSET", "nsupset"), "subseteq": ("NSUBSETEQ", "nsubseteq"),
    "supseteq": ("NSUPSETEQ", "nsupseteq"),
    "ni": ("NOTNI", "notni"), "in": ("notin", "notin"),
}
NEG_DIRECT = {"nsupseteq": "supseteq", "nsubset": "subset", "nsupset": "supset", "nsubseteq": "subseteq", "notni": "ni"}

# 함수명: 한글이 자동으로 곧은 글자로 표시한다. 소문자만 유효 [검증 v1 H04b·H05b·H06b].
FUNCS = {
    "sin": VERIFIED, "cos": VERIFIED, "tan": VERIFIED, "log": VERIFIED, "ln": VERIFIED,
    "lim": VERIFIED, "min": VERIFIED,
    "max": VERIFIED, "sec": VERIFIED, "csc": VERIFIED, "cot": VERIFIED, "exp": VERIFIED,
    "lg": VERIFIED, "gcd": VERIFIED, "det": VERIFIED, "mod": VERIFIED,
    "arcsin": VERIFIED, "arccos": VERIFIED, "arctan": VERIFIED,
    "sinh": VERIFIED, "cosh": VERIFIED, "tanh": VERIFIED,
}
# 함수명 뒤 얇은 공백(`)을 넣지 않는 것: lim은 갤러리 H06에서 넣지 않은 형태로 검증됨.
NO_THIN_SPACE = {"lim"}

# 한글 수식 편집기의 예약어. 연속한 영문자가 이 단어와 겹치면 변수가 명령으로 해석된다(xin → ξn).
# 변수는 항상 글자마다 공백으로 분리해 방출하므로 충돌이 생기지 않는다 [검증 v2 V07·V08].
_RESERVED = {"over", "atop", "sqrt", "root", "of", "rm", "it", "bold", "left", "right", "cases", "bar",
             "vec", "hat", "dot", "ddot", "under", "arch", "tilde", "check", "acute", "grave", "dyad",
             "matrix", "pmatrix", "bmatrix", "dmatrix", "choose", "binom", "scale", "from", "to",
             "if", "for", "and", "hom", "ker", "deg", "arg", "dim", "pr", "exp", "sum", "int", "prod",
             "in", "notin", "vert", "cup", "cap", "inf", "angle", "triangle", "mod", "times", "div", "cdot"}
RESERVED_WORDS = (_RESERVED | {v[0].lower() for v in SYMBOLS.values()} | {v[0].lower() for v in NEG.values()}
                  | set(FUNCS))

# 유니코드로 들어오는 기호(OCR 출력 등) → 명령. 검증된 것만.
UNICODE_CMD = {
    "≤": "le", "≥": "ge", "≠": "ne", "±": "pm", "×": "times", "÷": "div", "·": "cdot", "∞": "infty",
    "∴": "therefore", "∈": "in", "∉": "notin", "⊂": "subset", "⊃": "supset", "⊆": "subseteq", "⊇": "supseteq", "⊊": "subsetneq", "∖": "setminus",
    "≦": "leqq", "≧": "geqq", "≨": "lneqq", "≩": "gneqq", "∓": "mp", "◯": "bigcirc", "○": "bigcirc",
    "⇐": "Leftarrow", "↔": "leftrightarrow", "∇": "nabla", "∂": "partial", "⋮": "vdots", "⋱": "ddots",
    "⌊": "lfloor", "⌋": "rfloor", "⌈": "lceil", "⌉": "rceil",
    "⊄": "nsubset", "⊅": "nsupset", "⊈": "nsubseteq", "∌": "notni",
    # ⊋는 한글 명령 이름을 확인하기 전이라 일부러 어휘표에 없는 이름으로 보낸다(없으면 작은 글자로 조용히 통과한다)
    "⊉": "nsupseteq", "⊋": "supsetneq", "∪": "cup", "∩": "cap", "∅": "emptyset",
    "→": "to", "⌢": "frown", "⌒": "frown", "⇒": "Rightarrow", "⇔": "Leftrightarrow", "∠": "angle", "△": "triangle", "∘": "circ",
    "∀": "forall", "∥": "parallel", "⫽": "parallel", "⊥": "perp", "□": "Box", "θ": "theta", "π": "pi", "α": "alpha", "β": "beta",
}

# 명령 별칭(정규화)
ALIASES = {
    "dfrac": "frac", "tfrac": "frac", "cfrac": "frac", "leq": "le", "geq": "ge", "neq": "ne",
    "rightarrow": "to", "implies": "Rightarrow", "iff": "Leftrightarrow", "lbrace": "{", "rbrace": "}",
    "varnothing": "emptyset", "dots": "ldots", "bmod": "mod", "boldsymbol": "mathbf", "bm": "mathbf", "dbinom": "binom", "tbinom": "binom", "operatorname": "mathrm", "textrm": "mathrm", "text": "text", "mathbb": "mathbb",
    "lvert": "|", "rvert": "|", "vert": "|", "overline": "overline", "bar": "overline", "displaystyle": "displaystyle",
    "varsubsetneq": "subsetneq", "subsetneqq": "subsetneq", "smallsetminus": "setminus",
    "overgroup": "overparen", "wideparen": "overparen", "overarc": "overparen",   # 호(arc)를 나타내는 같은 뜻의 표기
}

# 글자 위에 얹는 장식: LaTeX 명령 → 한글 수식 명령. sample.hwpx에서 확인한 표기만 둔다.
#   arch{rm AB} 호 · bar{rm AB} 선분 · vec{rm AB} 반직선 · dyad{rm AB} 직선 · dot{…} 순환소수
#   hat {rm ABC} 위 모자(\widehat. 호는 \overparen) · under {…} 밑줄 · bold {…} 굵은 글씨
DECO_CMDS = {"overline": "bar", "overparen": "arch", "overrightarrow": "vec", "vec": "vec",
             "overleftrightarrow": "dyad", "dot": "dot",
             "underline": "under", "hat": "hat", "widehat": "hat", "mathbf": "bold"}

SPACE_CMDS = {",": "`", ";": "~", ":": "~", " ": "~", "quad": "~~", "qquad": "~~~~", "!": ""}
