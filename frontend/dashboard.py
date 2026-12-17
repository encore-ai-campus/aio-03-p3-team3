import streamlit as st


PAGES = {
    "상품 관리": ("▦", ("전체 상품", "상품 검색", "상품 등록", "상품 일괄 등록", "상품 수정 요청")),
    "가격 관리": ("₩", ("판매가 관리", "가격 변경 이력")),
    "입고·재고 관리": ("▣", ("입고 미션", "입고 이력", "입고 생성", "재고 현황", "반출 관리")),
    "주문·배송": ("▤", ("주문 통합 조회", "발주 및 발송 관리", "배송 현황")),
    "취소·반품·교환": ("↺", ("취소 관리", "반품 관리", "교환 관리")),
    "정산 관리": ("▥", ("정산 현황", "매출 내역", "세금계산서", "부가세 신고 자료")),
    "고객 관리": ("◉", ("고객 문의", "상품 문의", "상품평 관리")),
    "프로모션": ("◇", ("혜택 적용 현황", "검증 및 복구", "쿠폰 관리", "프로모션 신청")),
    "광고 관리": ("↗", ("광고 캠페인", "광고 성과")),
    "판매 통계": ("▧", ("매출 분석", "상품별 판매 분석")),
    "판매자 정보": ("♙", ("판매자 정보", "배송지 관리")),
    "운영 관리": ("⚙", ("처리 이력 및 알림", "시연 설정")),
    "고객 지원": ("?", ("공지사항", "온라인 문의")),
}

AVAILABLE_PAGES = {
    "통합 대시보드", "전체 상품", "상품 검색", "입고 미션", "입고 이력",
    "혜택 적용 현황", "검증 및 복구", "처리 이력 및 알림", "판매자 정보", "시연 설정",
}

GROUP_DESCRIPTIONS = {
    "상품 관리": "상품 등록과 변경 요청을 관리하는 업무입니다.",
    "가격 관리": "상품의 판매 가격과 변경 내역을 관리하는 업무입니다.",
    "입고·재고 관리": "입고 요청과 재고, 반출 현황을 관리하는 업무입니다.",
    "주문·배송": "주문 확인부터 발송과 배송 현황까지 관리하는 업무입니다.",
    "취소·반품·교환": "고객의 취소, 반품과 교환 요청을 처리하는 업무입니다.",
    "정산 관리": "판매 대금과 정산 자료를 확인하는 업무입니다.",
    "고객 관리": "고객 문의와 상품 후기를 관리하는 업무입니다.",
    "프로모션": "판매 촉진을 위한 혜택과 신청 내역을 관리하는 업무입니다.",
    "광고 관리": "광고 캠페인과 성과를 관리하는 업무입니다.",
    "판매 통계": "판매 현황과 상품별 성과를 분석하는 업무입니다.",
    "판매자 정보": "판매자 계정과 배송 관련 정보를 관리하는 업무입니다.",
    "고객 지원": "판매 운영에 필요한 안내와 문의를 확인하는 업무입니다.",
}


def page_group(page):
    return next((group for group, (_, pages) in PAGES.items() if page in pages), "홈")


def go(page):
    st.session_state["page"] = page


