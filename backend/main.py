from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend import auth, report, service

@asynccontextmanager
async def lifespan(app: FastAPI):
    service.seed()
    seller_ids = set()
    if auth.auth_required():
        with service.connect() as db:
            seller_ids = {row["id"] for row in db.execute("SELECT id FROM sellers")}
    app.state.login = auth.LoginService.from_environment(seller_ids)
    yield

app = FastAPI(title="NSP 프로모션 데모 API", lifespan=lifespan)
app.include_router(auth.router)
business = APIRouter(dependencies=[Depends(auth.current_account)])


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    if request.url.path == "/auth/login":
        return JSONResponse({"detail": "아이디와 비밀번호 입력을 확인하세요."},
                            status_code=422, headers=auth.NO_STORE)
    if request.url.path == "/auth/register":
        return JSONResponse({"detail": "아이디는 3~32자, 비밀번호는 15~128자로 입력하세요."},
                            status_code=422, headers=auth.NO_STORE)
    return await request_validation_exception_handler(request, error)

@app.get("/health")
def health():
    return {"status":"ok", "storage":"local sqlite", "mode":"demo"}

@business.get("/sellers")
def sellers(account: auth.CurrentAccount):
    with service.connect() as db:
        if account is not None and account.role == "seller":
            return [dict(row) for row in db.execute("SELECT id,name FROM sellers WHERE id=?", (account.seller_id,))]
        rows = [dict(row) for row in db.execute("SELECT id,name FROM sellers ORDER BY id")]
        if auth.is_viewer(account):
            return [row for row in rows if row["id"] in service.DEMO_SELLER_IDS]
        return rows

@business.get("/sellers/{seller_id}", dependencies=[Depends(auth.require_seller)])
def seller_dashboard(seller_id: str, account: auth.CurrentAccount = None):
    try:
        with service.connect() as db:
            return service.dashboard(db, seller_id, viewer=auth.is_viewer(account))
    except KeyError:
        raise HTTPException(404, "셀러를 찾을 수 없습니다.")

@business.get("/logs/{seller_id}", dependencies=[Depends(auth.require_operator), Depends(auth.require_seller)])
def logs(seller_id: str):
    return seller_dashboard(seller_id)["logs"]

@business.get("/sellers/{seller_id}/validation-runs", dependencies=[Depends(auth.require_seller)])
def seller_validation_runs(seller_id: str, account: auth.CurrentAccount = None):
    try:
        with service.connect() as db:
            service.read_seller(db, seller_id)
            rows = [dict(row) for row in db.execute(
                """SELECT r.id, r.started_at, r.finished_at, v.status, v.error
                   FROM validation_runs r JOIN validation_run_results v ON v.run_id=r.id
                   WHERE v.seller_id=? ORDER BY r.id DESC""", (seller_id,))]
            if auth.is_viewer(account):
                for row in rows:
                    row.pop("error")
            return rows
    except KeyError:
        raise HTTPException(404, "셀러를 찾을 수 없습니다.")

@business.post("/validate/{seller_id}", dependencies=[Depends(auth.require_operator), Depends(auth.require_seller)])
def validate(seller_id: str):
    try:
        return service.validate(seller_id)
    except KeyError:
        raise HTTPException(404, "셀러를 찾을 수 없습니다.")

@business.get("/validation-runs", dependencies=[Depends(auth.require_admin)])
def validation_runs():
    with service.connect() as db:
        return [dict(row) for row in db.execute(
            "SELECT * FROM validation_runs ORDER BY id DESC LIMIT 50")]

@business.get("/validation-runs/{run_id}", dependencies=[Depends(auth.require_admin)])
def validation_run(run_id: int):
    try:
        return service.get_validation_run(run_id)
    except KeyError:
        raise HTTPException(404, "검증 실행 이력을 찾을 수 없습니다.")

@business.get("/reports/{seller_id}", dependencies=[Depends(auth.require_admin)])
def get_report(seller_id: str):
    data = seller_dashboard(seller_id)
    cases = [case for case in data["cases"] if case["status"] == "담당자 검토"]
    if not cases:
        raise HTTPException(404, "담당자 검토 건이 없습니다.")
    result = report.build_report(seller_id, cases)
    with service.connect() as db:
        service.log(db,seller_id,"AI","오류 요약",result["call"]["result"],result["call"])
    return result

class DemoMode(BaseModel):
    mode: Literal["normal", "fail", "lookup_timeout", "benefit_timeout", "apply_timeout", "apply_timeout_after_write", "apply_and_recheck_timeout"]

class ReviewDecision(BaseModel):
    decision: Literal["승인", "거절"]
    reviewer: str
    note: str

@business.post("/cases/{seller_id}/{kind}/review", dependencies=[Depends(auth.require_admin)])
def review_case(seller_id: str, kind: str, data: ReviewDecision):
    try:
        return service.review_case(seller_id, kind, data.decision, data.reviewer, data.note)
    except KeyError:
        raise HTTPException(404, "셀러 또는 검토 항목을 찾을 수 없습니다.")
    except ValueError as error:
        raise HTTPException(422, str(error))
    except RuntimeError as error:
        raise HTTPException(409, str(error))

@business.post("/demo/{seller_id}/mode", dependencies=[Depends(auth.require_admin)])
def set_demo_mode(seller_id: str, data: DemoMode):
    with service.connect() as db:
        if db.execute("UPDATE sellers SET mock_mode=? WHERE id=?", (data.mode, seller_id)).rowcount == 0:
            raise HTTPException(404, "셀러를 찾을 수 없습니다.")
    return {"seller_id":seller_id, "mode":data.mode}

@business.post("/reset", dependencies=[Depends(auth.require_admin)])
def reset():
    service.seed(reset=True)
    return {"status":"초기화 완료"}

@business.post("/demo/{seller_id}/reset", dependencies=[Depends(auth.require_admin)])
def reset_demo_seller(seller_id: str):
    try:
        service.reset_seller(seller_id)
    except KeyError:
        raise HTTPException(404, "초기화할 시연 셀러를 찾을 수 없습니다.")
    return {"seller_id": seller_id, "status": "초기화 완료"}


app.include_router(business)
