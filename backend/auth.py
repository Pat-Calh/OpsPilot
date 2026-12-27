"""Local operator accounts. Collector tokens never grant dashboard access."""
import getpass
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from threading import Lock

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .storage import connect

ROLES = ("viewer", "operator", "admin")
TTL = 8 * 3600
NAME = re.compile(r"[a-z][a-z0-9_-]{2,31}")


def initialize(db):
    # Additive migration preserves earlier incidents and their anonymous history.
    db.execute("""CREATE TABLE IF NOT EXISTS users(
        username TEXT PRIMARY KEY, password BLOB NOT NULL, role TEXT NOT NULL
        CHECK(role IN ('viewer','operator','admin')), enabled INTEGER NOT NULL DEFAULT 1)""")
    db.execute("""CREATE TABLE IF NOT EXISTS sessions(
        digest BLOB PRIMARY KEY, username TEXT NOT NULL REFERENCES users(username),
        expires INTEGER NOT NULL)""")
    if "actor" not in {r["name"] for r in db.execute("PRAGMA table_info(audit)")}:
        db.execute("ALTER TABLE audit ADD COLUMN actor TEXT")


def password_hash(password, salt=None):
    # Each password gets its own random salt. Store the salt with the derived key.
    salt = salt or secrets.token_bytes(16)
    return salt + hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3,
                                 maxmem=64 * 1024 * 1024)


def valid(name, password):
    return (isinstance(name, str) and NAME.fullmatch(name) and
            isinstance(password, str) and 15 <= len(password) <= 128)


def bootstrap(path, name, password):
    if not valid(name, password):
        raise ValueError("Use a lowercase username (3–32 characters) and 15–128 character password.")
    with connect(path, write=True) as db:
        if db.execute("SELECT 1 FROM users").fetchone():
            raise ValueError("An administrator already exists.")
        db.execute("INSERT INTO users VALUES(?,?,'admin',1)", (name, password_hash(password)))


def digest(request):
    token = request.cookies.get(request.app.state.cookie, "")
    return hashlib.sha256(token.encode()).digest()


def check_browser(request):
    # A custom header blocks cross-site form submissions. No cross-origin API access.
    if request.method != "GET" and request.headers.get("x-opspilot") != "1":
        raise HTTPException(403, "Missing browser header")
    origin = request.headers.get("origin")
    if origin and origin != "http://" + request.headers.get("host", ""):
        raise HTTPException(403, "Unexpected origin")


def require(db, request, roles=ROLES):
    # Read permissions inside the same transaction as the protected operation.
    row = db.execute("""SELECT username,role,expires FROM sessions JOIN users USING(username)
        WHERE digest=? AND enabled=1 AND expires>?""", (digest(request), time.time())).fetchone()
    if not row:
        raise HTTPException(401, "Sign in required")
    if row["role"] not in roles:
        raise HTTPException(403, "Permission denied")
    return dict(row)


