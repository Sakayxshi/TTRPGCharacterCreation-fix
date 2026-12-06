"""The website's backend.

Each logged-in user gets their own MariaDB connection, opened with their
own username and password. The backend never reads a table directly and
holds no extra rights: every request runs as that user, so the views,
procedures, DENY rules and the role decide what comes back, exactly as in
tests/security_tests.sh.

The password is used once, to open the connection, and then forgotten.
The browser only gets a random session token in an HttpOnly cookie.
"""

import os
import secrets
import threading
import time
from datetime import date, datetime
from pathlib import Path

import pymysql
from flask import Flask, abort, g, jsonify, request, send_from_directory

DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_NAME = "ttrpg_forge"
DB_SSL_CA = os.environ.get("DB_SSL_CA", "")              # our own CA; empty = TLS without checking the certificate
REGISTRAR_USER = os.environ.get("REGISTRAR_USER", "forge_registrar")
REGISTRAR_PASSWORD = os.environ.get("REGISTRAR_PASSWORD", "demo-registrar-2026")
SITE_DIR = Path(os.environ.get("SITE_DIR", Path(__file__).resolve().parent.parent))
SESSION_IDLE_SECONDS = int(os.environ.get("SESSION_IDLE_SECONDS", "1800"))
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
COOKIE = "tc_session"

app = Flask(__name__, static_folder=None)


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

def tls_options():
    """TLS is always on (every account REQUIREs it). With DB_SSL_CA the
    server's certificate and host name are checked against our own CA."""
    if DB_SSL_CA:
        return {"ssl_ca": DB_SSL_CA, "ssl_verify_cert": True, "ssl_verify_identity": True}
    return {"ssl": {"check_hostname": False}}


def connect(user, password):
    return pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=user, password=password,
        autocommit=True, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5, **tls_options(),
    )


class Session:
    def __init__(self, username, conn):
        self.username = username
        self.conn = conn
        self.lock = threading.Lock()
        self.last_used = time.monotonic()


SESSIONS = {}
SESSIONS_LOCK = threading.Lock()


def open_session(username, password):
    conn = connect(username, password)
    with conn.cursor() as cur:
        cur.execute("SET ROLE forge_user")       # the role is off until a session turns it on
    token = secrets.token_urlsafe(32)
    with SESSIONS_LOCK:
        SESSIONS[token] = Session(username, conn)
    return token


def close_session(token):
    with SESSIONS_LOCK:
        s = SESSIONS.pop(token, None)
    if s:
        try:
            s.conn.close()
        except Exception:
            pass


def drop_idle_sessions():
    now = time.monotonic()
    with SESSIONS_LOCK:
        idle = [t for t, s in SESSIONS.items() if now - s.last_used > SESSION_IDLE_SECONDS]
    for t in idle:
        close_session(t)


def current_session(required=True):
    drop_idle_sessions()
    token = request.cookies.get(COOKIE, "")
    s = SESSIONS.get(token)
    if s is None and required:
        abort(json_error(401, "Please log in again"))
    if s:
        s.last_used = time.monotonic()
        g.token = token
    return s


def run(sql, args=(), one=False):
    """Run one statement on the logged-in user's own connection."""
    s = current_session()
    with s.lock:
        try:
            with s.conn.cursor() as cur:
                cur.execute(sql, args)
                rows = cur.fetchall() if cur.description else []
                while cur.nextset():            # CALL returns an extra status result
                    pass
        except pymysql.err.OperationalError as e:
            if e.args and e.args[0] in (2006, 2013, 2055):   # connection lost
                close_session(g.token)
                abort(json_error(401, "Connection lost, please log in again"))
            raise
    rows = [clean(r) for r in rows]
    return (rows[0] if rows else None) if one else rows


def clean(row):
    return {k: (v.isoformat() if isinstance(v, (datetime, date)) else v) for k, v in row.items()}


def call(proc, *args):
    placeholders = ", ".join(["%s"] * len(args))
    return run(f"CALL {DB_NAME}.{proc}({placeholders})", args)


# ---------------------------------------------------------------------------
# Errors: show MariaDB's own message for rule violations, nothing internal
# ---------------------------------------------------------------------------

def json_error(status, message):
    resp = jsonify({"error": message})
    resp.status_code = status
    return resp


@app.errorhandler(pymysql.err.MySQLError)
def database_error(e):
    code = e.args[0] if e.args else 0
    message = e.args[1] if len(e.args) > 1 else str(e)
    if code == 1644:                       # SIGNAL from a procedure: a game rule
        return json_error(400, message)
    if code in (4025, 1062, 1452, 1265, 1366, 1406):   # CHECK, duplicate, foreign key, bad value
        return json_error(400, message)
    if code in (1142, 1143, 1370, 1227):  # refused by grants or DENY
        return json_error(403, message)
    app.logger.exception("database error")
    return json_error(500, "Database error")


