"""담당자 요약. LLM이 응답하지 않아도 기본 보고서를 반환한다."""
import asyncio
import os
import time
from datetime import datetime, timezone
import httpx

async def _request(key, model, seller_id, cases):
    async with httpx.AsyncClient(timeout=None, trust_env=False) as client:
        async def send():
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={"model":model,"temperature":0,"messages":[
                    {"role":"system","content":"가상 프로모션 오류의 담당자 보고서를 한국어 3문장 이내로 작성하세요. 제공된 사실만 사용하고 추가 지급을 결정하지 마세요."},
                    {"role":"user","content":f"가상 셀러 {seller_id}, 오류 및 상태 {cases}"}]})
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
        return await asyncio.wait_for(send(), timeout=20)

def build_report(seller_id, cases):
    fallback = f"{seller_id}의 프로모션 오류가 담당자 검토 상태입니다. 처리 이력과 혜택 등록 내역을 확인해 주세요."
    key = os.getenv("OPENAI_API_KEY")
    start = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    source, text, timed_out, outcome = "기본 문구", fallback, False, "키 미설정"
    if key:
        try:
            result = asyncio.run(_request(key,os.getenv("OPENAI_MODEL","gpt-4o-mini"),seller_id,cases))
            if not isinstance(result,str) or not result.strip():
                raise ValueError("빈 응답")
            text, source, outcome = result.strip(), "OpenAI", "완료"
        except (TimeoutError,httpx.TimeoutException):
            timed_out, outcome = True, "시간 초과"
        except (httpx.HTTPError,KeyError,IndexError,ValueError,TypeError):
            outcome = "호출 실패"
    return {"text":text,"source":source,"call":{"started_at":start,"elapsed_seconds":round(time.monotonic()-t0,3),"timed_out":timed_out,"result":outcome,"next_action":"기본 문구 사용" if source=="기본 문구" else "보고서 표시"}}
