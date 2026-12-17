"""Shared read-only seller and operator views."""

from datetime import date
from html import escape

import streamlit as st


BENEFITS = {"logistics": "물류비", "saver": "세이버팩"}
CASE_NAMES = {**BENEFITS, "inbound": "입고 이력", "benefit_lookup": "혜택 조회"}


def table(rows):
    st.dataframe(rows, hide_index=True, width="stretch")


def timestamp(value):
    return value.replace("T", " ") if value else "—"


def item_rows(data):
    coverage = {(row["vi"], row["type"]) for row in data["item_benefits"]}
    return [
        {"상품 ID": item["vi"], "상품명": item["name"],
         "미션 집계": ("포함" if item["counted"] else "미포함") if "counted" in item else "—",
         "ITR 요청": timestamp(item["itr"]), "Stow 완료": timestamp(item["stow"]),
         **{name: "Y" if (item["vi"], kind) in coverage else "N" for kind, name in BENEFITS.items()}}
        for item in data["items"]
    ]


def inbound_records(data):
    return data.get("inbound_records", [item for item in data["items"] if item["itr"] or item["stow"]])


def inbound_history(data):
    names = {item["vi"]: item["name"] for item in data["items"]}
    rows = [{"상품 ID": row["vi"], "상품명": names.get(row["vi"], "—"),
             "입고 수량": row.get("quantity", 1), "ITR 시간": timestamp(row["itr"]),
             "Stow 시간": timestamp(row["stow"]), "상태": "적치 완료" if row["stow"] else "적치 대기"}
            for row in inbound_records(data)]
    if rows:
        table(rows)
    else:
        st.caption("입고 이력이 없습니다.")


def promotion(data):
    # The previous local API only supported the August 2026 policy.
    return data.get("promotion") or {
        "name": "2026년 8월 NSP", "starts": "2026-08-01", "ends": data["promotion_end"],
        "target_vi_count": 10, "logistics_days": 30, "saver_days": 60, "wait_minutes": 30,
    }


def overview(data):
    policy = promotion(data)
    eligible = not data["seller"]["previous_stow"]
    audience = "Y · 신규 셀러" if eligible else "N · 기존 이용 이력 있음"
    st.html(f"""
        <div class="offer">
            <div><strong>{escape(policy["name"])}</strong>
            <span>{escape(policy["starts"])} – {escape(policy["ends"])}</span></div>
            <div>참여 대상 <b>{audience}</b>
            <span>전체 상품 · 물류비 {policy["logistics_days"]}일 · 세이버팩 {policy["saver_days"]}일</span></div>
        </div>""")


def mission(data):
    policy = promotion(data)
    records = inbound_records(data)
    first = data.get("first_stow_date") or "—"
    pending = data.get("pending_count", len({r["vi"] for r in records if r["itr"] and not r["stow"]}))
    itr = data.get("itr_count", len({r["vi"] for r in records if r["itr"]}))
    st.subheader("입고 미션 현황")
    st.caption(f'최초 적치일 {first}　·　시연 기준 {timestamp(data["demo_now"])[:16]}　·　입고 마감 {policy["ends"]}')
    days = data["d_day"]
    counts = [
        ("입고 요청 (ITR)", f"{itr}종"), ("적치 완료 / 목표", f'{data["stowed_count"]} / {policy["target_vi_count"]}종'),
        ("적치 미완료", f"{pending}종"), ("목표까지 남은 VI", f'{data["remaining"]}종'),
        ("입고 마감", "D-day" if days == 0 else f"D-{days}" if days > 0 else "마감"),
    ]
    for col, (name, value) in zip(st.columns(len(counts)), counts):
        col.metric(name, value)
    progress = data["progress"]
    if data["seller"]["previous_stow"]:
        state = "기존 입고 이력이 있어 이번 신규 셀러 혜택 대상에서 제외됩니다."
    elif data.get("data_issues"):
        state = "입고 기록을 확인해야 합니다."
    elif data["remaining"]:
        state = f'서로 다른 상품 {data["remaining"]}종을 더 적치하면 미션을 달성합니다.'
    elif data.get("waiting"):
        state = f'미션 달성 후 {policy["wait_minutes"]}분 동안 혜택 반영을 기다립니다.'
    else:
        state = "입고 미션을 달성했습니다."
    st.progress(progress / 100, text=f"미션 달성률 {progress}%　·　{state}")