def install(app, path, mode, local=None):
    cookie = app.state.cookie = "opspilot_" + mode
    failures = []
    lock = Lock()

    # Validation errors normally echo input. Keep submitted passwords out of responses.
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({"detail": "Invalid request"}, 422)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.url.path not in (
                "/api/health", "/api/v1/telemetry"):
            try:
                if local:
                    local(request)
                elif request.url.hostname not in ("localhost", "127.0.0.1", "testserver"):
                    raise HTTPException(403, "Unexpected host")
                check_browser(request)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, exc.status_code)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get("/api/session")
    def session(request: Request):
        with connect(path) as db:
            if not db.execute("SELECT 1 FROM users").fetchone():
                return {"setup": True}
            return require(db, request)

    @app.post("/api/login")
    def login(request: Request, response: Response, body: dict):
        name, password = body.get("username"), body.get("password")
        # A single local lab has one shared login budget. Bound concurrent scrypt work.
        with lock:
            now = time.monotonic()
            failures[:] = [t for t in failures if now-t < 60]
            if len(failures) >= 10:
                raise HTTPException(429, "Too many attempts. Wait one minute.")
            with connect(path) as db:
                row = db.execute("SELECT password FROM users WHERE username=? AND enabled=1",
                                 (name if isinstance(name, str) else "",)).fetchone()
            stored = row[0] if row else bytes(80)
            candidate = password_hash(password if valid(name, password) else "", stored[:16])
            if not hmac.compare_digest(candidate, stored) or not row:
                failures.append(now)
                raise HTTPException(401, "Invalid username or password")
        token = secrets.token_urlsafe(32)
        expires = int(time.time()) + TTL
        with connect(path, write=True) as db:
            user = db.execute("SELECT username,role FROM users WHERE username=? AND enabled=1 AND password=?",
                              (name, stored)).fetchone()
            if not user:
                raise HTTPException(401, "Sign in again")
            db.execute("DELETE FROM sessions WHERE expires<=? OR digest=?", (time.time(), digest(request)))
            db.execute("INSERT INTO sessions VALUES(?,?,?)",
                       (hashlib.sha256(token.encode()).digest(), name, expires))
        response.set_cookie(cookie, token, max_age=TTL, httponly=True, samesite="strict", path="/api")
        return dict(user, expires=expires)

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        with connect(path, write=True) as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (digest(request),))
        response.delete_cookie(cookie, path="/api")
        return {"ok": True}

    @app.get("/api/users")
    def users(request: Request):
        with connect(path) as db:
            db.execute("BEGIN")
            require(db, request, ("admin",))
            return [dict(r) for r in db.execute("SELECT username,role,enabled FROM users ORDER BY username")]

    @app.post("/api/users", status_code=201)
    def create(request: Request, body: dict):
        with connect(path) as db:
            require(db, request, ("admin",))
        name, password, role = body.get("username"), body.get("password"), body.get("role")
        if not valid(name, password) or role not in ROLES:
            raise HTTPException(422, "Check username, password length and role")
        hashed = password_hash(password)
        with connect(path, write=True) as db:
            require(db, request, ("admin",))
            if not db.execute("INSERT OR IGNORE INTO users VALUES(?,?,?,1)", (name, hashed, role)).rowcount:
                raise HTTPException(409, "Username already exists")
        return {"username": name}

    @app.patch("/api/users/{name}")
    def update(name: str, request: Request, body: dict):
        with connect(path, write=True) as db:
            actor = require(db, request, ("admin",))
            # No administrator can disable or demote their own account.
            if name == actor["username"]:
                raise HTTPException(409, "Cannot change your own access")
            if body.get("role") not in ROLES or type(body.get("enabled")) is not bool:
                raise HTTPException(422, "Invalid role or account state")
            if not db.execute("UPDATE users SET role=?,enabled=? WHERE username=?",
                              (body["role"], body["enabled"], name)).rowcount:
                raise HTTPException(404, "Unknown account")
            db.execute("DELETE FROM sessions WHERE username=?", (name,))
        return {"ok": True}


if __name__ == "__main__":
    import argparse
    import sqlite3
    parser = argparse.ArgumentParser(description="Create the first administrator after starting the server")
    parser.add_argument("--lab", action="store_true")
    args = parser.parse_args()
    path = Path(os.environ["OPSPILOT_LAB_DB"] if args.lab else
                os.getenv("OPSPILOT_DB", Path(__file__).parent / "data" / "opspilot.sqlite3"))
    if not path.is_file():
        raise SystemExit("Start the server first.")
    name = input("Admin username (lowercase): ")
    password = getpass.getpass("Password (15–128 characters): ")
    if password != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords differ.")
    try:
        bootstrap(path, name, password)
    except (ValueError, sqlite3.Error) as exc:
        raise SystemExit(str(exc))
    print("Administrator created. Sign in through the dashboard.")
