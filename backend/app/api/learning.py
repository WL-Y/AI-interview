"""Same-origin account, review history and notebook endpoints."""
from collections import deque
import re
from threading import Lock
import time
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, SecretStr
from starlette.requests import HTTPConnection

from app.core.config import settings
from app.services.interview_flow import SessionError
from app.services.learning import LOGIN_SECONDS, learning_store
from app.services.question_bank import catalogue

COOKIE = "practice_login"
_attempts: dict[str, deque] = {}
_attempt_lock = Lock()


def guard(request: Request):
    if request.method != "GET" and request.headers.get("x-interview-client") != "web":
        raise SessionError("请从本站提交操作", 403)


router = APIRouter(dependencies=[Depends(guard)])


def identify(connection: HTTPConnection) -> str:
    token = connection.cookies.get(COOKIE)
    return learning_store().identify(token) if token else ""


def current(request: Request) -> str:
    uid = identify(request)
    if not uid or request.headers.get("x-learner-id", uid) != uid:
        raise SessionError("登录状态已变更，请刷新页面后重新登录", 401)
    return uid


class Credentials(BaseModel):
    username: str
    password: SecretStr


class Profile(BaseModel):
    display_name: str
    target_role: str = ""


class Mark(BaseModel):
    state: Literal["pending", "mastered", "remove"]


def throttle(request: Request):
    # Bound password hashing for the single-process app. The peer can be a shared proxy.
    peer = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _attempt_lock:
        for name in list(_attempts):
            times = _attempts[name]
            while times and now - times[0] >= 60:
                times.popleft()
            if not times:
                del _attempts[name]
        hits = _attempts.setdefault(peer, deque())
        if len(hits) >= 20:
            raise SessionError("登录操作过于频繁，请稍后重试", 429)
        hits.append(now)


def authenticate(credentials: Credentials, request: Request, response: Response, register: bool):
    username = credentials.username.strip()
    password = credentials.password.get_secret_value()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,24}", username):
        raise SessionError("用户名需为 3 到 24 位英文字母、数字、下划线或短横线", 400)
    if not 10 <= len(password) <= 128 or not password.strip():
        raise SessionError("密码需为 10 到 128 个字符，不能全为空格", 400)
    throttle(request)
    profile, token = learning_store().authenticate(username, password, register, request.cookies.get(COOKIE, ""))
    response.set_cookie(COOKIE, token, httponly=True, secure=settings.secure_cookies or request.url.scheme == "https",
                        samesite="strict", path="/api", max_age=LOGIN_SECONDS)
    return profile


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request, response: Response):
    return authenticate(body, request, response, True)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    return authenticate(body, request, response, False)


@router.post("/logout")
def logout(request: Request, response: Response):
    if request.cookies.get(COOKIE):
        learning_store().logout(request.cookies[COOKIE])
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    uid = identify(request)
    return learning_store().profile(uid) if uid else None


@router.patch("/me")
def edit(body: Profile, uid: str = Depends(current)):
    name = body.display_name.strip()
    if not 1 <= len(name) <= 20 or (body.target_role and body.target_role not in {q.role for q in catalogue().values()}):
        raise SessionError("请填写 1 到 20 字的昵称并选择有效岗位", 400)
    return learning_store().edit(uid, name, body.target_role)


@router.get("/overview")
def overview(uid: str = Depends(current)):
    return learning_store().overview(uid)


@router.get("/training")
def training(uid: str = Depends(current)):
    return learning_store().training(uid)


@router.get("/reports/{sid}")
def report(sid: str, uid: str = Depends(current)):
    return learning_store().report(uid, sid)


@router.delete("/reports/{sid}")
def remove(sid: str, uid: str = Depends(current)):
    learning_store().remove(uid, sid)
    return {"ok": True}


@router.put("/reports/{sid}/answers/{qid}")
def mark(sid: str, qid: str, body: Mark, uid: str = Depends(current)):
    learning_store().mark(uid, sid, qid, body.state)
    return {"ok": True}