def body():
    if not request.is_json:
        abort(json_error(415, "Send JSON"))
    return request.get_json(silent=True) or {}


@app.before_request
def same_origin_only():
    """Writes must come from this site (the cookie is also SameSite=Strict)."""
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
            abort(json_error(403, "Cross-site request refused"))


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# Logging in
# ---------------------------------------------------------------------------

LOGIN_ERRORS = {
    1045: (401, "Wrong username or password"),
    4150: (403, "Too many wrong passwords: this account is blocked until an admin unblocks it"),
    4151: (403, "This account is locked"),
}


def start_session(username, password):
    try:
        token = open_session(username, password)
    except pymysql.err.MySQLError as e:
        code = e.args[0] if e.args else 0
        status, message = LOGIN_ERRORS.get(code, (503, "Can't reach the database"))
        if code not in LOGIN_ERRORS:
            app.logger.warning("login failed: %s", e)
        return json_error(status, message)
    resp = jsonify({"username": username})
    resp.set_cookie(COOKIE, token, httponly=True, samesite="Strict", secure=COOKIE_SECURE, path="/")
    return resp


@app.post("/api/login")
def login():
    data = body()
    old = request.cookies.get(COOKIE)
    if old:
        close_session(old)
    return start_session(str(data.get("username", "")), str(data.get("password", "")))


@app.post("/api/signup")
def signup():
    """forge_registrar may only call register_user: it can't read anything."""
    data = body()
    username, password = str(data.get("username", "")), str(data.get("password", ""))
    try:
        conn = connect(REGISTRAR_USER, REGISTRAR_PASSWORD)
    except pymysql.err.MySQLError:
        app.logger.exception("registrar login failed")
        return json_error(503, "Sign-up is not available right now")
    try:
        with conn.cursor() as cur:
            cur.execute(f"CALL {DB_NAME}.register_user(%s, %s)", (username, password))
    except pymysql.err.MySQLError as e:
        code = e.args[0] if e.args else 0
        if code == 1644:
            return json_error(400, e.args[1])
        if code == 1396:                   # CREATE USER failed: the name is taken
            return json_error(400, "That username is taken")
        app.logger.exception("register_user failed")
        return json_error(500, "Sign-up failed")
    finally:
        conn.close()
    return start_session(username, password)


