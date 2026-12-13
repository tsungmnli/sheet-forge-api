"""API 설정 (설계 6장). 환경 변수 SHEET_FORGE_* 로 바꿀 수 있다."""
import os
from dataclasses import dataclass

from ...envfile import load_env_file


@dataclass(frozen=True)
class Settings:
    max_problems: int = 200
    max_figures: int = 200
    max_image_bytes: int = 5 * 1024 * 1024
    max_image_px: int = 8000
    max_body_bytes: int = 32 * 1024 * 1024
    cors_origins: tuple = ()
    # B0: DB (웹 REST API 설계 D1·D3). database_url이 비어 있으면 DB 없이 동작한다(내보내기만 쓰는 개발·테스트).
    database_url: str = ""
    database_url_ro: str = ""             # 내보내기 경로용 읽기 계정. 비어 있으면 database_url을 쓴다
    db_pool_size: int = 5
    db_connect_timeout_s: int = 3
    # B1: 이미지 저장소(MinIO)와 사진 제한 (웹 REST API 설계 D4·9장)
    minio_endpoint: str = ""             # 호스트:포트. 비어 있으면 저장소 없이 동작(사진 API는 503)
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "sheet-forge"
    storage_dir: str = ""                # 개발 전용: 이 폴더에 이미지를 저장(MinIO보다 우선). 운영에서는 비워 둔다
    minio_secure: bool = False           # TLS(https) 사용 여부
    max_photo_bytes: int = 20 * 1024 * 1024
    max_pages_per_exam: int = 0        # 시험지 한 건의 사진 수 상한. 0이면 제한 없음
    # B2: 문제 읽기 (웹 REST API 설계 5.4·9장)
    max_read_batch: int = 50           # 한 번에 읽기 최대 문제 수
    trash_retention_days: int = 30      # 휴지통 보관 일수(설계 5.9, web-design A2-7). 지나면 작업자가 영구 삭제(B4-6)
    daily_read_limit: int = 200        # 하루 읽기 한도(다시 읽기는 2배 가중). 설계 13장 8번(1인 하루 200문제), 엔진 단가가 정해지면 조정
    default_owner_id: str = "owner_default"  # 인증 전 단일 소유자(D3). 인증이 정해지면 deps.current_user가 대신한다
    # B5-2a: LLM 공급자 (인식 파이프라인 설계 8.3). 키는 Secret으로만 넣는다(이미지·저장소에 두지 않음)
    llm_api_key: str = ""
    segment_model: str = "gemini-3.5-flash-lite"
    read_model: str = "gemini-3.5-flash-lite"
    reread_model: str = "gemini-3.8-flash"
    llm_timeout_s: int = 30
    figure_model: str = "gemini-3-pro-image"   # 그림 AI 복원(이미지 출력 모델). 읽기 모델과 별개
    figure_timeout_s: int = 180
    daily_redraw_limit: int = 20       # 하루 그림 AI 복원 횟수(한국 시간 기준). 이미지 출력은 비싸서 읽기 한도와 따로 둔다. 0이면 막는다
    model_prices: str = ""             # 모델 단가(100만 토큰당 USD) 덮어쓰기. 형식은 pricing.py. 예: gemini-3.8-flash=0.75/3.75
    # 그림 AI 복원만 따로 fake/real. 비우면 recognition_engine을 따른다. 아래 fake_* 는 fake일 때만 쓴다(개발용)
    figure_engine: str = ""
    fake_redraw_mark: bool = True       # 미리보기에 주황 테두리(원본과 구분되게)
    fake_redraw_tokens: bool = False    # 대략값 토큰을 model=fake로 기록(비용 화면 시험: MODEL_PRICES에 fake=… 를 넣는다)
    fake_redraw_delay_ms: int = 0       # 만드는 중 화면 시험용 지연
    fake_redraw_fail: str = ""          # blocked·timeout·rate_limit… 실패 안내 시험용
    max_usage_csv_rows: int = 50000     # 사용량 CSV 한 번에 내려받는 최대 줄 수
    llm_safety_threshold: str = "BLOCK_NONE"   # Gemini 안전 필터 수준. BLOCK_NONE(끔)·BLOCK_ONLY_HIGH·BLOCK_MEDIUM_AND_ABOVE… 비우면 공급자 기본
    reread_timeout_s: int = 90   # 다시 읽기는 상위 모델·큰 크롭이라 오래 걸린다(기본 읽기의 30초로는 자주 모자란다)
    recognition_engine: str = "fake"   # B5-2c: fake | real. real이면 보정·분할에 실제 구현을 쓴다(LLM_API_KEY 필요)
    segment_image_long_side: int = 1500  # 분할 호출에 보내는 이미지의 긴 변(px)
    # 로그인: auth_required가 꺼져 있으면 지금처럼 default_owner_id 한 명으로 동작한다(개발·테스트). 운영은 켠다.
    auth_required: bool = False
    session_ttl_days: int = 30           # 로그인 유지 기간(쓸수록 늘어난다)
    cookie_secure: bool = True           # 세션 쿠키에 Secure. http로 개발할 때만 끈다
    web_base_url: str = ""               # 메일 링크의 앞부분. 예: https://sheet-forge.example.com
    # 메일(Resend SMTP). smtp_host가 비어 있으면 보내지 않고 로그에 남긴다
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""                  # 예: sheet-forge <no-reply@도메인>. Resend에서 인증한 도메인이어야 한다

    @classmethod
    def from_env(cls, env=None) -> "Settings":
        if env is None:
            load_env_file()  # 저장소 루트의 .env (이미 설정된 환경 변수가 우선)
            env = os.environ
        d = cls()

        def num(name, default):
            v = env.get(f"SHEET_FORGE_{name}")
            return int(v) if v not in (None, "") else default

        def text(name, default):
            v = env.get(f"SHEET_FORGE_{name}")
            return v.strip() if v not in (None, "") else default

        def flag(name, default):
            v = env.get(f"SHEET_FORGE_{name}")
            return default if v in (None, "") else v.strip().lower() in ("1", "true", "yes", "on")

        origins = env.get("SHEET_FORGE_CORS_ORIGINS", "")
        return cls(max_problems=num("MAX_PROBLEMS", d.max_problems), max_figures=num("MAX_FIGURES", d.max_figures),
                   max_image_bytes=num("MAX_IMAGE_BYTES", d.max_image_bytes),
                   max_image_px=num("MAX_IMAGE_PX", d.max_image_px),
                   max_body_bytes=num("MAX_BODY_BYTES", d.max_body_bytes),
                   cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
                   database_url=text("DATABASE_URL", d.database_url),
                   database_url_ro=text("DATABASE_URL_RO", d.database_url_ro),
                   db_pool_size=num("DB_POOL_SIZE", d.db_pool_size),
                   db_connect_timeout_s=num("DB_CONNECT_TIMEOUT_S", d.db_connect_timeout_s),
                   minio_endpoint=text("MINIO_ENDPOINT", d.minio_endpoint),
                   minio_access_key=text("MINIO_ACCESS_KEY", d.minio_access_key),
                   minio_secret_key=text("MINIO_SECRET_KEY", d.minio_secret_key),
                   minio_bucket=text("MINIO_BUCKET", d.minio_bucket),
                   minio_secure=text("MINIO_SECURE", "").lower() in ("1", "true", "yes"),
                   storage_dir=text("STORAGE_DIR", d.storage_dir),
                   max_photo_bytes=num("MAX_PHOTO_BYTES", d.max_photo_bytes),
                   max_pages_per_exam=num("MAX_PAGES_PER_EXAM", d.max_pages_per_exam),
                   max_read_batch=num("MAX_READ_BATCH", d.max_read_batch),
                   trash_retention_days=num("TRASH_RETENTION_DAYS", d.trash_retention_days),
                   daily_read_limit=num("DAILY_READ_LIMIT", d.daily_read_limit),
                   default_owner_id=text("DEFAULT_OWNER_ID", d.default_owner_id),
                   llm_api_key=text("LLM_API_KEY", d.llm_api_key),
                   segment_model=text("SEGMENT_MODEL", d.segment_model),
                   read_model=text("READ_MODEL", d.read_model),
                   reread_model=text("REREAD_MODEL", d.reread_model),
                   llm_timeout_s=num("LLM_TIMEOUT_S", d.llm_timeout_s),
                   figure_model=text("FIGURE_MODEL", d.figure_model),
                   figure_timeout_s=num("FIGURE_TIMEOUT_S", d.figure_timeout_s),
                   daily_redraw_limit=num("DAILY_REDRAW_LIMIT", d.daily_redraw_limit),
                   model_prices=text("MODEL_PRICES", d.model_prices),
                   figure_engine=text("FIGURE_ENGINE", d.figure_engine).strip().lower(),
                   fake_redraw_mark=flag("FAKE_REDRAW_MARK", d.fake_redraw_mark),
                   fake_redraw_tokens=flag("FAKE_REDRAW_TOKENS", d.fake_redraw_tokens),
                   fake_redraw_delay_ms=num("FAKE_REDRAW_DELAY_MS", d.fake_redraw_delay_ms),
                   fake_redraw_fail=text("FAKE_REDRAW_FAIL", d.fake_redraw_fail).strip().lower(),
                   max_usage_csv_rows=num("MAX_USAGE_CSV_ROWS", d.max_usage_csv_rows),
                   llm_safety_threshold=text("LLM_SAFETY_THRESHOLD", d.llm_safety_threshold).strip().upper(),
                   reread_timeout_s=num("REREAD_TIMEOUT_S", d.reread_timeout_s),
                   recognition_engine=text("RECOGNITION_ENGINE", d.recognition_engine).strip().lower(),
                   segment_image_long_side=num("SEGMENT_IMAGE_LONG_SIDE", d.segment_image_long_side),
                   auth_required=flag("AUTH_REQUIRED", d.auth_required),
                   session_ttl_days=num("SESSION_TTL_DAYS", d.session_ttl_days),
                   cookie_secure=flag("COOKIE_SECURE", d.cookie_secure),
                   web_base_url=text("WEB_BASE_URL", d.web_base_url).rstrip("/"),
                   smtp_host=text("SMTP_HOST", d.smtp_host), smtp_port=num("SMTP_PORT", d.smtp_port),
                   smtp_user=text("SMTP_USER", d.smtp_user), smtp_password=text("SMTP_PASSWORD", d.smtp_password),
                   smtp_from=text("SMTP_FROM", d.smtp_from))
