"""그림 AI 복원을 파일 하나로 시험한다(개발자용). DB·서버 없이 돈다.

  uv run python scripts/redraw_figure.py 그림.png --memo "부채꼴 ODB가 색칠된 영역이야." --dry-run
  uv run python scripts/redraw_figure.py 그림.png --memo "부채꼴 ODB가 색칠된 영역이야."

--dry-run은 보낼 모델·프롬프트만 보여 주고 API를 부르지 않는다(키 불필요).
실제 실행은 과금되는 호출 1번이며 자동 재시도를 하지 않는다. 키는 SHEET_FORGE_LLM_API_KEY(.env)에서 읽는다.
이 명령의 사용량은 시험지에 속하지 않아 usage_events에 기록하지 않고 화면에만 보여 준다.
"""
import argparse
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from app.api.core.settings import Settings  # noqa: E402
from app.recognition import meter  # noqa: E402
from app.recognition.llm.client import GeminiClient  # noqa: E402
from app.recognition.llm.figure_redraw import PROMPT_VERSION, build_prompt, redraw  # noqa: E402
from app.recognition.ports import LlmError, LlmLimits  # noqa: E402

_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


def _print_usage(calls) -> None:
    for c in calls:
        total = c["input_tokens"] + c["output_tokens"] + c["thinking_tokens"]
        print(f"토큰: 입력 {c['input_tokens']} / 출력 {c['output_tokens']} (이미지 {c['image_output_tokens']}) "
              f"/ 생각 {c['thinking_tokens']} / 합계 {total} · {c['latency_ms'] / 1000:.1f}초 · {c['status']}")


def main(argv=None, client=None, settings=None) -> int:
    ap = argparse.ArgumentParser(description="그림 AI 복원 시험")
    ap.add_argument("image", type=Path, help="원본 그림(PNG 또는 JPEG)")
    ap.add_argument("--memo", default="", help="선생님 한 줄 메모")
    ap.add_argument("--out", type=Path, help="결과 파일 이름(확장자는 결과 형식에 맞춰 바뀐다)")
    ap.add_argument("--dry-run", action="store_true", help="API를 부르지 않고 보낼 내용만 확인")
    args = ap.parse_args(argv)
    settings = settings or Settings.from_env()
    try:
        data = args.image.read_bytes()
        with Image.open(io.BytesIO(data)) as im:
            fmt, size = im.format, im.size
        prompt = build_prompt(args.memo)
    except (OSError, ValueError) as exc:
        print(f"실행할 수 없어요: {exc}")
        return 1
    if fmt not in ("PNG", "JPEG"):
        print("PNG나 JPEG 그림만 넣을 수 있어요.")
        return 1
    print(f"모델 {settings.figure_model} · 프롬프트 {PROMPT_VERSION} · 원본 {size[0]}x{size[1]}")
    if args.dry_run:
        print("----- 보낼 프롬프트 -----")
        print(prompt)
        return 0
    if client is None:
        if not settings.llm_api_key:
            print("SHEET_FORGE_LLM_API_KEY가 없어요. .env를 확인해 주세요.")
            return 1
        client = GeminiClient(settings.llm_api_key)
    base = args.out or args.image.with_name(args.image.stem + "_redraw")
    # 돈을 쓰기 전에 덮어쓸 파일이 있는지 본다(결과 형식은 아직 모른다)
    existing = [p for p in (base.with_suffix(e) for e in _EXT.values()) if p.exists()]
    if existing or not base.parent.is_dir():
        print(f"결과를 저장할 수 없어요(같은 이름의 파일이 있거나 폴더가 없음): {existing[0] if existing else base.parent}")
        return 1
    limits = LlmLimits(timeout_s=float(settings.figure_timeout_s), retries=0)
    with meter.collect() as calls:
        try:
            result = redraw(client, settings.figure_model, data, args.memo, limits=limits)
        except LlmError as exc:
            _print_usage(calls)
            print(f"생성 실패: {exc}")
            return 1
    _print_usage(calls)
    out = base.with_suffix(_EXT[result.mime_type])
    out.write_bytes(result.image)
    try:
        with Image.open(io.BytesIO(result.image)) as im:
            w, h = im.size
        drift = abs((w / h) / (size[0] / size[1]) - 1) * 100
        print(f"저장: {out} · {w}x{h} · 원본과의 가로세로 비율 차이 {drift:.1f}%")
    except OSError:
        print(f"저장: {out} (그림 크기를 읽지 못함)")
    if result.image_count > 1:
        print(f"응답에 그림이 {result.image_count}장 있어 마지막 것을 저장했어요.")
    print("점 이름·수치·선·색칠 영역을 원본과 직접 비교해 주세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