@app.post("/api/logout")
def logout():
    close_session(request.cookies.get(COOKIE, ""))
    resp = jsonify({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@app.get("/api/me")
def me():
    if current_session(required=False) is None:
        return jsonify(None)
    return jsonify(run(f"SELECT user_id, username, created_at FROM {DB_NAME}.me", one=True))


# ---------------------------------------------------------------------------
# Reading: only through the views
# ---------------------------------------------------------------------------

@app.get("/api/sessions")
def my_sessions():
    return jsonify(run(f"SELECT * FROM {DB_NAME}.my_sessions ORDER BY session_id"))


@app.get("/api/sessions/<int:session_id>/members")
def party_members(session_id):
    return jsonify(run(f"SELECT * FROM {DB_NAME}.party_members WHERE session_id = %s ORDER BY joined_at", (session_id,)))


@app.get("/api/sessions/<int:session_id>/characters")
def party_characters(session_id):
    return jsonify(run(f"SELECT * FROM {DB_NAME}.party_characters WHERE session_id = %s ORDER BY char_id", (session_id,)))


FULL_VIEWS = {"witcher": "full_witcher_characters", "vtm": "full_vtm_characters",
              "cyberpunk": "full_cyberpunk_characters"}


@app.get("/api/characters/<int:char_id>")
def full_character(char_id):
    """null when the views return no row: not your character and not your game."""
    base = run(f"SELECT game_type FROM {DB_NAME}.full_characters WHERE char_id = %s", (char_id,), one=True)
    if not base:
        return jsonify(None)
    view = FULL_VIEWS[base["game_type"]]
    return jsonify(run(f"SELECT * FROM {DB_NAME}.{view} WHERE char_id = %s", (char_id,), one=True))


@app.get("/api/characters/<int:char_id>/public")
def public_character(char_id):
    return jsonify(run(f"SELECT * FROM {DB_NAME}.party_characters WHERE char_id = %s", (char_id,), one=True))


DETAIL_VIEWS = {"witcher-skills": "full_witcher_skills", "vtm-skills": "full_vtm_skills",
                "vtm-disciplines": "full_vtm_disciplines", "cyberpunk-skills": "full_cyberpunk_skills"}


@app.get("/api/characters/<int:char_id>/<kind>")
def character_details(char_id, kind):
    view = DETAIL_VIEWS.get(kind) or abort(404)
    return jsonify(run(f"SELECT * FROM {DB_NAME}.{view} WHERE char_id = %s", (char_id,)))


# ---------------------------------------------------------------------------
# Writing: only through the procedures
# ---------------------------------------------------------------------------

def opt(v):
    return None if v in ("", None) else v


@app.post("/api/sessions")
def create_session():
    d = body()
    return jsonify(call("create_session", str(d.get("name", "")).strip(), d.get("game_type"))[0])


@app.post("/api/sessions/join")
def join_session():
    code = str(body().get("code", "")).strip().upper()
    row = call("join_session", code)[0]
    return jsonify({"session_id": row["session_id"], "join_code": code})


@app.post("/api/characters/witcher")
def create_witcher():
    c = body()
    st = c.get("stats", {})
    row = call("create_witcher_character", c.get("session_id"), c.get("name"), opt(c.get("age")),
               c.get("gender"), opt(c.get("lore")), c.get("race"), c.get("profession"),
               opt(c.get("homeland")), opt(c.get("social_standing")), opt(c.get("lifepath")),
               *[st.get(k) for k in ("int", "ref", "dex", "body", "spd", "emp", "cra", "will", "luck")],
               c.get("coin", 0))[0]
    return jsonify(row)


@app.post("/api/characters/vtm")
def create_vtm():
    c = body()
    a = c.get("attributes", {})
    row = call("create_vtm_character", c.get("session_id"), c.get("name"), opt(c.get("age")),
               c.get("gender"), opt(c.get("lore")), c.get("clan"), opt(c.get("concept")),
               opt(c.get("ambition")), opt(c.get("desire")), opt(c.get("sect")), opt(c.get("sire")),
               c.get("generation"), c.get("predator_type"), c.get("humanity"),
               *[a.get(k) for k in ("strength", "dexterity", "stamina", "charisma", "manipulation",
                                    "composure", "intelligence", "wits", "resolve")],
               opt(c.get("convictions")), opt(c.get("touchstones")), opt(c.get("advantages")),
               opt(c.get("flaws")))[0]
    return jsonify(row)


@app.post("/api/characters/cyberpunk")
def create_cyberpunk():
    c = body()
    st = c.get("stats", {})
    row = call("create_cyberpunk_character", c.get("session_id"), c.get("name"), c.get("handle"),
               bool(c.get("show_name")), bool(c.get("show_handle")), opt(c.get("age")),
               c.get("gender"), opt(c.get("lore")), c.get("role"),
               *[st.get(k) for k in ("int", "ref", "tech", "cool", "attr", "luck", "ma", "body", "emp")],
               opt(c.get("ethnicity")), opt(c.get("style")), opt(c.get("motivations")),
               opt(c.get("lifepath")), c.get("cash", 0))[0]
    return jsonify(row)


@app.post("/api/characters/<int:char_id>/witcher-skills")
def set_witcher_skill(char_id):
    d = body()
    call("set_witcher_skill", char_id, d.get("skill"), d.get("level"))
    return jsonify({"ok": True})


@app.post("/api/characters/<int:char_id>/vtm-skills")
def set_vtm_skill(char_id):
    d = body()
    call("set_vtm_skill", char_id, d.get("skill"), d.get("level"), opt(d.get("specialty")))
    return jsonify({"ok": True})


@app.post("/api/characters/<int:char_id>/vtm-disciplines")
def set_vtm_discipline(char_id):
    d = body()
    call("set_vtm_discipline", char_id, d.get("discipline"), d.get("level"))
    return jsonify({"ok": True})


@app.post("/api/characters/<int:char_id>/cyberpunk-skills")
def set_cyberpunk_skill(char_id):
    d = body()
    call("set_cyberpunk_skill", char_id, d.get("skill"), d.get("level"))
    return jsonify({"ok": True})


@app.post("/api/characters/<int:char_id>/lore-visible")
def set_lore_visible(char_id):
    call("set_lore_visible", char_id, bool(body().get("visible")))
    return jsonify({"ok": True})


@app.post("/api/characters/<int:char_id>/name-visibility")
def set_name_visibility(char_id):
    d = body()
    call("set_cyberpunk_visibility", char_id, bool(d.get("show_name")), bool(d.get("show_handle")))
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# The website itself: only the pages, styles and scripts, never sql/ or .env
# ---------------------------------------------------------------------------

PAGES = {"index.html", "lobby.html", "creator.html", "sheet.html"}


@app.get("/")
def home():
    return send_from_directory(SITE_DIR, "index.html")


@app.get("/<path:path>")
def static_files(path):
    if path in PAGES or (path.startswith(("css/", "js/")) and path.endswith((".css", ".js"))):
        return send_from_directory(SITE_DIR, path)
    abort(404)


if __name__ == "__main__":
    from waitress import serve
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    print(f"Serving on http://{host}:{port} (database {DB_HOST}:{DB_PORT})")
    serve(app, host=host, port=port, threads=8)