def render(call, user=None):
    role = user["role"] if user else None
    can_manage = role in {None, "admin"}
    view_only = role == "viewer"
    hidden_pages = set()
    if not can_manage:
        hidden_pages.add("시연 설정")
    if view_only:
        hidden_pages.add("처리 이력 및 알림")
    st.session_state.setdefault("page", "통합 대시보드")
    if st.session_state["page"] in hidden_pages:
        go("통합 대시보드")
    with st.sidebar:
        st.markdown('<div class="brand"><span class="brand-mark">S</span><span>판매자 센터<small>SELLER WORKSPACE</small></span></div>', unsafe_allow_html=True)
        st.caption("시연 환경 · 읽기 전용" if view_only else "시연 환경 · 판매자 업무 메뉴")
        if user:
            st.text(user["username"])
            if st.button("로그아웃", width="stretch"):
                call("POST", "/auth/logout")
        search = st.text_input("메뉴 검색", placeholder="메뉴 검색", key="menu_search", label_visibility="collapsed")
        query = "".join(search.casefold().split())
        if not query or query in "통합대시보드" or query in "홈":
            st.button("⌂  통합 대시보드", key="nav_통합 대시보드", width="stretch",
                      type="primary" if st.session_state["page"] == "통합 대시보드" else "secondary",
                      on_click=go, args=("통합 대시보드",))
        st.markdown('<div class="side-label">판매 관리</div>', unsafe_allow_html=True)
        matching_groups = 0
        for group, (icon, pages) in PAGES.items():
            matches_group = query in "".join(group.casefold().split())
            visible = [label for label in pages if label not in hidden_pages
                       and (not query or matches_group or query in "".join(label.casefold().split()))]
            if not visible:
                continue
            matching_groups += 1
            with st.expander(f"{icon}  {group}", expanded=bool(query) or st.session_state["page"] in pages):
                for label in visible:
                    suffix = " · 준비 중" if label not in AVAILABLE_PAGES else ""
                    st.button(f"{label}{suffix}", key=f"nav_{label}", width="stretch",
                              type="primary" if st.session_state["page"] == label else "secondary",
                              on_click=go, args=(label,))
        if query and not matching_groups and query not in "통합대시보드" and query not in "홈":
            st.caption("일치하는 메뉴가 없습니다.")
        if can_manage:
            st.divider()
            with st.expander("시연 데이터 관리"):
                st.caption("초기화하면 모든 가상 데이터와 처리 이력이 초기 상태로 돌아갑니다.")
                confirm = st.checkbox("초기화 내용을 확인했습니다")
                if st.button("시연 초기화", disabled=not confirm, width="stretch"):
                    call("POST", "/reset")
                    st.session_state.pop("result", None)
                    st.rerun()

    sellers = call("GET", "/sellers")
    if not sellers:
        st.info("조회할 셀러가 없습니다.")
        st.stop()
    requested_id = st.query_params.get("seller_id")
    default_index = next((i for i, item in enumerate(sellers) if item["id"] == requested_id), 0)
    page = st.session_state["page"]
    group = page_group(page)
    descriptions = {
        "통합 대시보드": "선택한 셀러의 상품과 프로모션 운영 현황을 한눈에 확인하세요.",
        "전체 상품": "상품별 입고 및 프로모션 혜택 적용 현황을 확인하세요.",
        "상품 검색": "상품 ID 또는 상품명으로 선택 셀러의 상품을 찾으세요.",
        "입고 미션": "입고 진행률과 상품별 입고 현황을 확인하세요.",
        "입고 이력": "선택한 셀러의 상품별 입고 기록을 확인하세요.",
        "혜택 적용 현황": "프로모션 혜택 등록 및 오류 처리 현황을 확인하세요.",
        "검증 및 복구": ("선택한 셀러의 정기 검증 결과와 입고 이력을 확인하세요." if view_only
                      else "선택한 셀러의 프로모션을 검증하고 이력을 확인하세요."),
        "처리 이력 및 알림": "검토가 필요한 항목과 처리 이력, 알림을 확인하세요.",
        "판매자 정보": "선택한 시연 셀러의 기본 정보를 확인하세요.",
        "시연 설정": "선택한 셀러의 시연 상황을 설정하세요.",
    }
    st.markdown(f'<div class="eyebrow">판매자 센터 &nbsp; / &nbsp; {group} &nbsp; / &nbsp; {page}</div>', unsafe_allow_html=True)
    st.title(page)
    st.caption(descriptions.get(page, GROUP_DESCRIPTIONS.get(group, "")))
    with st.container(border=True):
        seller = st.selectbox("조회할 셀러", sellers, index=default_index,
                              disabled=role == "seller",
                              format_func=lambda item: f'{item["id"]}  ·  {item["name"]}')
    sid = seller["id"]
    data = call("GET", f"/sellers/{sid}")
    coverage = {(item["vi"], item["type"]) for item in data["item_benefits"]}
    items = [{**item, "물류비": "Y" if (item["vi"], "logistics") in coverage else "N",
              "세이버팩": "Y" if (item["vi"], "saver") in coverage else "N"} for item in data["items"]]
    review_cases = [case for case in data["cases"] if case["status"] == "담당자 검토"]
    benefit_rows = []
    for key, title in [("logistics", "물류비"), ("saver", "세이버팩")]:
        benefit = data["benefits"].get(key)
        benefit_rows.append({"혜택": title, "등록 상태": "적용" if benefit else "미적용",
                             "시작일": benefit["starts"] if benefit else "-",
                             "종료일": benefit["ends"] if benefit else "-",
                             "등록 범위": ("전체 상품" if benefit["scope"] == "ALL" else benefit["scope"]) if benefit else "-"})

    def mission():
        st.subheader("입고 미션 현황")
        st.caption(f'시연 정책 기준 {data["demo_now"].replace("T", " ")[:16]} · 입고 마감 {data["promotion_end"]}')
        a, b, c, d = st.columns(4)
        a.metric("Stow 완료", f'{data["stowed_count"]} / 10종')
        b.metric("목표까지 남은 VI", f'{data["remaining"]}종')
        c.metric("입고 달성률", f'{data["progress"]}%')
        d.metric("입고 마감까지", f'D-{data["d_day"]}')
        st.progress(data["progress"] / 100, text="입고 목표 진행률")
        st.caption("참여 대상 · " + ("기존 이용 이력 있음" if data["seller"]["previous_stow"] else "신규 셀러"))

    def benefits():
        st.subheader("혜택 적용 현황")
        st.caption("혜택 등록 정보입니다. 상품별 적용 여부는 전체 상품에서 확인하세요.")
        st.dataframe(benefit_rows, hide_index=True, width="stretch")
        if data["cases"]:
            st.subheader("오류 처리 현황")
            st.dataframe(data["cases"], hide_index=True, width="stretch")

    def validate():
        st.subheader("프로모션 검증 및 복구")
        st.write("입고 조건과 혜택 적용 상태를 확인하고, 누락된 혜택은 가능한 경우 복구합니다.")
        if st.button("검증 및 복구 실행 →", type="primary"):
            with st.spinner("입고와 혜택을 확인하고 있습니다..."):
                st.session_state["result"] = (sid, call("POST", f"/validate/{sid}")["status"])
            st.rerun()
        if st.session_state.get("result", (None,))[0] == sid:
            st.info("최근 검증 결과 · " + st.session_state["result"][1])

    def all_validation_history():
        st.subheader("전체 셀러 정기 검증 이력")
        runs = call("GET", "/validation-runs")
        if runs:
            selected_run = st.selectbox("검증 실행", runs,
                format_func=lambda run: f'{run["started_at"]} · {run["status"]} · #{run["id"]}')
            details = call("GET", f'/validation-runs/{selected_run["id"]}')
            st.dataframe(details["results"], hide_index=True, width="stretch")
        else:
            st.caption("전체 셀러 검증 이력이 없습니다. 정기 검증 작업자는 별도로 실행합니다.")

    def scheduled_history():
        runs = call("GET", f"/sellers/{sid}/validation-runs", missing_ok=True)
        if runs is None and can_manage:
            runs = []
            for run in call("GET", "/validation-runs"):
                details = call("GET", f'/validation-runs/{run["id"]}')
                result = next((row for row in details["results"] if row["seller_id"] == sid), None)
                if result is not None:
                    runs.append({**run, **result})
            st.caption("현재 서버에서는 최근 50회 정기 검증 결과를 표시합니다.")
        if runs:
            rows = [{"실행 번호": run["id"], "시작 시간": run["started_at"],
                     "종료 시간": run.get("finished_at"), "결과": run["status"]} for run in runs]
            if not view_only:
                for row, run in zip(rows, runs):
                    row["오류"] = run.get("error")
            st.dataframe(rows, hide_index=True, width="stretch")
        else:
            st.caption("정기 검증 이력이 없습니다.")

    def seller_history():
        st.subheader("선택 셀러 검증 이력")
        st.caption("정기 검증 결과")
        scheduled_history()
        if not view_only:
            validation_logs = [x for x in data["logs"] if x["actor"] in
                               ("Mock API", "자격 검증", "오류 탐지", "자동 복구")]
            st.caption("검증 및 복구 상세 이력")
            if validation_logs:
                st.dataframe([{"시간": x["created_at"], "담당": x["actor"], "작업": x["action"],
                               "결과": x["result"], "상세": x["details"]} for x in validation_logs],
                             hide_index=True, width="stretch")
            else:
                st.caption("검증 및 복구 상세 이력이 없습니다.")

        st.subheader("선택 셀러 입고 이력")
        inbound = [{"상품 ID": x["vi"], "상품명": x["name"], "ITR 시간": x["itr"],
                    "Stow 시간": x["stow"]} for x in data["items"] if x["itr"] or x["stow"]]
        if inbound:
            st.dataframe(inbound, hide_index=True, width="stretch")
        else:
            st.caption("입고 이력이 없습니다.")

    def history():
        st.subheader("담당자 검토")
        if review_cases and can_manage:
            st.caption("판단과 사유를 기록합니다. 이 작업은 혜택을 직접 변경하지 않습니다.")
            with st.form("case_review"):
                selected = st.selectbox("검토 항목", review_cases,
                                        format_func=lambda case: f'{case["type"]} · {case["reason"]}')
                reviewer = st.text_input("담당자 이름")
                note = st.text_area("처리 사유")
                decision = st.radio("판단", ["승인", "거절"], horizontal=True)
                if st.form_submit_button("판단 기록"):
                    if not reviewer.strip() or not note.strip():
                        st.error("담당자 이름과 처리 사유를 입력하세요.")
                    else:
                        call("POST", f'/cases/{sid}/{selected["type"]}/review',
                             {"decision": decision, "reviewer": reviewer, "note": note})
                        st.rerun()
        elif review_cases:
            st.dataframe(review_cases, hide_index=True, width="stretch")
        else:
            st.caption("검토 대기 중인 항목이 없습니다.")
        st.subheader("처리 이력")
        if data["logs"]:
            st.dataframe([{"시간": x["created_at"], "담당": x["actor"], "작업": x["action"], "결과": x["result"], "상세": x["details"]} for x in data["logs"]], hide_index=True, width="stretch")
        else:
            st.info("아직 검증 이력이 없습니다. 검증 및 복구를 실행해 보세요.")
        st.subheader("담당자 알림")
        if data["notifications"]:
            st.dataframe(data["notifications"], hide_index=True, width="stretch")
        else:
            st.caption("발송된 담당자 알림이 없습니다.")
        if can_manage and review_cases and st.button("담당자 보고서 생성"):
            report = call("GET", f"/reports/{sid}")
            st.caption(f'보고서 작성 방식 · {report["source"]}')
            st.info(report["text"])

    if page == "통합 대시보드":
        hero_title = "프로모션 시연 현황" if view_only else "판매자님의 운영 현황을 확인하세요"
        st.markdown(f'<div class="hero"><div class="hero-kicker">SELLER WORKSPACE</div><div class="hero-title">{hero_title}</div><div class="hero-copy">상품과 입고, 프로모션의 주요 현황을 한곳에서 확인할 수 있습니다.</div></div>', unsafe_allow_html=True)
        st.subheader("운영 현황")
        st.caption("선택한 셀러 기준 · 시연 데이터")
        a, b, c = st.columns(3)
        a.metric("전체 상품", f'{len(items)}종')
        b.metric("등록된 혜택", f'{sum(bool(data["benefits"].get(k)) for k in ("logistics", "saver"))} / 2개')
        c.metric("담당자 검토", f'{len(review_cases)}건')
        if review_cases and not view_only:
            st.warning(f"담당자 검토가 필요한 항목이 {len(review_cases)}건 있습니다. 처리 이력 및 알림에서 확인하세요.")
        st.subheader("바로가기")
        shortcut_pages = [label for label in ("전체 상품", "입고 미션", "검증 및 복구", "처리 이력 및 알림")
                          if label not in hidden_pages]
        for column, label in zip(st.columns(len(shortcut_pages)), shortcut_pages):
            column.button(f"{label}  →", key=f"shortcut_{label}", width="stretch", on_click=go, args=(label,))
        with st.container(border=True):
            mission()
        with st.container(border=True):
            benefits()
        with st.container(border=True):
            if view_only:
                st.subheader("선택 셀러 정기 검증 이력")
                scheduled_history()
            else:
                validate()
                if can_manage:
                    all_validation_history()
        if not view_only:
            with st.container(border=True):
                st.subheader("최근 운영 이력")
                if data["logs"]:
                    st.dataframe([{"시간": x["created_at"], "작업": x["action"], "결과": x["result"]} for x in data["logs"][:5]], hide_index=True, width="stretch")
                else:
                    st.caption("아직 처리 이력이 없습니다.")
                st.button("전체 이력과 알림 보기 →", on_click=go, args=("처리 이력 및 알림",))
    elif page == "전체 상품":
        st.subheader("전체 상품")
        st.caption("상품별 입고와 혜택 적용 내역을 확인합니다.")
        st.dataframe(items, hide_index=True, width="stretch")
    elif page == "상품 검색":
        with st.container(border=True):
            st.subheader("상품 검색")
            keyword = st.text_input("상품 ID 또는 상품명", placeholder="검색어를 입력하세요", key="product_search")
            term = keyword.strip().casefold()
            filtered = [item for item in items if not term or term in item["vi"].casefold() or term in item["name"].casefold()]
            st.caption(f"검색 결과 {len(filtered)}건 · 선택한 셀러 기준")
            if filtered:
                st.dataframe([{"상품 ID": item["vi"], "상품명": item["name"], "ITR": item["itr"],
                               "Stow": item["stow"], "물류비": item["물류비"], "세이버팩": item["세이버팩"]}
                              for item in filtered], hide_index=True, width="stretch")
            else:
                st.info("검색 결과가 없습니다. 다른 검색어를 입력해 주세요.")
    elif page == "입고 미션":
        mission()
        st.subheader("상품별 입고 현황")
        st.dataframe(items, hide_index=True, width="stretch")
    elif page == "입고 이력":
        with st.container(border=True):
            st.subheader("상품별 입고 이력")
            st.caption("입고 정보가 있는 상품의 ITR 및 Stow 기록입니다.")
            inbound = [{"상품 ID": item["vi"], "상품명": item["name"], "ITR 시간": item["itr"],
                        "Stow 시간": item["stow"]} for item in data["items"] if item["itr"] or item["stow"]]
            if inbound:
                st.dataframe(inbound, hide_index=True, width="stretch")
            else:
                st.info("입고 이력이 없습니다.")
    elif page == "혜택 적용 현황":
        benefits()
    elif page == "검증 및 복구":
        if not view_only:
            validate()
        seller_history()
    elif page == "처리 이력 및 알림":
        history()
    elif page == "판매자 정보":
        with st.container(border=True):
            st.subheader("기본 정보")
            st.caption("시연용 셀러 정보입니다.")
            left, right = st.columns(2)
            left.metric("셀러 ID", sid)
            right.metric("셀러명", seller["name"])
            st.write("기존 입고 이용 이력 · " + ("있음" if data["seller"]["previous_stow"] else "없음"))
    elif page == "시연 설정" and can_manage:
        st.subheader("시연용 장애 상황 설정")
        st.caption("선택한 셀러에만 적용됩니다. 설정 후 검증을 실행하세요.")
        choices = {"normal": "정상", "fail": "재적용 실패", "lookup_timeout": "입고 조회 5초 초과", "benefit_timeout": "혜택 조회 5초 초과", "apply_timeout": "재적용 5초 초과", "apply_timeout_after_write": "등록 성공 후 응답 지연", "apply_and_recheck_timeout": "재적용과 재조회 모두 지연"}
        mode = st.selectbox("장애 시나리오", list(choices), format_func=lambda value: choices[value], index=list(choices).index(data["seller"]["mock_mode"]))
        if st.button("장애 상황 적용"):
            call("POST", f"/demo/{sid}/mode", {"mode": mode})
            st.success("설정했습니다. 이전 오류 이력이 있다면 먼저 시연 초기화를 눌러 주세요.")
        st.divider()
        st.subheader("선택 셀러 초기화")
        st.caption("선택한 셀러의 혜택, 장애 설정, 처리 이력과 알림을 최초 시연 상태로 되돌립니다.")
        if st.button("선택 셀러 초기화"):
            call("POST", f"/demo/{sid}/reset")
            st.session_state.pop("result", None)
            st.success("선택한 셀러를 최초 시연 상태로 되돌렸습니다.")
    else:
        with st.container(border=True):
            st.subheader(f"{page} 기능은 준비 중입니다")
            st.write(GROUP_DESCRIPTIONS.get(group, ""))
            st.info("이 메뉴는 아직 기능과 데이터가 연결되지 않았습니다.")
            st.button("통합 대시보드로 이동 →", key="unavailable_home", on_click=go, args=("통합 대시보드",))
    st.caption("시연 환경 · 실제 기업 데이터나 시스템에 연결되지 않습니다.")
