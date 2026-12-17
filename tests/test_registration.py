from http import HTTPStatus
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend import auth, service
from backend.main import app


VIEWER_PASSWORD = "viewer demo password"
ADMIN_PASSWORD = "demo admin password"


@pytest.fixture(autouse=True)
def configure_registration(monkeypatch):
    monkeypatch.setenv("NSP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("NSP_SIGNUP_ENABLED", "true")
    monkeypatch.setenv("NSP_ADMIN_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("NSP_SELLER_PASSWORDS", '{"SELLER_001":"demo seller password"}')
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    with NamedTemporaryFile(suffix=".db", delete=False) as database:
        path = Path(database.name)
    try:
        monkeypatch.setattr(service, "DB_PATH", path)
        yield
    finally:
        path.unlink(missing_ok=True)


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def register(client, username="demo_viewer", password=VIEWER_PASSWORD):
    return client.post("/auth/register", json={"username": username, "password": password})


def log_in(client, username, password):
    return client.post("/auth/login", json={"username": username, "password": password})


def bearer_header(response):
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["token_type"] == "bearer"
    return {"Authorization": f'Bearer {response.json()["token"]}'}


def test_signup_creates_a_viewer_that_survives_reset_and_restart(monkeypatch):
    with TestClient(app) as client:
        assert client.get("/auth/config").json() == {"enabled": True, "registration_enabled": True}
        response = client.post("/auth/register", json={
            "username": " Demo_Viewer ", "password": VIEWER_PASSWORD, "role": "admin",
        })
        assert response.status_code == HTTPStatus.CREATED
        viewer = {"username": "demo_viewer", "role": "viewer", "seller_id": None}
        assert response.json()["user"] == viewer
        viewer_headers = bearer_header(response)
        assert client.get("/auth/me", headers=viewer_headers).json() == viewer
        assert register(client, "DEMO_VIEWER").status_code == HTTPStatus.CONFLICT

        with service.connect() as db:
            credential = db.execute("SELECT password_hash, password_salt FROM viewer_accounts WHERE username=?",
                                    ("demo_viewer",)).fetchone()
        assert credential["password_hash"] and credential["password_salt"]
        assert VIEWER_PASSWORD.encode() not in Path(service.DB_PATH).read_bytes()

        admin_headers = bearer_header(log_in(client, "admin", ADMIN_PASSWORD))
        assert client.post("/reset", headers=admin_headers).status_code == HTTPStatus.OK

    monkeypatch.setenv("NSP_SIGNUP_ENABLED", "false")
    with TestClient(app) as client:
        assert client.get("/auth/config").json() == {"enabled": True, "registration_enabled": False}
        assert register(client, "new_viewer").status_code == HTTPStatus.FORBIDDEN
        assert client.get("/auth/me", headers=viewer_headers).status_code == HTTPStatus.UNAUTHORIZED
        response = log_in(client, "DEMO_VIEWER", VIEWER_PASSWORD)
        assert response.status_code == HTTPStatus.OK
        assert client.get("/auth/me", headers=bearer_header(response)).json() == viewer


def test_signup_rejects_reserved_names_and_invalid_inputs(client):
    for username in ("ADMIN", "seller_001", "seller_002"):
        assert register(client, username).status_code == HTTPStatus.CONFLICT
    for username in ("ab", "x" * 33, "_viewer", "view er", "시청자", "Kviewer"):
        assert register(client, username).status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    for password in ("short secret", "long-secret" * 20):
        response = register(client, password=password)
        assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
        assert password not in response.text
    malformed = client.post("/auth/register", content=br'{"username":"demo_viewer","password":"\ud800"}',
                            headers={"Content-Type": "application/json"})
    assert malformed.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    assert register(client, "kay_viewer").status_code == HTTPStatus.CREATED
    assert log_in(client, "Kay_viewer", VIEWER_PASSWORD).status_code == HTTPStatus.UNAUTHORIZED


def test_signup_limits_repeated_requests(client, monkeypatch):
    monkeypatch.setattr(auth, "SIGNUP_LIMIT", 1)
    now = 0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    assert register(client).status_code == HTTPStatus.CREATED
    response = register(client, "another_viewer")
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(response.headers["Retry-After"]) > 0
    now += 61
    assert register(client, "another_viewer").status_code == HTTPStatus.CREATED


def test_viewer_can_browse_sellers_without_access_to_operations_or_internal_details(client):
    seller_id = "SELLER_001"
    confidential = "internal review note"
    with service.connect() as db:
        db.execute("INSERT INTO sellers VALUES (?,?,?,?)", ("PRIVATE_SELLER", "내부 셀러", 0, "normal"))
        db.execute("INSERT INTO cases(seller_id,type,status,reason) VALUES (?,?,?,?)",
                   (seller_id, "logistics", "담당자 검토", confidential))
        db.execute("INSERT INTO notifications VALUES (?,?,?,?,?,?)",
                   (seller_id, "logistics", "case-1", "실패", confidential, "2026-08-26"))
        service.log(db, seller_id, "담당자", "승인", "완료", {"note": confidential})
        db.execute("INSERT INTO validation_runs(id,started_at,status) VALUES (1,'2026-08-26','완료')")
        db.execute("INSERT INTO validation_run_results VALUES (?,?,?,?)", (1, seller_id, "실패", confidential))

    headers = bearer_header(register(client))
    sellers = client.get("/sellers", headers=headers).json()
    seller_ids = {seller["id"] for seller in sellers}
    assert seller_ids >= {seller_id, "SELLER_002"}
    assert "PRIVATE_SELLER" not in seller_ids
    dashboard = client.get(f"/sellers/{seller_id}", headers=headers)
    assert dashboard.status_code == HTTPStatus.OK
    assert dashboard.json()["cases"] == [{"type": "logistics", "status": "담당자 검토"}]
    assert not dashboard.json().get("logs") and not dashboard.json().get("notifications")
    assert confidential not in dashboard.text
    history = client.get(f"/sellers/{seller_id}/validation-runs", headers=headers)
    assert history.status_code == HTTPStatus.OK
    assert history.json()[0]["status"] == "실패"
    assert confidential not in history.text

    for path in ("/sellers/PRIVATE_SELLER", "/sellers/PRIVATE_SELLER/validation-runs", f"/logs/{seller_id}",
                 f"/reports/{seller_id}", "/validation-runs", "/validation-runs/1"):
        assert client.get(path, headers=headers).status_code == HTTPStatus.FORBIDDEN
    for path, body in (
        (f"/validate/{seller_id}", None),
        (f"/demo/{seller_id}/reset", None),
        (f"/demo/{seller_id}/mode", {"mode": "normal"}),
        (f"/cases/{seller_id}/logistics/review", {"decision": "승인", "reviewer": "tester", "note": "sample"}),
        ("/reset", None),
    ):
        assert client.post(path, json=body, headers=headers).status_code == HTTPStatus.FORBIDDEN

    admin_headers = bearer_header(log_in(client, "admin", ADMIN_PASSWORD))
    assert confidential in client.get(f"/logs/{seller_id}", headers=admin_headers).text


def test_streamlit_signup_opens_the_dashboard_and_allows_login_after_logout(client, monkeypatch):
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
    page = AppTest.from_file(str(frontend / "app.py"), default_timeout=15).run()
    page.button(key="show_registration").click().run()
    assert not page.exception
    assert page.title[0].value == "회원가입"
    page.text_input(key="register_username").set_value("demo_viewer")
    page.text_input(key="register_password").set_value(VIEWER_PASSWORD)
    next(button for button in page.button if button.label == "가입하고 시작하기").click().run()
    assert not page.exception
    assert page.title[0].value == "통합 대시보드"
    assert len(page.selectbox[0].options) > 1
    assert not page.selectbox[0].disabled
    assert not any(button.label == "검증 및 복구 실행 →" for button in page.button)
    assert not any(button.key == "nav_시연 설정" for button in page.button)
    assert not any(button.key == "nav_처리 이력 및 알림" for button in page.button)

    page.selectbox[0].select_index(1).run()
    page.button(key="shortcut_검증 및 복구").click().run()
    assert not page.exception
    assert page.selectbox[0].value["id"] == "SELLER_002"
    assert "선택 셀러 검증 이력" in [heading.value for heading in page.subheader]
    assert not any(button.label == "검증 및 복구 실행 →" for button in page.button)

    next(button for button in page.button if button.label == "로그아웃").click().run()
    assert page.title[0].value == "로그인"
    page.text_input(key="login_username").set_value("demo_viewer")
    page.text_input(key="login_password").set_value(VIEWER_PASSWORD)
    next(button for button in page.button if button.label == "로그인").click().run()
    assert not page.exception
    assert page.title[0].value == "통합 대시보드"
