"""NSP 데모의 규칙 검증 및 모의 복구. 실제 기업 데이터는 사용하지 않습니다."""
import json
import os
import asyncio
import time
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from backend import agents, notifications
from backend.storage import connect as db_connect

DB_PATH = os.getenv("NSP_DB_PATH", str(Path(__file__).resolve().parent.parent / "data" / "nsp.db"))
NOW = datetime(2026, 8, 25, 11, 0)
START, END = date(2026, 8, 1), date(2026, 8, 31)
DAYS = {"logistics": 30, "saver": 60}
NAMES = {"logistics": "물류비", "saver": "세이버팩"}
DEMO_SELLERS = [
    ("SELLER_001", "정상 셀러", 0, "normal", 10),
    ("SELLER_002", "물류비 누락", 0, "normal", 10),
    ("SELLER_003", "복구 실패", 0, "fail", 10),
    ("SELLER_004", "미션 진행 중", 0, "normal", 8),
    ("SELLER_005", "기존 이용 셀러", 1, "normal", 10),
    ("SELLER_006", "전체 혜택 누락", 0, "normal", 10),
]
DEMO_SELLER_IDS = frozenset(seller[0] for seller in DEMO_SELLERS)


def connect():
    return db_connect(DB_PATH)


def setup():
    with connect() as db:
        had_coverage = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_benefits'").fetchone()
        db.executescript("""
        CREATE TABLE IF NOT EXISTS sellers(id TEXT PRIMARY KEY, name TEXT NOT NULL,
          previous_stow INTEGER NOT NULL, mock_mode TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS viewer_accounts(username TEXT PRIMARY KEY,
          password_salt TEXT NOT NULL, password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS items(seller_id TEXT NOT NULL, vi TEXT NOT NULL,
          name TEXT NOT NULL, itr TEXT, stow TEXT, PRIMARY KEY(seller_id,vi),
          FOREIGN KEY(seller_id) REFERENCES sellers(id));
        CREATE TABLE IF NOT EXISTS promotions(
          id TEXT PRIMARY KEY, name TEXT NOT NULL, starts TEXT NOT NULL, ends TEXT NOT NULL,
          target_vi_count INTEGER NOT NULL CHECK (target_vi_count > 0),
          logistics_days INTEGER NOT NULL CHECK (logistics_days > 0),
          saver_days INTEGER NOT NULL CHECK (saver_days > 0),
          wait_minutes INTEGER NOT NULL CHECK (wait_minutes >= 0));
        CREATE TABLE IF NOT EXISTS inbound_records(
          seller_id TEXT NOT NULL, vi TEXT NOT NULL, itr TEXT NOT NULL, stow TEXT,
          quantity INTEGER NOT NULL CHECK (quantity > 0),
          PRIMARY KEY(seller_id, vi, itr),
          FOREIGN KEY(seller_id,vi) REFERENCES items(seller_id,vi));
        CREATE TABLE IF NOT EXISTS benefits(seller_id TEXT NOT NULL, type TEXT NOT NULL,
          starts TEXT NOT NULL, ends TEXT NOT NULL, scope TEXT NOT NULL,
          PRIMARY KEY(seller_id,type), FOREIGN KEY(seller_id) REFERENCES sellers(id));
        CREATE TABLE IF NOT EXISTS cases(seller_id TEXT NOT NULL, type TEXT NOT NULL,
          status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
          reason TEXT NOT NULL, PRIMARY KEY(seller_id,type));
        CREATE TABLE IF NOT EXISTS incidents(
          seller_id TEXT NOT NULL, type TEXT NOT NULL, episode INTEGER NOT NULL,
          opened_at TEXT NOT NULL, PRIMARY KEY(seller_id,type));
        CREATE TABLE IF NOT EXISTS item_benefits(
          seller_id TEXT NOT NULL, vi TEXT NOT NULL, type TEXT NOT NULL,
          PRIMARY KEY(seller_id,vi,type));
        CREATE TABLE IF NOT EXISTS notifications(
          seller_id TEXT NOT NULL, type TEXT NOT NULL, case_id TEXT NOT NULL,
          status TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL,
          PRIMARY KEY(seller_id,type));
        CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT,
          seller_id TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
          result TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS validation_runs(
          id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
          finished_at TEXT, status TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS validation_run_results(
          run_id INTEGER NOT NULL, seller_id TEXT NOT NULL, status TEXT NOT NULL,
          error TEXT, PRIMARY KEY(run_id,seller_id),
          FOREIGN KEY(run_id) REFERENCES validation_runs(id));
        """)
        db.execute("INSERT OR IGNORE INTO promotions VALUES (?,?,?,?,?,?,?,?)",
                   ("NSP_202608", "2026년 8월 NSP", START.isoformat(), END.isoformat(), 10,
                    DAYS["logistics"], DAYS["saver"], 30))
        if not had_coverage:
            db.execute("INSERT OR IGNORE INTO item_benefits SELECT b.seller_id,i.vi,b.type FROM benefits b JOIN items i ON i.seller_id=b.seller_id WHERE b.scope='ALL'")


