"""Login and access control for the single-process NSP demo API."""

import hashlib
import json
import os
import re
import secrets
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from math import ceil
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr, field_validator

from backend import service


SESSION_TTL = 8 * 60 * 60
IDLE_TTL = 30 * 60
ATTEMPT_WINDOW = 60
MAX_FAILURES = 5
SIGNUP_LIMIT = 30
VIEWER_USERNAME = re.compile(r"[a-z0-9][a-z0-9_-]{2,31}", re.ASCII | re.IGNORECASE)
NO_STORE = {"Cache-Control": "no-store"}
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
router = APIRouter(prefix="/auth")


class Account(BaseModel):
    username: str
    role: Literal["admin", "seller", "viewer"]
    seller_id: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=1024)

    @field_validator("password")
    @classmethod
    def validate_password_encoding(cls, password):
        password.get_secret_value().encode("utf-8")
        return password


class RegistrationRequest(LoginRequest):
    password: SecretStr = Field(min_length=15, max_length=128)


class LoginResult(BaseModel):
    token: str
    token_type: Literal["bearer"] = "bearer"
    user: Account


@dataclass
class Session:
    account: Account
    expires_at: float
    idle_until: float


def unauthorized(detail="로그인이 필요합니다."):
    return HTTPException(401, detail, headers={**NO_STORE, "WWW-Authenticate": "Bearer"})


def digest(value):
    return hashlib.sha256(value.encode()).digest()


def auth_required():
    return os.getenv("NSP_AUTH_REQUIRED", "").lower() in {"true", "1", "yes"}


def viewer_password_hash(password, salt):
    # OWASP's 32 MiB scrypt configuration. The service caps concurrent hashes.
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3,
                          maxmem=64 * 1024**2, dklen=32).hex()


class LoginService:
    def __init__(self, passwords=None, *, registration_enabled=False, reserved_usernames=()):
        self.passwords = {username: digest(password) for username, password in (passwords or {}).items()}
        self.registration_enabled = registration_enabled
        self.reserved_usernames = {username.lower() for username in reserved_usernames} | {"admin"}
        self.dummy_password = secrets.token_bytes(32)
        self.sessions: dict[bytes, Session] = {}
        self.attempts: dict[str, tuple[float, int]] = {}
        self.next_attempt_cleanup = 0.0
        self.lock = Lock()
        self.password_slots = BoundedSemaphore(2)

    @classmethod
    def from_environment(cls, seller_ids):
        if not auth_required():
            return cls()
        admin_password = os.getenv("NSP_ADMIN_PASSWORD", "")
        if not admin_password.strip() or len(admin_password) > 1024:
            raise RuntimeError("Set NSP_ADMIN_PASSWORD to a non-empty password of up to 1024 characters.")
        try:
            seller_passwords = json.loads(os.getenv("NSP_SELLER_PASSWORDS", ""))
        except ValueError:
            seller_passwords = None
        if not isinstance(seller_passwords, dict) or not seller_passwords or any(
            username == "admin" or username not in seller_ids or len(username) > 128
            or not isinstance(password, str) or not password.strip() or len(password) > 1024
            for username, password in seller_passwords.items()
        ):
            raise RuntimeError("Set NSP_SELLER_PASSWORDS to a JSON object mapping existing seller IDs to passwords.")
        try:
            return cls({"admin": admin_password, **seller_passwords}, reserved_usernames=seller_ids,
                       registration_enabled=os.getenv("NSP_SIGNUP_ENABLED", "").lower() in {"true", "1", "yes"})
        except UnicodeEncodeError:
            raise RuntimeError("Set login passwords to valid UTF-8 text.") from None

    @property
    def enabled(self):
        return bool(self.passwords)

    @contextmanager
    def password_slot(self):
        if not self.password_slots.acquire(blocking=False):
            raise HTTPException(429, "요청이 너무 많습니다.", headers={**NO_STORE, "Retry-After": "2"})
        try:
            yield
        finally:
            self.password_slots.release()

    def claim_attempt(self, key, limit, detail):
        with self.lock:
            now = monotonic()
            if now >= self.next_attempt_cleanup:
                self.attempts = {name: attempt for name, attempt in self.attempts.items() if attempt[0] > now}
                self.next_attempt_cleanup = now + ATTEMPT_WINDOW
            deadline, attempts = self.attempts.get(key, (now + ATTEMPT_WINDOW, 0))
            if deadline <= now:
                deadline, attempts = now + ATTEMPT_WINDOW, 0
            if attempts >= limit:
                raise HTTPException(429, detail, headers={**NO_STORE, "Retry-After": str(ceil(deadline - now))})
            self.attempts[key] = (deadline, attempts + 1)

    def open_session(self, account):
        with self.lock:
            now = monotonic()
            self.sessions = {key: session for key, session in self.sessions.items()
                             if min(session.expires_at, session.idle_until) > now}
            token = secrets.token_urlsafe(32)
            self.sessions[digest(token)] = Session(account, now + SESSION_TTL, now + IDLE_TTL)
        return LoginResult(token=token, user=account)

    def register(self, data):
        if not self.registration_enabled:
            raise HTTPException(403, "현재 회원가입을 사용할 수 없습니다.", headers=NO_STORE)
        username = data.username.strip()
        password = data.password.get_secret_value()
        if not VIEWER_USERNAME.fullmatch(username) or not password.strip():
            raise HTTPException(422, "아이디와 비밀번호 형식을 확인하세요.", headers=NO_STORE)
        username = username.lower()
        with self.password_slot():
            self.claim_attempt("signup", SIGNUP_LIMIT, "회원가입 요청이 너무 많습니다.")
            if username not in self.reserved_usernames:
                salt = secrets.token_bytes(16)
                password_hash = viewer_password_hash(password, salt)
                with service.connect() as db:
                    created = db.execute(
                        "INSERT OR IGNORE INTO viewer_accounts(username,password_salt,password_hash) VALUES (?,?,?)",
                        (username, salt.hex(), password_hash),
                    ).rowcount
                if created:
                    return self.open_session(Account(username=username, role="viewer"))
        raise HTTPException(409, "사용할 수 없는 아이디입니다. 다른 아이디를 입력하세요.", headers=NO_STORE)

    def login(self, data):
        if not self.enabled:
            raise HTTPException(403, "이 환경에서는 로그인이 비활성화되어 있습니다.", headers=NO_STORE)
        username = data.username.strip()
        expected = self.passwords.get(username)
        viewer = None
        account = None
        normalized = username.lower()
        if expected is not None:
            account = Account(username=username, role="admin") if username == "admin" else Account(
                username=username, role="seller", seller_id=username)
        elif normalized not in self.reserved_usernames and VIEWER_USERNAME.fullmatch(username):
            with service.connect() as db:
                viewer = db.execute("SELECT password_salt,password_hash FROM viewer_accounts WHERE username=?",
                                    (normalized,)).fetchone()
            if viewer is not None:
                account = Account(username=normalized, role="viewer")
        key = f"login:{account.username}" if account is not None else "login:"
        password = data.password.get_secret_value()
        with self.password_slot() if viewer is not None else nullcontext():
            self.claim_attempt(key, MAX_FAILURES, "로그인 시도가 너무 많습니다.")
            if viewer is not None:
                candidate = viewer_password_hash(password, bytes.fromhex(viewer["password_salt"]))
                matched = secrets.compare_digest(candidate, viewer["password_hash"])
            else:
                matched = secrets.compare_digest(digest(password), expected or self.dummy_password)
        if not matched or account is None:
            raise unauthorized("아이디 또는 비밀번호가 일치하지 않습니다.")
        with self.lock:
            self.attempts.pop(key, None)
        return self.open_session(account)

    def account(self, credentials):
        if not self.enabled:
            return None
        if credentials is None:
            raise unauthorized()
        key = digest(credentials.credentials)
        with self.lock:
            now = monotonic()
            session = self.sessions.get(key)
            if session is not None and min(session.expires_at, session.idle_until) > now:
                session.idle_until = now + IDLE_TTL
                return session.account
            self.sessions.pop(key, None)
        raise unauthorized()

    def logout(self, credentials):
        if credentials is not None:
            with self.lock:
                self.sessions.pop(digest(credentials.credentials), None)