def remaining_days(benefit, today):
    if not benefit:
        return "—"
    try:
        start, end = date.fromisoformat(benefit["starts"]), date.fromisoformat(benefit["ends"])
    except (ValueError, TypeError):
        return "확인 필요"
    if end < start:
        return "확인 필요"
    if end < today:
        return "종료"
    if start > today:
        return "시작 전"
    return f"{(end - today).days + 1}일"


def benefits(data, admin, *, show_cases=True):
    today = date.fromisoformat(data["demo_now"][:10])
    policy = promotion(data)
    rows = []
    for kind, title in BENEFITS.items():
        registered = data["benefits"].get(kind)
        covered = {item["vi"] for item in data["item_benefits"] if item["type"] == kind}
        products = {item["vi"] for item in data["items"]}
        rows.append({
            "혜택": title, "등록": "Y" if registered else "N",
            "적용 상품": f"{len(covered & products)} / {len(products)}종",
            "제공 기간": f'{policy[kind + "_days"]}일',
            "시작일": registered["starts"] if registered else "—",
            "종료일": registered["ends"] if registered else "—",
            "잔여 기간": remaining_days(registered, today),
            "등록 범위": ("전체 상품" if registered["scope"] == "ALL" else registered["scope"]) if registered else "—",
        })
    st.subheader("혜택 적용 현황")
    table(rows)
    st.caption("잔여 기간은 시연 기준일을 포함합니다. 미션에 집계되지 않은 상품도 혜택 대상입니다.")
    if show_cases and data.get("cases"):
        st.subheader("오류 처리 현황")
        case_table(data["cases"], admin)


def case_table(cases, admin):
    rows = []
    for case in cases:
        row = {"대상": CASE_NAMES.get(case["type"], case["type"]), "상태": case["status"]}
        if admin:
            row = {"오류 ID": case.get("error_id", "—"), "셀러 ID": case["seller_id"], **row,
                   "자동 복구 시도": case["attempts"], "판단 근거": case["reason"]}
        rows.append(row)
    table(rows)


def logs(records, admin):
    rows = []
    for record in records:
        if not admin and record["actor"] in {"알림", "AI"}:
            continue
        row = {"시간": timestamp(record["created_at"]), "작업": record["action"], "결과": record["result"]}
        if admin:
            row.update({"주체": record["actor"], "상세": record.get("details", "")})
        rows.append(row)
    if rows:
        table(rows)
    else:
        st.caption("아직 처리 이력이 없습니다.")


def seller_history(call, sid, data, admin):
    st.subheader("선택 셀러 검증 이력")
    runs = call("GET", f"/sellers/{sid}/validation-runs", missing_ok=True)
    if runs is None and admin:
        # Compatibility with the original local API. Never issue global queries as a seller.
        runs = []
        for run in call("GET", "/validation-runs"):
            details = call("GET", f'/validation-runs/{run["id"]}')
            result = next((row for row in details["results"] if row["seller_id"] == sid), None)
            if result is not None:
                runs.append({**run, **result})
        st.caption("현재 서버에서는 최근 50회 정기 검증 결과를 표시합니다.")
    st.caption("정기 검증 결과")
    if runs:
        table([{"실행 번호": x["id"], "시작 시간": timestamp(x["started_at"]),
                "종료 시간": timestamp(x.get("finished_at")), "결과": x["status"],
                **({"오류": x.get("error")} if admin else {})} for x in runs])
    else:
        st.caption("정기 검증 이력이 없습니다.")
    st.caption("검증 및 복구 상세 이력")
    logs([x for x in data["logs"] if x["actor"] in
          {"Mock API", "자격 검증", "오류 탐지", "자동 복구", "재검증", "담당자"}], admin)
    st.subheader("선택 셀러 입고 이력")
    inbound_history(data)