def log(db, seller, actor, action, result, details):
    db.execute("INSERT INTO logs(seller_id,actor,action,result,details,created_at) VALUES(?,?,?,?,?,?)",
               (seller, actor, action, result, json.dumps(details, ensure_ascii=False), datetime.now().isoformat(timespec="seconds")))


def seed_seller(db, seller):
    sid, name, previous, mode, count = seller
    db.execute("INSERT INTO sellers VALUES (?,?,?,?)", (sid, name, previous, mode))
    for n in range(1, 13):
        db.execute("INSERT INTO items VALUES (?,?,?,?,?)", (sid, f"VI_{n:03}", f"가상 상품 {n}", "2026-08-24T10:00:00" if n <= 10 else None, "2026-08-25T10:00:00" if n <= count else None))
    if sid in ("SELLER_001", "SELLER_002", "SELLER_003"):
        types = DAYS if sid == "SELLER_001" else ["saver"]
        for kind in types:
            db.execute("INSERT INTO benefits VALUES (?,?,?,?,?)", (sid, kind, "2026-08-25", (date(2026,8,25)+timedelta(days=DAYS[kind]-1)).isoformat(), "ALL"))
            db.execute("INSERT INTO item_benefits SELECT seller_id,vi,? FROM items WHERE seller_id=?", (kind,sid))


def seed(reset=False):
    setup()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if reset:
            for table in ("validation_run_results", "validation_runs", "notifications", "logs", "incidents",
                          "cases", "item_benefits", "benefits", "inbound_records", "items", "sellers"):
                db.execute(f"DELETE FROM {table}")
        if db.execute("SELECT COUNT(*) FROM sellers").fetchone()[0]:
            return
        for seller in DEMO_SELLERS:
            seed_seller(db, seller)


def reset_seller(seller_id):
    """선택한 시연 셀러와 이력만 최초 시연 상태로 되돌린다."""
    initial = next((seller for seller in DEMO_SELLERS if seller[0] == seller_id), None)
    if initial is None:
        raise KeyError(seller_id)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        read_seller(db, seller_id)
        for table in ("notifications", "logs", "incidents", "cases", "item_benefits", "benefits", "inbound_records", "items"):
            db.execute(f"DELETE FROM {table} WHERE seller_id=?", (seller_id,))
        db.execute("DELETE FROM sellers WHERE id=?", (seller_id,))
        seed_seller(db, initial)


def read_seller(db, seller_id):
    row = db.execute("SELECT * FROM sellers WHERE id=?", (seller_id,)).fetchone()
    if row is None:
        raise KeyError(seller_id)
    return dict(row)


