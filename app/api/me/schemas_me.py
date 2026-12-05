"""내 정보·설정 응답 모델 (웹 REST API 설계 5.9)."""
from typing import Literal

from pydantic import BaseModel


class MeOut(BaseModel):
    id: str
    display_name: str
    email: str | None = None   # 로그인을 켠 경우에만 채운다
    role: Literal["teacher", "developer"] = "teacher"   # developer면 개발자 도구(호출 원장 등)를 쓸 수 있다


class SettingsOut(BaseModel):
    font_scale: Literal[100, 115, 130, 150]
    student_name_display: Literal["full", "alias", "masked"]
    original_photo_retention_days: Literal[0, 7, 30, 90]  # 0 = 계속 보관
    default_preset_id: str | None = None
    auto_next_after_confirm: bool
