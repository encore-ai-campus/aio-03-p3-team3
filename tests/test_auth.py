import sqlite3
from contextlib import closing
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend import auth, service
from backend.main import app


@pytest.fixture(autouse=True)
def configure_auth(monkeypatch):
    monkeypatch.setenv("NSP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("NSP_SIGNUP_ENABLED", "false")
    monkeypatch.setenv("NSP_ADMIN_PASSWORD", "demo-admin-password")
    monkeypatch.setenv("NSP_SELLER_PASSWORDS", '{"SELLER_001":"판매자 비밀번호"}')
    monkeypatch.setenv("NSP_AGENT_AI", "false")
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        monkeypatch.setattr(service, "connect", lambda: db)
        yield


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def sign_in(client, username, password):
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == HTTPStatus.OK, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return {"Authorization": f'Bearer {response.json()["token"]}'}


def test_seller_session_controls_data_access_and_logout(client):
    assert client.get("/health").status_code == HTTPStatus.OK
    assert client.get("/auth/config").json() == {"enabled": True, "registration_enabled": False}
    assert client.get("/sellers").status_code == HTTPStatus.UNAUTHORIZED
    assert client.post("/reset").status_code == HTTPStatus.UNAUTHORIZED

    headers = sign_in(client, " SELLER_001 ", "판매자 비밀번호")
    assert client.get("/auth/me", headers=headers).json() == {
        "username": "SELLER_001", "role": "seller", "seller_id": "SELLER_001",
    }
    assert [seller["id"] for seller in client.get("/sellers", headers=headers).json()] == ["SELLER_001"]
    assert client.get("/sellers/SELLER_001", headers=headers).status_code == HTTPStatus.OK
    assert client.get("/sellers/SELLER_001/validation-runs", headers=headers).status_code == HTTPStatus.OK
    assert client.post("/validate/SELLER_001", headers=headers).status_code == HTTPStatus.OK
    for path in ("/sellers/SELLER_002", "/logs/SELLER_002", "/sellers/SELLER_002/validation-runs",
                 "/validation-runs", "/validation-runs/1", "/reports/SELLER_001"):
        assert client.get(path, headers=headers).status_code == HTTPStatus.FORBIDDEN
    for path in ("/validate/SELLER_002", "/reset", "/demo/SELLER_001/reset"):
        assert client.post(path, headers=headers).status_code == HTTPStatus.FORBIDDEN

    response = client.post("/auth/logout", headers=headers)
    assert response.status_code == HTTPStatus.NO_CONTENT and not response.content
    assert client.get("/auth/me", headers=headers).status_code == HTTPStatus.UNAUTHORIZED
    assert client.get("/sellers", headers=headers).status_code == HTTPStatus.UNAUTHORIZED


def test_admin_access_and_server_side_expiration(client, monkeypatch):
    now = 0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    headers = sign_in(client, "admin", "demo-admin-password")
    assert len(client.get("/sellers", headers=headers).json()) > 1
    assert client.get("/validation-runs", headers=headers).status_code == HTTPStatus.OK
    assert client.post("/demo/SELLER_002/reset", headers=headers).status_code == HTTPStatus.OK

    idle_session = sign_in(client, "SELLER_001", "판매자 비밀번호")
    for now in range(auth.IDLE_TTL - 1, auth.SESSION_TTL, auth.IDLE_TTL - 1):
        assert client.get("/auth/me", headers=headers).status_code == HTTPStatus.OK
    assert client.get("/auth/me", headers=idle_session).status_code == HTTPStatus.UNAUTHORIZED
    now = auth.SESSION_TTL
    assert client.get("/auth/me", headers=headers).status_code == HTTPStatus.UNAUTHORIZED


def test_login_rejects_invalid_credentials_without_echoing_input(client, monkeypatch):
    now = 0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    invalid = client.post("/auth/login", json={"username": "admin", "password": {"secret": "hidden"}})
    assert invalid.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert "hidden" not in invalid.text
    invalid_unicode = client.post("/auth/login", content=br'{"username":"admin","password":"\ud800"}',
                                  headers={"Content-Type": "application/json"})
    assert invalid_unicode.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    unknown = client.post("/auth/login", json={"username": "unknown", "password": "wrong"})
    for _ in range(auth.MAX_FAILURES):
        wrong = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        assert wrong.status_code == unknown.status_code == HTTPStatus.UNAUTHORIZED
        assert wrong.json() == unknown.json()
    response = client.post("/auth/login", json={"username": "admin", "password": "demo-admin-password"})
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(response.headers["Retry-After"]) > 0
    now = auth.ATTEMPT_WINDOW
    sign_in(client, "admin", "demo-admin-password")


def test_local_demo_can_run_without_login(monkeypatch):
    monkeypatch.setenv("NSP_AUTH_REQUIRED", "false")
    with TestClient(app) as client:
        assert client.get("/auth/config").json() == {"enabled": False, "registration_enabled": False}
        assert client.get("/sellers").status_code == HTTPStatus.OK
        assert client.get("/validation-runs").status_code == HTTPStatus.OK


def test_invalid_account_configuration_blocks_startup(monkeypatch):
    monkeypatch.setenv("NSP_SELLER_PASSWORDS", '{"unknown-seller":"placeholder"}')
    with pytest.raises(RuntimeError, match="NSP_SELLER_PASSWORDS"):
        with TestClient(app):
            pytest.fail("API started with an unknown seller account")


def test_streamlit_login_and_logout_use_the_api(client, monkeypatch):
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    monkeypatch.syspath_prepend(str(frontend))
    monkeypatch.setenv("API_BASE_URL", "http://backend:8000")

    def api_request(method, url, *, json, headers, **options):
        result = client.request(method, urlsplit(url).path, json=json, headers=headers)
        response = requests.Response()
        response.status_code = result.status_code
        response._content = result.content
        response.encoding = "utf-8"
        return response

    monkeypatch.setattr(requests, "request", api_request)
    page = AppTest.from_file(str(frontend / "app.py")).run()
    assert not page.exception
    assert page.title[0].value == "로그인"
    page.text_input[0].set_value("SELLER_001")
    page.text_input[1].set_value("판매자 비밀번호")
    page.button[0].click().run()
    assert not page.exception
    assert page.title[0].value == "통합 대시보드"
    assert page.selectbox[0].value["id"] == "SELLER_001"
    assert len(page.selectbox[0].options) == 1
    assert "전체 셀러 정기 검증 이력" not in [item.value for item in page.subheader]
    logout = next(button for button in page.button if button.label == "로그아웃")
    logout.click().run()
    assert not page.exception
    assert page.title[0].value == "로그인"