def validate_all():
    """셀러별 실패를 격리하고 각 실행 결과를 별도로 기록한다."""
    with connect() as db:
        seller_ids = [row[0] for row in db.execute("SELECT id FROM sellers ORDER BY id")]
        run_id = db.execute(
            "INSERT INTO validation_runs(started_at,status) VALUES (?,?)",
            (datetime.now().isoformat(timespec="seconds"), "진행 중"),
        ).lastrowid
    failed = False
    for seller_id in seller_ids:
        try:
            status = validate(seller_id)["status"]
            error = None
        except Exception as exc:
            failed = True
            status = "실행 실패"
            # 상세 예외는 서버 로그에서 확인하고 DB에는 유형만 보관한다.
            error = type(exc).__name__
            import logging
            logging.exception("Validation failed for seller %s", seller_id)
        with connect() as db:
            db.execute("INSERT INTO validation_run_results VALUES (?,?,?,?)",
                       (run_id, seller_id, status, error))
    with connect() as db:
        db.execute("UPDATE validation_runs SET finished_at=?,status=? WHERE id=?",
                   (datetime.now().isoformat(timespec="seconds"), "일부 실패" if failed else "완료", run_id))
    return get_validation_run(run_id)


def get_validation_run(run_id):
    with connect() as db:
        row = db.execute("SELECT * FROM validation_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return {**dict(row), "results": [dict(result) for result in db.execute(
            "SELECT seller_id,status,error FROM validation_run_results WHERE run_id=? ORDER BY seller_id", (run_id,))]}


def promotion(db):
    """This demo uses one August campaign across all sellers."""
    return dict(db.execute("SELECT * FROM promotions WHERE id=?", ("NSP_202608",)).fetchone())


def policy_time(value):
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone(timedelta(hours=9))).replace(tzinfo=None)
    return parsed


def record_inbound(seller_id, vi, itr, stow=None, quantity=1):
    """Append a receipt, or complete a pending receipt, without replacing prior ITRs."""
    requested = policy_time(itr)
    completed = policy_time(stow) if stow else None
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise ValueError("수량은 1 이상의 정수여야 합니다.")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        policy = promotion(db)
        if not date.fromisoformat(policy["starts"]) <= requested.date() <= date.fromisoformat(policy["ends"]) or requested > NOW:
            raise ValueError("입고 요청은 행사 시작부터 시연 기준 시각까지 가능합니다.")
        if completed and not requested <= completed <= NOW:
            raise ValueError("적치 시각은 요청 시각 이후부터 시연 기준 시각까지 가능합니다.")
        item = db.execute("SELECT * FROM items WHERE seller_id=? AND vi=?", (seller_id, vi)).fetchone()
        if not item:
            raise KeyError(vi)
        stamp = requested.isoformat()
        finish = completed.isoformat() if completed else None
        # The original receipt in existing databases stays in items. New receipts
        # use a separate key so that receiving more of one VI does not inflate progress.
        original = item["itr"] and policy_time(item["itr"]) == requested
        prior = item if original else db.execute(
            "SELECT * FROM inbound_records WHERE seller_id=? AND vi=? AND itr=?",
            (seller_id, vi, stamp)).fetchone()
        if prior:
            if prior["stow"] or not finish or quantity != (1 if original else prior["quantity"]):
                raise RuntimeError("이미 등록된 입고입니다. 같은 수량으로 미완료 건의 적치만 완료할 수 있습니다.")
            if original:
                db.execute("UPDATE items SET stow=? WHERE seller_id=? AND vi=?", (finish, seller_id, vi))
            else:
                db.execute("UPDATE inbound_records SET stow=? WHERE seller_id=? AND vi=? AND itr=?",
                           (finish, seller_id, vi, stamp))
        else:
            db.execute("INSERT INTO inbound_records VALUES (?,?,?,?,?)", (seller_id, vi, stamp, finish, quantity))
        log(db, seller_id, "입고 관리", "적치 완료" if finish else "입고 요청", "완료",
            {"vi": vi, "itr": stamp, "quantity": quantity, "before": None, "after": finish})
        return dashboard(db, seller_id)


