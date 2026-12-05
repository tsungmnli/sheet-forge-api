"""하루의 기준은 한국 시간이다(선생님의 하루). 읽기·그림 복원 한도가 같이 쓴다."""
from datetime import timedelta, timezone

KST = timezone(timedelta(hours=9))


def kst_today(now):
    return now.astimezone(KST).date()
