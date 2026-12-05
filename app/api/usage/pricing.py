"""모델 단가와 예상 비용. DB·웹 프레임워크에 기대지 않는 순수 함수라 따로 시험할 수 있다.

단가는 100만 토큰당 USD(유료 표준 요금)다. 공급자가 값을 자주 바꾸므로(소개 가격 종료 등) 코드 기본값은 확인한 것만 두고,
바뀐 값은 환경 변수 SHEET_FORGE_MODEL_PRICES로 덮는다. 형식: "모델=입력/출력[/이미지출력]" 을 ;로 잇는다.
  예) gemini-3.8-flash=1.50/7.50
- 출력 단가는 생각(thinking) 토큰에도 쓴다(공급자가 생각 토큰을 출력 요금으로 받는다).
- 이미지 출력 단가를 빼면 이미지 토큰도 출력 단가로 센다.
- 단가를 모르는 모델의 호출은 비용에 넣지 않고 unpriced_calls로 따로 센다(0달러로 속이지 않는다).
계산한 비용은 서버가 기록한 토큰 기준의 추정치다. 실제 청구액은 공급자 콘솔이 기준이다.
"""
from dataclasses import dataclass

M = 1_000_000


@dataclass(frozen=True)
class Price:
    input: float
    output: float               # 글·생각 출력
    image_output: float | None  # 이미지 출력. None이면 output을 쓴다
    source: str = "default"     # default(코드) | env(환경 변수)


# 확인한 값만 둔다: Google 공식 가격표(2026-11 확인), 유료 Standard 요금
# - gemini-3.8-flash는 소개 가격(~2026-12-31). 2027-01-01부터 1.50/7.50 → 그날 MODEL_PRICES로 덮거나 여기를 고친다.
#   단가는 기간 전체에 소급 적용되므로, 바꾸면 과거 기간의 비용도 새 단가로 다시 계산된다.
DEFAULT_PRICES = {
    "gemini-3-pro-image": Price(2.0, 12.0, 120.0),   # 그림 다시 그리기. 이미지 출력 120
    "gemini-3.5-flash-lite": Price(0.30, 2.50, None),   # 문제 칸 나누기·읽기
    "gemini-3.8-flash": Price(0.75, 3.75, None),   # 다시 읽기
}

# 그림 생성 기록이 아직 없을 때 쓰는 대략값(1K 이미지 한 장 기준). 기록이 쌓이면 본인 평균으로 바꾼다
DEFAULT_REDRAW_TOKENS = {"input_tokens": 2200, "output_tokens": 1520, "thinking_tokens": 0, "image_output_tokens": 1120}


def parse_prices(text: str) -> dict:
    """환경 변수 문자열 → {model: Price}. 잘못된 항목은 ValueError(시작할 때 바로 알 수 있게)."""
    out = {}
    for part in (text or "").split(";"):
        part = part.strip()
        if not part:
            continue
        model, sep, nums = part.partition("=")
        model = model.strip()
        try:
            vals = [float(v) for v in nums.split("/")]
        except ValueError:
            vals = []
        if not sep or not model or len(vals) not in (2, 3) or any(v < 0 for v in vals):
            raise ValueError(f"MODEL_PRICES 항목 형식이 잘못됐어요: {part!r} (예: 모델=입력/출력[/이미지출력])")
        out[model] = Price(vals[0], vals[1], vals[2] if len(vals) == 3 else None, "env")
    return out


def load_prices(text: str) -> dict:
    """코드 기본값 위에 환경 변수 값을 덮는다(같은 모델이면 환경 변수가 이긴다)."""
    return {**DEFAULT_PRICES, **parse_prices(text)}


def cost_of(row, price: Price | None) -> float | None:
    """토큰 합계 dict 하나의 비용(USD). 단가가 없으면 None. image_output_tokens는 output_tokens의 일부다."""
    if price is None:
        return None
    img = int(row.get("image_output_tokens") or 0)
    text_out = int(row.get("output_tokens") or 0) - img + int(row.get("thinking_tokens") or 0)
    img_rate = price.image_output if price.image_output is not None else price.output
    return (int(row.get("input_tokens") or 0) * price.input + max(text_out, 0) * price.output + img * img_rate) / M


_TOKEN_KEYS = ("input_tokens", "output_tokens", "thinking_tokens", "image_output_tokens")


def pricer(prices: dict):
    """row(model 포함) → 비용 또는 None. usage_summary에 넘긴다.
    기록할 때 저장한 비용(recorded_cost)이 있으면 그 값을 쓰고, 지금 단가는 저장값이 없는 호출에만 쓴다.
    - 호출 한 건: recorded_cost가 있으면 그 값, 없으면 토큰 × 지금 단가
    - 묶은 합계(open_calls가 있는 행): recorded_cost 합 + 저장값 없는 호출(open_*)의 토큰 × 지금 단가.
      저장값 없는 호출의 단가를 모르면, 저장값도 하나 없을 때만 None(전부 단가 모름)이고 아니면 저장값만 돌려준다.
    """
    def price(row):
        p = prices.get(row.get("model") or "")
        rec = row.get("recorded_cost")
        if "open_calls" in row:
            if not int(row.get("open_calls") or 0):
                return float(rec or 0)
            c = cost_of({k: row.get(f"open_{k}") for k in _TOKEN_KEYS}, p)
            if c is None:
                return None if rec is None else float(rec)
            return float(rec or 0) + c
        return float(rec) if rec is not None else cost_of(row, p)
    return price


def usd(v: float | None) -> float | None:
    return None if v is None else round(v, 6)