def eligibility(db, seller_id):
    seller = read_seller(db, seller_id)
    policy = promotion(db)
    start = date.fromisoformat(policy["starts"])
    end = date.fromisoformat(policy["ends"])
    target = policy["target_vi_count"]
    items = [dict(x) for x in db.execute("SELECT * FROM items WHERE seller_id=? ORDER BY vi", (seller_id,))]
    records = [{**x, "quantity": 1} for x in items if x["itr"] or x["stow"]]
    records.extend(dict(x) for x in db.execute(
        """SELECT r.*,i.name FROM inbound_records r JOIN items i
           ON i.seller_id=r.seller_id AND i.vi=r.vi WHERE r.seller_id=?""", (seller_id,)))
    records.sort(key=lambda r: (r["itr"] or "", r["vi"]))
    latest, valid, requests, stows, issues = {}, {}, set(), [], []
    for record in records:
        vi = record["vi"]
        latest[vi] = record
        try:
            itr = policy_time(record["itr"])
            stow = policy_time(record["stow"]) if record["stow"] else None
        except (TypeError, ValueError, OverflowError):
            issues.append(f"{vi} 입고 시각 누락 또는 형식 오류")
            continue
        if stow and stow < itr:
            issues.append(f"{vi} 적치 시각이 입고 요청보다 빠름")
            continue
        if stow and stow <= NOW:
            stows.append(stow)
        if start <= itr.date() <= end and itr <= NOW:
            requests.add(vi)
            if stow and stow.date() <= end and stow <= NOW:
                valid[vi] = min(valid.get(vi, stow), stow)
    first = min(stows).date() if stows else None
    if first and first < start and not seller["previous_stow"]:
        issues.append("신규 셀러의 행사 전 적치 기록 확인 필요")
    if seller["previous_stow"] not in (0, 1) or not items:
        issues.append("기존 입고 이력 또는 전체 상품 정보 확인 필요")
    for item in items:
        item["counted"] = item["vi"] in valid
        if item["vi"] in latest:
            item.update(latest[item["vi"]])
    achieved = sorted(valid.values())[target - 1] if len(valid) >= target else None
    completed = bool(achieved and not seller["previous_stow"] and not issues)
    expected = {}
    if completed:
        for kind in DAYS:
            duration = policy[f"{kind}_days"]
            expected[kind] = {"starts": achieved.date().isoformat(),
                              "ends": (achieved.date() + timedelta(days=duration - 1)).isoformat(),
                              "scope": "ALL"}
    return {"seller": seller, "items": items, "promotion": policy, "inbound_records": records,
            "data_issues": issues, "first_stow_date": first.isoformat() if first else None,
            "itr_count": len(requests), "pending_count": len(requests - valid.keys()),
            "stowed_count": len(valid), "remaining": max(0, target - len(valid)),
            "progress": min(100, len(valid) * 100 // target), "eligible": completed,
            "achieved_at": achieved.isoformat() if achieved else None,
            "waiting": completed and NOW < achieved + timedelta(minutes=policy["wait_minutes"]),
            "expected": expected}


def error_id(db, sid, kind):
    row = db.execute("SELECT episode FROM incidents WHERE seller_id=? AND type=?", (sid, kind)).fetchone()
    suffix = f"-{row['episode']}" if row and row["episode"] > 1 else ""
    return f"ERR-{sid}-{kind}{suffix}"


def dashboard(db, seller_id, *, viewer=False):
    data = eligibility(db, seller_id)
    benefits = {r["type"]: dict(r) for r in db.execute("SELECT * FROM benefits WHERE seller_id=?", (seller_id,))}
    for value in benefits.values():
        try:
            start = max(date.fromisoformat(value["starts"]), NOW.date())
            value["remaining_days"] = max(0, (date.fromisoformat(value["ends"]) - start).days + 1)
        except ValueError:
            value["remaining_days"] = None
    coverage = [dict(r) for r in db.execute("SELECT * FROM item_benefits WHERE seller_id=? ORDER BY type,vi", (seller_id,))]
    end = data["promotion"]["ends"]
    metrics = {"benefits": benefits, "item_benefits": coverage, "demo_now": NOW.isoformat(),
               "promotion_end": end, "d_day": (date.fromisoformat(end) - NOW.date()).days}
    if viewer:
        cases = [dict(row) for row in db.execute(
            "SELECT type,status FROM cases WHERE seller_id=? ORDER BY type", (seller_id,))]
        summary = {key: data[key] for key in ("stowed_count", "remaining", "progress")}
        items = [{key: item[key] for key in ("vi", "name", "itr", "stow", "counted")} for item in data["items"]]
        seller = {key: data["seller"][key] for key in ("id", "name", "previous_stow")}
        return {**summary, **metrics, "items": items, "seller": seller,
                "cases": cases, "logs": [], "notifications": []}
    cases = [dict(r) for r in db.execute(
        """SELECT c.*, i.opened_at FROM cases c LEFT JOIN incidents i
           ON c.seller_id=i.seller_id AND c.type=i.type WHERE c.seller_id=? ORDER BY c.type""", (seller_id,))]
    for case in cases:
        case["error_id"] = error_id(db, seller_id, case["type"])
    logs = [dict(r) for r in db.execute("SELECT * FROM logs WHERE seller_id=? ORDER BY id DESC", (seller_id,))]
    alerts = [dict(r) for r in db.execute("SELECT * FROM notifications WHERE seller_id=? ORDER BY type", (seller_id,))]
    return {**data, **metrics, "cases": cases, "logs": logs, "notifications": alerts}


def mock_call(db, seller_id, call_type, mode, kind=None):
    """5초 제한 Mock API. 지연 시뮬레이션은 모의 함수에서만 적용."""
    timeout = float(os.getenv("MOCK_TIMEOUT_SECONDS", "5"))
    started_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    begin = time.monotonic()
    delay_modes = {
        "lookup_timeout": {"입고 조회"},
        "benefit_timeout": {"혜택 조회"},
        "apply_timeout": {"혜택 재적용"},
        "apply_timeout_after_write": {"혜택 재적용"},
        "apply_and_recheck_timeout": {"혜택 재적용", "재검증 조회"},
    }
    async def operation():
        if call_type in delay_modes.get(mode, set()):
            await asyncio.sleep(timeout + 0.1)
    timed_out = False
    try:
        asyncio.run(asyncio.wait_for(operation(), timeout=timeout))
    except TimeoutError:
        timed_out = True
    details = {
        "started_at": started_at, "elapsed_seconds":round(time.monotonic()-begin, 3),
        "timed_out": timed_out, "next_action":"재검증 조회" if timed_out and call_type=="혜택 재적용" else ("검토 요청" if timed_out else "계속")}
    if kind:
        details.update(type=kind, error_id=error_id(db, seller_id, kind))
    log(db, seller_id, "Mock API", call_type, "시간 초과" if timed_out else "완료", details)
    return not timed_out


def queue_unresolved(db, seller_id, kind, reason):
    db.execute("INSERT INTO cases VALUES (?,?,?,?,?) ON CONFLICT(seller_id,type) DO UPDATE SET status=excluded.status,reason=excluded.reason",
               (seller_id,kind,"담당자 검토",0,reason))


def review_case(seller_id, kind, decision, reviewer, note):
    """담당자의 판단을 기록한다. 혜택 자체는 변경하지 않는다."""
    reviewer, note = reviewer.strip(), note.strip()
    if decision not in ("승인", "거절") or not reviewer or not note:
        raise ValueError("판단, 담당자와 처리 사유를 입력해야 합니다.")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        read_seller(db, seller_id)
        case = db.execute("SELECT * FROM cases WHERE seller_id=? AND type=?", (seller_id, kind)).fetchone()
        if case is None:
            raise KeyError(kind)
        if case["status"] != "담당자 검토":
            raise RuntimeError("이미 처리되었거나 담당자 검토 상태가 아닙니다.")
        status = "담당자 " + decision
        db.execute("UPDATE cases SET status=? WHERE seller_id=? AND type=?", (status, seller_id, kind))
        log(db, seller_id, "담당자", "검토 판단", status,
            {"type": kind, "reviewer": reviewer, "note": note, "original_reason": case["reason"]})
        return dict(db.execute("SELECT * FROM cases WHERE seller_id=? AND type=?", (seller_id, kind)).fetchone())


def dispatch_unresolved(seller_id):
    # 발송 예약을 먼저 커밋하므로 동일 건 재검사 시 중복 발송을 시도하지 않는다.
    with connect() as db:
        rows = list(db.execute("SELECT * FROM cases WHERE seller_id=? AND status='담당자 검토'", (seller_id,)))
        claimed = []
        for row in rows:
            case_id = f"ERR-{seller_id}-{row['type']}"
            cursor = db.execute("INSERT OR IGNORE INTO notifications VALUES (?,?,?,?,?,?)",
                (seller_id,row["type"],case_id,"발송 준비","{}",datetime.now().isoformat(timespec="seconds")))
            if cursor.rowcount:
                claimed.append((dict(row),case_id))
    for case, case_id in claimed:
        base = os.getenv("DASHBOARD_BASE_URL", "http://localhost:8501")
        link = f"{base}/?seller_id={seller_id}"
        result = notifications.send(case_id, case["reason"], link)
        with connect() as db:
            db.execute("UPDATE notifications SET status=?,details=? WHERE seller_id=? AND type=?",
                       (result["status"],json.dumps(result,ensure_ascii=False),seller_id,case["type"]))
            log(db,seller_id,"알림","미해결 이메일 발송",result["status"],{"case_id":case_id,**result})

# 각 노드는 공유 상태를 전달받는다. 자격과 금액 관련 판단은 규칙으로 처리한다.
def validate(seller_id):
    from typing import TypedDict, Any
    from langgraph.graph import StateGraph, START as GRAPH_START, END as GRAPH_END

    class State(TypedDict, total=False):
        db: Any
        seller_id: str
        info: dict
        actual: dict
        missing: list
        status: str

    def eligibility_node(state):
        db, sid = state["db"], state["seller_id"]
        mode = read_seller(db, sid)["mock_mode"]
        if not mock_call(db, sid, "입고 조회", mode):
            queue_unresolved(db,sid,"inbound","입고 조회 시간 초과")
            return {"status":"담당자 검토"}
        info = eligibility(db, sid)
        log(db, sid, "자격 검증", "미션 확인", "충족" if info["eligible"] else "미충족",
            {"count": info["stowed_count"], "previous_stow": info["seller"]["previous_stow"]})
        status = "계속"
        if not info["eligible"]:
            status = "미션 미충족 또는 참여 대상 제외"
        elif info["waiting"]:
            status = "반영 대기"
            log(db, sid, "오류 탐지", "대기 시간 확인", status, {})
        return {"info": info, "status": status}

    def detection_node(state):
        db, sid, info = state["db"], state["seller_id"], state["info"]
        if not mock_call(db, sid, "혜택 조회", info["seller"]["mock_mode"]):
            queue_unresolved(db,sid,"benefit_lookup","혜택 조회 시간 초과")
            return {"status":"담당자 검토", "missing":[]}
        actual = {r["type"]: dict(r) for r in db.execute("SELECT * FROM benefits WHERE seller_id=?", (sid,))}
        item_ids = {item["vi"] for item in info["items"]}
        mismatches = []
        for k in DAYS:
            covered = {r["vi"] for r in db.execute("SELECT vi FROM item_benefits WHERE seller_id=? AND type=?", (sid,k))}
            if k in actual and (any(actual[k][f] != info["expected"][k][f] for f in ("starts", "ends", "scope")) or covered != item_ids):
                mismatches.append(k)
        if mismatches:
            for kind in mismatches:
                db.execute("INSERT INTO cases VALUES (?,?,?,?,?) ON CONFLICT(seller_id,type) DO UPDATE SET status=excluded.status,reason=excluded.reason",
                           (sid,kind,"담당자 검토",0,"기간 또는 상품 적용 범위 불일치"))
            log(db,sid,"오류 탐지","등록 내역 대조","담당자 검토",{"mismatched":mismatches})
            return {"status":"담당자 검토", "missing":[]}
        missing = [k for k in DAYS if k not in actual]
        log(db,sid,"오류 탐지","등록 내역 대조","누락 발견" if missing else "정상",{"missing":missing})
        return {"actual":actual, "missing":missing, "status":"복구 필요" if missing else "정상 적용"}

    def recovery_node(state):
        db, sid, info = state["db"], state["seller_id"], state["info"]
        for kind in state["missing"]:
            case = db.execute("SELECT * FROM cases WHERE seller_id=? AND type=?", (sid,kind)).fetchone()
            if case and case["attempts"] >= 1:
                db.execute("UPDATE cases SET status='담당자 검토' WHERE seller_id=? AND type=?", (sid, kind))
                log(db,sid,"자동 복구","재시도 제한","담당자 검토",{"type":kind})
                continue
            db.execute("INSERT INTO cases VALUES (?,?,?,?,?) ON CONFLICT(seller_id,type) DO UPDATE SET attempts=1,status=excluded.status,reason=excluded.reason",
                       (sid,kind,"복구 진행 중",1,"혜택 누락"))
            expected = info["expected"][kind]
            mode = info["seller"]["mock_mode"]
            if mode == "apply_timeout_after_write":
                db.execute("INSERT OR IGNORE INTO benefits VALUES (?,?,?,?,?)",
                           (sid,kind,expected["starts"],expected["ends"],expected["scope"]))
            applied = mock_call(db, sid, "혜택 재적용", mode)
            if applied and mode != "fail":
                db.execute("INSERT OR IGNORE INTO benefits VALUES (?,?,?,?,?)",
                           (sid,kind,expected["starts"],expected["ends"],expected["scope"]))
            if db.execute("SELECT 1 FROM benefits WHERE seller_id=? AND type=?", (sid,kind)).fetchone():
                db.execute("INSERT OR IGNORE INTO item_benefits SELECT seller_id,vi,? FROM items WHERE seller_id=?", (kind,sid))
            log(db,sid,"자동 복구","혜택 재등록","시도",{"type":kind,"before":None,"expected":expected})
        return {}

    def recheck_node(state):
        db, sid, info = state["db"], state["seller_id"], state["info"]
        for kind in state["missing"]:
            case = db.execute("SELECT * FROM cases WHERE seller_id=? AND type=?", (sid,kind)).fetchone()
            if case and case["status"] == "담당자 검토":
                continue
            expected = info["expected"][kind]
            queried = mock_call(db, sid, "재검증 조회", info["seller"]["mock_mode"])
            fresh = db.execute("SELECT * FROM benefits WHERE seller_id=? AND type=?", (sid,kind)).fetchone() if queried else None
            covered = {r["vi"] for r in db.execute("SELECT vi FROM item_benefits WHERE seller_id=? AND type=?", (sid,kind))} if queried else set()
            success = bool(fresh) and all(fresh[f] == expected[f] for f in ("starts","ends","scope")) and covered == {item["vi"] for item in info["items"]}
            db.execute("UPDATE cases SET status=?,reason=? WHERE seller_id=? AND type=?",
                       ("복구 완료" if success else "담당자 검토", "재검증 성공" if success else "등록 후 재검증 실패", sid, kind))
            log(db,sid,"오류 탐지","DB 재조회 및 재검증","성공" if success else "실패",{"type":kind,"after":dict(fresh) if fresh else None})
        unresolved = db.execute("SELECT COUNT(*) FROM cases WHERE seller_id=? AND status='담당자 검토'", (sid,)).fetchone()[0]
        return {"status": "담당자 검토" if unresolved else "복구 완료"}

    graph = StateGraph(State)
    graph.add_node("eligibility", eligibility_node)
    graph.add_node("detection", detection_node)
    graph.add_node("recovery", recovery_node)
    graph.add_node("recheck", recheck_node)
    graph.add_edge(GRAPH_START, "eligibility")
    graph.add_conditional_edges("eligibility", lambda s: "detection" if s["status"] == "계속" else GRAPH_END)
    graph.add_conditional_edges("detection", lambda s: "recovery" if s["status"] == "복구 필요" else GRAPH_END)
    graph.add_edge("recovery", "recheck")
    graph.add_edge("recheck", GRAPH_END)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        state = graph.compile().invoke({"db":db, "seller_id":seller_id})
        status = state["status"]
    dispatch_unresolved(seller_id)
    with connect() as db:
        return {"status":status, "dashboard":dashboard(db,seller_id)}
