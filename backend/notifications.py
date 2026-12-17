"""미해결 건 이메일 API 호출. 환경변수가 없으면 발송하지 않고 상태를 기록한다."""
import asyncio
import os
import time
from datetime import datetime, timezone
import httpx

async def _post(url, token, payload, timeout=5.0):
    async with httpx.AsyncClient(trust_env=False, timeout=None) as client:
        response = await asyncio.wait_for(client.post(url, headers={"Authorization": f"Bearer {token}"}, json=payload), timeout)
        response.raise_for_status()
        return response.status_code

def send(case_id, reason, link):
    started = datetime.now(timezone.utc).isoformat()
    before = time.monotonic()
    url, token = os.getenv("EMAIL_API_URL"), os.getenv("EMAIL_API_KEY")
    recipient, sender = os.getenv("PROMOTION_EMAIL_TO"), os.getenv("PROMOTION_EMAIL_FROM")
    if not all((url, token, recipient, sender)):
        return {"status":"설정 안 됨", "started_at":started, "elapsed_seconds":round(time.monotonic()-before,3)}
    payload = {"from":sender, "to":[recipient], "subject":f"[NSP] 미해결 · {case_id}",
               "text":f"오류 ID: {case_id}\n발생 시각: {started}\n사유: {reason}\n작업 이력: {link}"}
    try:
        code = asyncio.run(_post(url, token, payload))
        status = "API 접수"
    except (TimeoutError, httpx.TimeoutException):
        code, status = None, "확인 불가"
    except httpx.HTTPError:
        code, status = None, "발송 실패"
    return {"status":status,"http_status":code,"started_at":started,"elapsed_seconds":round(time.monotonic()-before,3)}
