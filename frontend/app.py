import os
from pathlib import Path
from urllib.parse import urlsplit

import requests
import streamlit as st
from dotenv import load_dotenv

from dashboard import render

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
AUTH_REQUIRED = os.getenv("NSP_AUTH_REQUIRED", "").lower() in {"true", "1", "yes"}
LOCAL_DEMO = not AUTH_REQUIRED and urlsplit(API).hostname in {"localhost", "127.0.0.1", "::1"}
st.set_page_config(page_title="판매자 센터 | 프로모션 운영", page_icon=":material/storefront:",
                   layout="wide", initial_sidebar_state="auto")

styles = (Path(__file__).parent / "styles.css").read_text(encoding="utf-8")
st.html(f"<style>{styles}</style>")


def clear_session():
    st.session_state.clear()
    st.query_params.clear()
    st.rerun()


def call(method, path, payload=None, *, missing_ok=False):
    token = st.session_state.get("access_token")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    credential_request = path in {"/auth/login", "/auth/register"}
    # A full run validates every seller sequentially, including the external call deadlines.
    if path.startswith("/auth/"):
        timeout = 10
    else:
        timeout = 1200 if path == "/validations/run" and not payload else 180 if method == "POST" else 30
    try:
        response = requests.request(method, API + path, json=payload, headers=headers,
                                    timeout=(5, timeout), allow_redirects=False)
        if missing_ok and response.status_code == 404:
            return None
        if path == "/auth/logout" and response.status_code == 204:
            clear_session()
        if response.status_code == 401:
            if path == "/auth/login":
                st.error("아이디 또는 비밀번호가 일치하지 않습니다.")
                return None
            if token:
                clear_session()
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as exc:
        status = exc.response.status_code
        try:
            detail = exc.response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        if status == 429:
            st.error("요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.")
        elif status < 500 and isinstance(detail, str):
            st.error(detail)
        else:
            st.error("요청을 처리하지 못했습니다. 입력값과 최신 처리 상태를 확인해 주세요.")
    except requests.RequestException:
        if method == "POST" and not path.startswith("/auth/"):
            st.warning("처리 결과를 받지 못했습니다. 다시 실행하기 전에 처리 이력을 확인해 주세요.")
        else:
            st.error("서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.")
    if credential_request:
        return None
    if st.button("다시 연결" if method == "GET" else "새로고침"):
        st.rerun()
    st.stop()


def sign_in(registration_enabled):
    registering = registration_enabled and st.session_state.get("registering", False)
    with st.container(key="signin", border=True):
        st.html('<div class="brand"><span class="brand-mark">S</span>판매자 센터</div>')
        st.title("회원가입" if registering else "로그인")
        if registering:
            st.caption("아이디와 비밀번호를 만들면 시연 대시보드를 바로 볼 수 있습니다.")
        with st.form("register" if registering else "login", clear_on_submit=True, border=False):
            username = st.text_input(
                "아이디", key="register_username" if registering else "login_username", autocomplete="username",
                placeholder="영문, 숫자, _, - 3–32자" if registering else None,
                help="영문 또는 숫자로 시작하는 3–32자. 영문, 숫자, 밑줄(_), 하이픈(-)을 사용할 수 있습니다."
                if registering else None,
            )
            password = st.text_input(
                "비밀번호", key="register_password" if registering else "login_password", type="password",
                autocomplete="new-password" if registering else "current-password",
                placeholder="15–128자" if registering else None,
            )
            submit = st.form_submit_button("가입하고 시작하기" if registering else "로그인",
                                           type="primary", width="stretch")
        if submit:
            if not username.strip() or not password:
                st.error("아이디와 비밀번호를 입력하세요.")
            else:
                path = "/auth/register" if registering else "/auth/login"
                account = call("POST", path, {"username": username.strip(), "password": password})
                if account:
                    st.session_state["access_token"] = account["token"]
                    st.session_state.pop("registering", None)
                    st.rerun()
        if registration_enabled:
            st.button("로그인으로 돌아가기" if registering else "회원가입",
                      key="show_login" if registering else "show_registration", width="stretch",
                      on_click=st.session_state.update, kwargs={"registering": not registering})


config = call("GET", "/auth/config", missing_ok=LOCAL_DEMO)
if config is None:
    render(call)
elif config["enabled"]:
    if st.session_state.get("access_token"):
        render(call, user=call("GET", "/auth/me"))
    else:
        sign_in(config.get("registration_enabled", False))
elif AUTH_REQUIRED:
    st.error("로그인 서비스를 사용할 수 없습니다. 운영 담당자에게 문의하세요.")
else:
    render(call)