def current_account(request: Request, credentials: Credentials):
    return request.app.state.login.account(credentials)


CurrentAccount = Annotated[Account | None, Depends(current_account)]


def require_seller(seller_id: str, account: CurrentAccount):
    if account is not None and account.role == "seller" and account.seller_id != seller_id:
        raise HTTPException(403, "해당 셀러에 접근할 권한이 없습니다.")
    if is_viewer(account) and seller_id not in service.DEMO_SELLER_IDS:
        raise HTTPException(403, "해당 셀러에 접근할 권한이 없습니다.")


def is_viewer(account):
    return account is not None and account.role == "viewer"


def require_operator(account: CurrentAccount):
    if is_viewer(account):
        raise HTTPException(403, "판매자 또는 프로모션 담당자 권한이 필요합니다.")


def require_admin(account: CurrentAccount):
    if account is not None and account.role != "admin":
        raise HTTPException(403, "프로모션 담당자 권한이 필요합니다.")


@router.get("/config")
def config(request: Request):
    login_service = request.app.state.login
    return {"enabled": login_service.enabled, "registration_enabled": login_service.registration_enabled}


@router.post("/login")
def login(data: LoginRequest, request: Request, response: Response) -> LoginResult:
    response.headers.update(NO_STORE)
    return request.app.state.login.login(data)


@router.post("/register", status_code=201)
def register(data: RegistrationRequest, request: Request, response: Response) -> LoginResult:
    response.headers.update(NO_STORE)
    return request.app.state.login.register(data)


@router.get("/me")
def me(account: CurrentAccount, response: Response):
    if account is None:
        raise unauthorized()
    response.headers.update(NO_STORE)
    return account


@router.post("/logout", status_code=204)
def logout(request: Request, credentials: Credentials):
    request.app.state.login.logout(credentials)
    return Response(status_code=204, headers=NO_STORE)
