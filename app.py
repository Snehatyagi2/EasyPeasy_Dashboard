from flask import Flask, render_template, request, jsonify, send_file, session, redirect, url_for
import sqlite3
import csv
import io
import os
import math
import secrets
import time
from datetime import datetime, date, timedelta
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import pandas as pd
import numpy as np
from scipy import stats

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

app = Flask(__name__)
ENV = os.environ.get("FLASK_ENV", "development").lower()
IS_PRODUCTION = ENV == "production" or os.environ.get("RENDER") == "true"
DEFAULT_DEV_SECRET = "edutrack-dev-secret-change-before-deploy"

secret_key = os.environ.get("SECRET_KEY")
if IS_PRODUCTION and not secret_key:
    raise RuntimeError("SECRET_KEY must be set in production.")

app.secret_key = secret_key or DEFAULT_DEV_SECRET
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=1024 * 1024,
)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DB = os.environ.get("DATABASE_PATH", "data/school.db")
DB_BACKEND = "postgres" if DATABASE_URL else "sqlite"
LOGIN_ATTEMPTS = {}
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_ATTEMPTS = 8

# ─────────────────────────────────────────────────────────────
# TEACHER CREDENTIALS  ← change before deploying!
# ─────────────────────────────────────────────────────────────
TEACHER_USERNAME = os.environ.get("TEACHER_USER", "teacher")
TEACHER_PASSWORD = os.environ.get("TEACHER_PASS")
TEACHER_PASS_HASH = os.environ.get("TEACHER_PASS_HASH")
if IS_PRODUCTION and not (TEACHER_PASSWORD or TEACHER_PASS_HASH):
    raise RuntimeError("Set TEACHER_PASS_HASH or TEACHER_PASS in production.")
if not IS_PRODUCTION and not (TEACHER_PASSWORD or TEACHER_PASS_HASH):
    TEACHER_PASSWORD = "admin123"

# ─────────────────────────────────────────────────────────────
# DATABASE
# ─────────────────────────────────────────────────────────────
class DatabaseConnection:
    def __init__(self, conn, backend):
        self.conn = conn
        self.backend = backend

    def execute(self, sql, params=()):
        if self.backend == "postgres":
            sql = sql.replace("datetime('now')", "CURRENT_TIMESTAMP")
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, params)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def get_db():
    if DB_BACKEND == "postgres":
        if psycopg is None:
            raise RuntimeError("psycopg is required when DATABASE_URL is set.")
        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        return DatabaseConnection(conn, "postgres")

    db_dir = os.path.dirname(DB)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return DatabaseConnection(conn, "sqlite")

def init_db():
    conn = get_db()
    if DB_BACKEND == "postgres":
        schema = '''
        CREATE TABLE IF NOT EXISTS students (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            grade TEXT NOT NULL,
            contact TEXT,
            enrollment_date TEXT NOT NULL,
            access_code TEXT UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS attendance (
            id SERIAL PRIMARY KEY,
            student_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
            UNIQUE(student_id, date)
        );
        CREATE TABLE IF NOT EXISTS performance (
            id SERIAL PRIMARY KEY,
            student_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            rating INTEGER NOT NULL,
            comment TEXT,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS fees (
            id SERIAL PRIMARY KEY,
            student_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            date TEXT NOT NULL,
            status TEXT NOT NULL,
            due_date TEXT,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','teacher')),
            full_name TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id SERIAL PRIMARY KEY,
            actor_role TEXT,
            actor_user_id INTEGER,
            actor_name TEXT,
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            details TEXT,
            ip_address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        '''
        for statement in schema.split(";"):
            if statement.strip():
                conn.execute(statement)
    else:
        conn.conn.executescript('''
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            grade TEXT NOT NULL,
            contact TEXT,
            enrollment_date TEXT NOT NULL,
            access_code TEXT UNIQUE,
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
            UNIQUE(student_id, date)
        );
        CREATE TABLE IF NOT EXISTS performance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            rating INTEGER NOT NULL,
            comment TEXT,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS fees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            date TEXT NOT NULL,
            status TEXT NOT NULL,
            due_date TEXT,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','teacher')),
            full_name TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_role TEXT,
            actor_user_id INTEGER,
            actor_name TEXT,
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            details TEXT,
            ip_address TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );
    ''')
    # Migration: add access_code column if upgrading from old DB
    try:
        if DB_BACKEND == "postgres":
            conn.execute("ALTER TABLE students ADD COLUMN IF NOT EXISTS access_code TEXT UNIQUE")
        else:
            conn.execute("ALTER TABLE students ADD COLUMN access_code TEXT UNIQUE")
        conn.commit()
    except Exception:
        conn.rollback()
        pass
    ensure_default_admin(conn)
    conn.commit()
    conn.close()

# ─────────────────────────────────────────────────────────────
# AUTH HELPERS
# ─────────────────────────────────────────────────────────────
def is_teacher():
    return session.get("role") in ("teacher", "admin")

def is_admin():
    return session.get("role") == "admin"

def is_student():
    return session.get("role") == "student"

def logged_in():
    return session.get("role") in ("teacher", "admin", "student")

def current_student_id():
    return session.get("student_id") if is_student() else None

def require_teacher(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_teacher():
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Unauthorized — teacher only"}), 403
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated

def require_admin(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_admin():
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Unauthorized - admin only"}), 403
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated

def require_login(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not logged_in():
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Not logged in"}), 401
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated

def student_can_view(sid):
    if is_teacher(): return True
    if is_student() and current_student_id() == int(sid): return True
    return False

def generate_access_code():
    return "EDU-" + secrets.token_hex(3).upper()

def generate_unique_access_code(conn):
    for _ in range(10):
        code = generate_access_code()
        exists = conn.execute("SELECT 1 FROM students WHERE access_code=?", (code,)).fetchone()
        if not exists:
            return code
    raise RuntimeError("Could not generate a unique access code.")

def insert_and_get_id(conn, sql, params):
    if conn.backend == "postgres":
        row = conn.execute(f"{sql} RETURNING id", params).fetchone()
        return row["id"]
    cur = conn.execute(sql, params)
    return cur.lastrowid

def upsert_attendance(conn, student_id, day, status, ignore=False):
    if conn.backend == "postgres":
        conflict = "DO NOTHING" if ignore else "DO UPDATE SET status=EXCLUDED.status"
        conn.execute(
            "INSERT INTO attendance (student_id, date, status) VALUES (?,?,?) "
            f"ON CONFLICT (student_id, date) {conflict}",
            (student_id, day, status))
    elif ignore:
        conn.execute(
            "INSERT OR IGNORE INTO attendance (student_id, date, status) VALUES (?,?,?)",
            (student_id, day, status))
    else:
        conn.execute(
            "INSERT OR REPLACE INTO attendance (student_id, date, status) VALUES (?,?,?)",
            (student_id, day, status))

def is_integrity_error(exc):
    if isinstance(exc, sqlite3.IntegrityError):
        return True
    return psycopg is not None and isinstance(exc, psycopg.IntegrityError)

def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}

def clean_text(value, max_len=120):
    value = str(value or "").strip()
    return value[:max_len]

def clean_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

def public_user(row):
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "full_name": row["full_name"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }

def valid_iso_date(value):
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False

def teacher_password_matches(password):
    password = password or ""
    if TEACHER_PASS_HASH:
        return check_password_hash(TEACHER_PASS_HASH, password)
    return secrets.compare_digest(password, TEACHER_PASSWORD or "")

def ensure_default_admin(conn):
    user_count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if user_count:
        return
    password = os.environ.get("ADMIN_PASS") or TEACHER_PASSWORD
    password_hash = os.environ.get("ADMIN_PASS_HASH") or TEACHER_PASS_HASH
    if not password_hash:
        password_hash = generate_password_hash(password or "admin123")
    conn.execute(
        "INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
        (os.environ.get("ADMIN_USER", TEACHER_USERNAME), password_hash, "admin", "Administrator"))

def find_staff_user(username):
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE LOWER(username)=LOWER(?) AND active=1",
        (username,)).fetchone()
    conn.close()
    return user

def audit_log(action, entity_type=None, entity_id=None, details=""):
    try:
        conn = get_db()
        conn.execute(
            "INSERT INTO audit_logs (actor_role, actor_user_id, actor_name, action, entity_type, entity_id, details, ip_address) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                session.get("role"),
                session.get("user_id"),
                session.get("name"),
                action,
                entity_type,
                str(entity_id) if entity_id is not None else None,
                clean_text(details, 500),
                request.remote_addr,
            ))
        conn.commit()
        conn.close()
    except Exception:
        pass

def login_is_rate_limited(key):
    now = time.time()
    attempts = [t for t in LOGIN_ATTEMPTS.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
    LOGIN_ATTEMPTS[key] = attempts
    return len(attempts) >= LOGIN_MAX_ATTEMPTS

def record_failed_login(key):
    LOGIN_ATTEMPTS.setdefault(key, []).append(time.time())

@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response

# ─────────────────────────────────────────────────────────────
# DATA SCIENCE ENGINE
# ─────────────────────────────────────────────────────────────
def compute_analytics(student_id):
    conn = get_db()
    att_rows = conn.execute(
        "SELECT date, status FROM attendance WHERE student_id=? ORDER BY date", (student_id,)).fetchall()
    perf_rows = conn.execute(
        "SELECT date, rating FROM performance WHERE student_id=? ORDER BY date", (student_id,)).fetchall()
    conn.close()

    result = {
        "attendance_pct": 0, "avg_rating": 0, "trend": "neutral",
        "correlation": None, "at_risk": False, "risk_reasons": [],
        "predicted_rating": None, "streak": 0, "streak_type": "none",
        "monthly_attendance": {}, "rating_ma": [],
    }
    if not att_rows and not perf_rows:
        return result

    if att_rows:
        df_att = pd.DataFrame(att_rows, columns=["date", "status"])
        df_att["date"] = pd.to_datetime(df_att["date"])
        total = len(df_att)
        present = (df_att["status"] == "Present").sum()
        result["attendance_pct"] = round(present / total * 100, 1) if total else 0
        df_att["month"] = df_att["date"].dt.to_period("M")
        monthly = df_att.groupby("month").apply(
            lambda g: round((g["status"] == "Present").sum() / len(g) * 100, 1)).to_dict()
        result["monthly_attendance"] = {str(k): v for k, v in monthly.items()}
        statuses = df_att.sort_values("date")["status"].tolist()
        streak = 1
        for i in range(len(statuses) - 1, 0, -1):
            if statuses[i] == statuses[i - 1]: streak += 1
            else: break
        result["streak"] = streak
        result["streak_type"] = statuses[-1] if statuses else "none"
        if result["attendance_pct"] < 60:
            result["at_risk"] = True
            result["risk_reasons"].append(f"Low attendance ({result['attendance_pct']}%)")

    if perf_rows:
        df_perf = pd.DataFrame(perf_rows, columns=["date", "rating"])
        df_perf["date"] = pd.to_datetime(df_perf["date"])
        df_perf = df_perf.sort_values("date")
        result["avg_rating"] = round(df_perf["rating"].mean(), 2)
        last = df_perf.tail(10)
        if len(last) >= 3:
            x = np.arange(len(last))
            slope, _, _, _, _ = stats.linregress(x, last["rating"].values)
            if slope > 0.1: result["trend"] = "improving"
            elif slope < -0.1:
                result["trend"] = "declining"
                result["at_risk"] = True
                result["risk_reasons"].append("Performance declining")
        df_perf["ma"] = df_perf["rating"].rolling(3, min_periods=1).mean().round(2)
        result["rating_ma"] = df_perf[["date", "ma"]].assign(
            date=df_perf["date"].dt.strftime("%Y-%m-%d")).to_dict("records")
        if len(df_perf) >= 3:
            x = np.arange(len(df_perf))
            slope, intercept, _, _, _ = stats.linregress(x, df_perf["rating"].values)
            result["predicted_rating"] = round(min(max(intercept + slope * len(df_perf), 1), 5), 2)

    if att_rows and perf_rows:
        df_att2 = pd.DataFrame(att_rows, columns=["date", "status"])
        df_att2["present"] = (df_att2["status"] == "Present").astype(int)
        df_perf2 = pd.DataFrame(perf_rows, columns=["date", "rating"])
        merged = pd.merge(df_att2[["date", "present"]], df_perf2, on="date")
        if len(merged) >= 3:
            r, _ = stats.pearsonr(merged["present"], merged["rating"])
            result["correlation"] = round(r, 3) if not math.isnan(r) else None

    return result


def get_class_analytics():
    conn = get_db()
    students = conn.execute("SELECT id FROM students").fetchall()
    conn.close()
    at_risk, top = [], []
    for s in students:
        sid = s["id"]
        a = compute_analytics(sid)
        conn = get_db()
        name = conn.execute("SELECT name, grade FROM students WHERE id=?", (sid,)).fetchone()
        conn.close()
        info = {"id": sid, "name": name["name"], "grade": name["grade"], **a}
        if a["at_risk"]: at_risk.append(info)
        if a["avg_rating"] >= 4: top.append(info)
    return {"at_risk": at_risk, "top": sorted(top, key=lambda x: -x["avg_rating"])}

# ─────────────────────────────────────────────────────────────
# AUTH ROUTES
# ─────────────────────────────────────────────────────────────
@app.route("/")
def root():
    if not logged_in():
        return redirect(url_for("login_page"))
    if is_teacher():
        return redirect(url_for("index"))
    return redirect(url_for("student_page", sid=current_student_id()))

@app.route("/login")
def login_page():
    if logged_in():
        return redirect(url_for("root"))
    return render_template("login.html")

@app.route("/privacy")
def privacy_page():
    return render_template("privacy.html")

@app.route("/manifest.json")
def pwa_manifest():
    return send_file("static/manifest.json", mimetype="application/manifest+json")

@app.route("/sw.js")
def pwa_service_worker():
    resp = send_file("static/sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp

@app.route("/api/auth/login", methods=["POST"])
def do_login():
    d = json_body()
    role = d.get("role")
    limiter_key = f"{request.remote_addr}:{role}:{clean_text(d.get('username') or d.get('access_code'), 80).lower()}"
    if login_is_rate_limited(limiter_key):
        return jsonify({"error": "Too many failed attempts. Please wait and try again."}), 429

    if role == "teacher":
        username = clean_text(d.get("username"), 80)
        user = find_staff_user(username)
        if user and check_password_hash(user["password_hash"], d.get("password") or ""):
            session.clear()
            session.permanent = True
            session["role"] = user["role"]
            session["user_id"] = user["id"]
            session["name"] = user["full_name"]
            audit_log("login", "user", user["id"])
            return jsonify({"ok": True, "redirect": "/dashboard"})
        username_ok = secrets.compare_digest(username, TEACHER_USERNAME)
        if username_ok and teacher_password_matches(d.get("password")):
            session.clear()
            session.permanent = True
            session["role"] = "admin"
            session["name"] = "Administrator"
            audit_log("login", "legacy_teacher", username)
            return jsonify({"ok": True, "redirect": "/dashboard"})
        record_failed_login(limiter_key)
        return jsonify({"error": "Invalid username or password"}), 401
    elif role == "student":
        code = d.get("access_code", "").strip().upper()
        if not code.startswith("EDU-") or len(code) > 16:
            record_failed_login(limiter_key)
            return jsonify({"error": "Invalid access code. Ask your teacher for the correct code."}), 401
        conn = get_db()
        student = conn.execute(
            "SELECT id, name FROM students WHERE UPPER(access_code)=?", (code,)).fetchone()
        conn.close()
        if student:
            session.clear()
            session.permanent = True
            session["role"] = "student"
            session["student_id"] = student["id"]
            session["name"] = student["name"]
            return jsonify({"ok": True, "redirect": f"/student/{student['id']}"})
        record_failed_login(limiter_key)
        return jsonify({"error": "Invalid access code. Ask your teacher for the correct code."}), 401
    return jsonify({"error": "Invalid role"}), 400

@app.route("/api/auth/logout", methods=["POST"])
def logout():
    if logged_in():
        audit_log("logout", "session", session.get("user_id") or session.get("student_id"))
    session.clear()
    return jsonify({"ok": True})

@app.route("/api/auth/me")
def me():
    if not logged_in():
        return jsonify({"logged_in": False})
    return jsonify({
        "logged_in": True,
        "role": session["role"],
        "name": session.get("name"),
        "user_id": session.get("user_id"),
        "student_id": session.get("student_id"),
    })

@app.route("/api/auth/change-password", methods=["POST"])
@require_teacher
def change_password():
    if not session.get("user_id"):
        return jsonify({"error": "Password changes are available for named staff accounts only."}), 400
    d = json_body()
    current_password = d.get("current_password") or ""
    new_password = d.get("new_password") or ""
    if len(new_password) < 10:
        return jsonify({"error": "New password must be at least 10 characters."}), 400
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
    if not user or not check_password_hash(user["password_hash"], current_password):
        conn.close()
        return jsonify({"error": "Current password is incorrect."}), 401
    conn.execute(
        "UPDATE users SET password_hash=?, updated_at=datetime('now') WHERE id=?",
        (generate_password_hash(new_password), user["id"]))
    conn.commit()
    conn.close()
    audit_log("change_password", "user", user["id"])
    return jsonify({"ok": True})

@app.route("/healthz")
def healthz():
    try:
        conn = get_db()
        conn.execute("SELECT 1")
        conn.close()
        return jsonify({"ok": True})
    except Exception:
        return jsonify({"ok": False}), 500

# STAFF USERS / AUDIT
@app.route("/api/users", methods=["GET"])
@require_admin
def list_users():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, username, role, full_name, active, created_at, updated_at FROM users ORDER BY username"
    ).fetchall()
    conn.close()
    return jsonify([public_user(r) for r in rows])

@app.route("/api/users", methods=["POST"])
@require_admin
def create_user():
    d = json_body()
    username = clean_text(d.get("username"), 80).lower()
    full_name = clean_text(d.get("full_name"), 120)
    role = clean_text(d.get("role"), 20)
    password = d.get("password") or ""
    if not username or not full_name or role not in ("admin", "teacher") or len(password) < 10:
        return jsonify({"error": "Username, full name, role, and a 10+ character password are required."}), 400
    conn = get_db()
    try:
        user_id = insert_and_get_id(conn,
            "INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
            (username, generate_password_hash(password), role, full_name))
        conn.commit()
    except Exception as exc:
        conn.close()
        if is_integrity_error(exc):
            return jsonify({"error": "Username already exists."}), 409
        raise
    row = conn.execute(
        "SELECT id, username, role, full_name, active, created_at, updated_at FROM users WHERE id=?",
        (user_id,)).fetchone()
    conn.close()
    audit_log("create_user", "user", user_id, f"role={role}")
    return jsonify({"ok": True, "user": public_user(row)}), 201

@app.route("/api/users/<int:user_id>", methods=["PUT"])
@require_admin
def update_user(user_id):
    d = json_body()
    full_name = clean_text(d.get("full_name"), 120)
    role = clean_text(d.get("role"), 20)
    active = 1 if bool(d.get("active", True)) else 0
    if not full_name or role not in ("admin", "teacher"):
        return jsonify({"error": "Full name and valid role are required."}), 400
    if user_id == session.get("user_id") and (role != "admin" or not active):
        return jsonify({"error": "You cannot remove your own active admin access."}), 400
    conn = get_db()
    conn.execute(
        "UPDATE users SET full_name=?, role=?, active=?, updated_at=datetime('now') WHERE id=?",
        (full_name, role, active, user_id))
    conn.commit()
    row = conn.execute(
        "SELECT id, username, role, full_name, active, created_at, updated_at FROM users WHERE id=?",
        (user_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "Not found"}), 404
    audit_log("update_user", "user", user_id, f"role={role};active={active}")
    return jsonify({"ok": True, "user": public_user(row)})

@app.route("/api/users/<int:user_id>/password", methods=["PUT"])
@require_admin
def admin_set_user_password(user_id):
    d = json_body()
    password = d.get("password") or ""
    if len(password) < 10:
        return jsonify({"error": "Password must be at least 10 characters."}), 400
    conn = get_db()
    cur = conn.execute(
        "UPDATE users SET password_hash=?, updated_at=datetime('now') WHERE id=?",
        (generate_password_hash(password), user_id))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return jsonify({"error": "Not found"}), 404
    audit_log("admin_set_password", "user", user_id)
    return jsonify({"ok": True})

@app.route("/api/audit-logs", methods=["GET"])
@require_admin
def audit_logs():
    limit = min(clean_int(request.args.get("limit")) or 100, 500)
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM audit_logs ORDER BY created_at DESC, id DESC LIMIT ?",
        (limit,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

# ─────────────────────────────────────────────────────────────
# PAGE ROUTES
# ─────────────────────────────────────────────────────────────
@app.route("/dashboard")
def index():
    if not is_teacher():
        return redirect(url_for("login_page"))
    return render_template("index.html")

@app.route("/student/<int:sid>")
@require_login
def student_page(sid):
    if not student_can_view(sid):
        return redirect(url_for("root"))
    return render_template("student.html", student_id=sid)

# ─────────────────────────────────────────────────────────────
# STUDENTS API
# ─────────────────────────────────────────────────────────────
@app.route("/api/students", methods=["GET"])
@require_teacher
def get_students():
    q = request.args.get("q", "").strip()
    grade = request.args.get("grade", "").strip()
    conn = get_db()
    query = "SELECT * FROM students WHERE 1=1"
    params = []
    if q:
        query += " AND name LIKE ?"
        params.append(f"%{q}%")
    if grade:
        query += " AND grade=?"
        params.append(grade)
    rows = conn.execute(query + " ORDER BY name", params).fetchall()
    conn.close()
    students = []
    for r in rows:
        a = compute_analytics(r["id"])
        students.append({
            "id": r["id"], "name": r["name"], "grade": r["grade"],
            "contact": r["contact"], "enrollment_date": r["enrollment_date"],
            "access_code": r["access_code"],
            "attendance_pct": a["attendance_pct"], "avg_rating": a["avg_rating"],
            "at_risk": a["at_risk"], "trend": a["trend"],
        })
    return jsonify(students)

@app.route("/api/students", methods=["POST"])
@require_teacher
def add_student():
    d = json_body()
    name = clean_text(d.get("name"))
    grade = clean_text(d.get("grade"), 60)
    contact = clean_text(d.get("contact"), 80)
    enrollment_date = d.get("enrollment_date") or date.today().isoformat()
    if not name or not grade or not valid_iso_date(enrollment_date):
        return jsonify({"error": "Name, grade, and a valid enrollment date are required."}), 400
    conn = get_db()
    code = generate_unique_access_code(conn)
    student_id = insert_and_get_id(conn,
        "INSERT INTO students (name, grade, contact, enrollment_date, access_code) VALUES (?,?,?,?,?)",
        (name, grade, contact, enrollment_date, code))
    conn.commit()
    conn.close()
    audit_log("create_student", "student", student_id, f"name={name};grade={grade}")
    return jsonify({"ok": True, "access_code": code})

@app.route("/api/students/<int:sid>", methods=["GET"])
@require_login
def get_student(sid):
    if not student_can_view(sid):
        return jsonify({"error": "Unauthorized"}), 403
    conn = get_db()
    r = conn.execute("SELECT * FROM students WHERE id=?", (sid,)).fetchone()
    conn.close()
    if not r:
        return jsonify({"error": "Not found"}), 404
    data = dict(r)
    if not is_teacher():
        data.pop("access_code", None)
    return jsonify(data)

@app.route("/api/students/<int:sid>", methods=["PUT"])
@require_teacher
def edit_student(sid):
    d = json_body()
    name = clean_text(d.get("name"))
    grade = clean_text(d.get("grade"), 60)
    contact = clean_text(d.get("contact"), 80)
    enrollment_date = clean_text(d.get("enrollment_date"), 20)
    if not name or not grade or not valid_iso_date(enrollment_date):
        return jsonify({"error": "Name, grade, and a valid enrollment date are required."}), 400
    conn = get_db()
    conn.execute(
        "UPDATE students SET name=?, grade=?, contact=?, enrollment_date=? WHERE id=?",
        (name, grade, contact, enrollment_date, sid))
    conn.commit()
    conn.close()
    audit_log("update_student", "student", sid)
    return jsonify({"ok": True})

@app.route("/api/students/<int:sid>", methods=["DELETE"])
@require_teacher
def delete_student(sid):
    conn = get_db()
    conn.execute("DELETE FROM students WHERE id=?", (sid,))
    conn.commit()
    conn.close()
    audit_log("delete_student", "student", sid)
    return jsonify({"ok": True})

@app.route("/api/students/<int:sid>/regenerate-code", methods=["POST"])
@require_teacher
def regenerate_code(sid):
    conn = get_db()
    code = generate_unique_access_code(conn)
    conn.execute("UPDATE students SET access_code=? WHERE id=?", (code, sid))
    conn.commit()
    conn.close()
    audit_log("regenerate_access_code", "student", sid)
    return jsonify({"ok": True, "access_code": code})

# ─────────────────────────────────────────────────────────────
# ATTENDANCE API
# ─────────────────────────────────────────────────────────────
@app.route("/api/attendance/<int:sid>", methods=["GET"])
@require_login
def get_attendance(sid):
    if not student_can_view(sid):
        return jsonify({"error": "Unauthorized"}), 403
    conn = get_db()
    rows = conn.execute(
        "SELECT date, status FROM attendance WHERE student_id=? ORDER BY date DESC", (sid,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/attendance", methods=["POST"])
@require_teacher
def mark_attendance():
    d = json_body()
    status = clean_text(d.get("status"), 20)
    student_id = clean_int(d.get("student_id"))
    if not student_id or status not in ("Present", "Absent") or not valid_iso_date(d.get("date")):
        return jsonify({"error": "Valid student, date, and attendance status are required."}), 400
    conn = get_db()
    upsert_attendance(conn, student_id, d["date"], status)
    conn.commit()
    conn.close()
    audit_log("mark_attendance", "student", student_id, f"date={d['date']};status={status}")
    return jsonify({"ok": True})

@app.route("/api/attendance/bulk", methods=["POST"])
@require_teacher
def bulk_attendance():
    records = request.get_json(silent=True)
    if not isinstance(records, list) or len(records) > 500:
        return jsonify({"error": "Expected a list of up to 500 attendance records."}), 400
    conn = get_db()
    for r in records:
        if not isinstance(r, dict):
            conn.close()
            return jsonify({"error": "Invalid attendance record."}), 400
        status = clean_text(r.get("status"), 20)
        student_id = clean_int(r.get("student_id"))
        if not student_id or status not in ("Present", "Absent") or not valid_iso_date(r.get("date")):
            conn.close()
            return jsonify({"error": "Each record needs a valid student, date, and status."}), 400
        upsert_attendance(conn, student_id, r["date"], status)
    conn.commit()
    conn.close()
    audit_log("bulk_attendance", "attendance", None, f"records={len(records)}")
    return jsonify({"ok": True})

@app.route("/api/attendance/today", methods=["GET"])
@require_teacher
def today_attendance():
    today = date.today().isoformat()
    conn = get_db()
    rows = conn.execute(
        "SELECT s.id, s.name, s.grade, a.status FROM students s "
        "LEFT JOIN attendance a ON s.id=a.student_id AND a.date=?", (today,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

# ─────────────────────────────────────────────────────────────
# PERFORMANCE API
# ─────────────────────────────────────────────────────────────
@app.route("/api/performance/<int:sid>", methods=["GET"])
@require_login
def get_performance(sid):
    if not student_can_view(sid):
        return jsonify({"error": "Unauthorized"}), 403
    conn = get_db()
    rows = conn.execute(
        "SELECT id, date, rating, comment FROM performance WHERE student_id=? ORDER BY date DESC", (sid,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/performance", methods=["POST"])
@require_teacher
def add_performance():
    d = json_body()
    student_id = clean_int(d.get("student_id"))
    try:
        rating = int(d.get("rating"))
    except (TypeError, ValueError):
        return jsonify({"error": "Rating must be a number from 1 to 5."}), 400
    if not student_id or rating < 1 or rating > 5 or not valid_iso_date(d.get("date")):
        return jsonify({"error": "Valid student, date, and rating from 1 to 5 are required."}), 400
    conn = get_db()
    performance_id = insert_and_get_id(
        conn,
        "INSERT INTO performance (student_id, date, rating, comment) VALUES (?,?,?,?)",
        (student_id, d["date"], rating, clean_text(d.get("comment"), 500)))
    conn.commit()
    conn.close()
    audit_log("create_performance", "performance", performance_id, f"student_id={student_id};rating={rating}")
    return jsonify({"ok": True})

@app.route("/api/performance/<int:pid>", methods=["DELETE"])
@require_teacher
def delete_performance(pid):
    conn = get_db()
    conn.execute("DELETE FROM performance WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    audit_log("delete_performance", "performance", pid)
    return jsonify({"ok": True})

# ─────────────────────────────────────────────────────────────
# FEES API
# ─────────────────────────────────────────────────────────────
@app.route("/api/fees/<int:sid>", methods=["GET"])
@require_login
def get_fees(sid):
    if not student_can_view(sid):
        return jsonify({"error": "Unauthorized"}), 403
    conn = get_db()
    rows = conn.execute("SELECT * FROM fees WHERE student_id=? ORDER BY date DESC", (sid,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/fees", methods=["POST"])
@require_teacher
def add_fee():
    d = json_body()
    student_id = clean_int(d.get("student_id"))
    try:
        amount = float(d.get("amount"))
    except (TypeError, ValueError):
        return jsonify({"error": "Amount must be numeric."}), 400
    status = clean_text(d.get("status"), 20)
    due_date = clean_text(d.get("due_date"), 20)
    if not student_id or amount < 0 or status not in ("Paid", "Pending", "Overdue") or not valid_iso_date(d.get("date")):
        return jsonify({"error": "Valid student, amount, date, and status are required."}), 400
    if due_date and not valid_iso_date(due_date):
        return jsonify({"error": "Due date must be valid when provided."}), 400
    conn = get_db()
    fee_id = insert_and_get_id(
        conn,
        "INSERT INTO fees (student_id, amount, date, status, due_date) VALUES (?,?,?,?,?)",
        (student_id, amount, d["date"], status, due_date))
    conn.commit()
    conn.close()
    audit_log("create_fee", "fee", fee_id, f"student_id={student_id};status={status}")
    return jsonify({"ok": True})

@app.route("/api/fees/<int:fid>", methods=["PUT"])
@require_teacher
def update_fee(fid):
    d = json_body()
    status = clean_text(d.get("status"), 20)
    if status not in ("Paid", "Pending", "Overdue"):
        return jsonify({"error": "Invalid fee status."}), 400
    conn = get_db()
    conn.execute("UPDATE fees SET status=? WHERE id=?", (status, fid))
    conn.commit()
    conn.close()
    audit_log("update_fee", "fee", fid, f"status={status}")
    return jsonify({"ok": True})

# ─────────────────────────────────────────────────────────────
# ANALYTICS API
# ─────────────────────────────────────────────────────────────
@app.route("/api/analytics/<int:sid>")
@require_login
def analytics(sid):
    if not student_can_view(sid):
        return jsonify({"error": "Unauthorized"}), 403
    return jsonify(compute_analytics(sid))

@app.route("/api/dashboard")
@require_teacher
def dashboard():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) as c FROM students").fetchone()["c"]
    today = date.today().isoformat()
    today_present = conn.execute(
        "SELECT COUNT(*) as c FROM attendance WHERE date=? AND status='Present'", (today,)).fetchone()["c"]
    today_absent = conn.execute(
        "SELECT COUNT(*) as c FROM attendance WHERE date=? AND status='Absent'", (today,)).fetchone()["c"]
    thirty_ago = (date.today() - timedelta(days=30)).isoformat()
    att_trend = conn.execute(
        "SELECT date, COUNT(*) as total, SUM(CASE WHEN status='Present' THEN 1 ELSE 0 END) as present "
        "FROM attendance WHERE date >= ? GROUP BY date ORDER BY date", (thirty_ago,)).fetchall()
    rating_trend = conn.execute(
        "SELECT date, ROUND(AVG(rating),2) as avg_rating FROM performance "
        "WHERE date >= ? GROUP BY date ORDER BY date", (thirty_ago,)).fetchall()
    conn.close()
    ca = get_class_analytics()
    return jsonify({
        "total_students": total, "today_present": today_present,
        "today_absent": today_absent, "today_unmarked": total - today_present - today_absent,
        "at_risk": ca["at_risk"], "top_students": ca["top"][:5],
        "attendance_trend": [dict(r) for r in att_trend],
        "rating_trend": [dict(r) for r in rating_trend],
    })

# ─────────────────────────────────────────────────────────────
# EXPORT
# ─────────────────────────────────────────────────────────────
@app.route("/api/export/csv")
@require_teacher
def export_csv():
    conn = get_db()
    students = conn.execute("SELECT * FROM students").fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID","Name","Grade","Contact","Enrollment","AccessCode","Attendance%","AvgRating","AtRisk","Trend"])
    for s in students:
        a = compute_analytics(s["id"])
        writer.writerow([s["id"], s["name"], s["grade"], s["contact"],
                         s["enrollment_date"], s["access_code"],
                         a["attendance_pct"], a["avg_rating"], a["at_risk"], a["trend"]])
    conn.close()
    output.seek(0)
    return send_file(io.BytesIO(output.getvalue().encode()), mimetype="text/csv",
                     as_attachment=True, download_name="students_report.csv")

@app.route("/api/export/student/<int:sid>/csv")
@require_login
def export_student_csv(sid):
    if not student_can_view(sid):
        return jsonify({"error": "Unauthorized"}), 403
    conn = get_db()
    s = conn.execute("SELECT * FROM students WHERE id=?", (sid,)).fetchone()
    if not s:
        conn.close()
        return jsonify({"error": "Not found"}), 404
    att = conn.execute("SELECT date, status FROM attendance WHERE student_id=? ORDER BY date", (sid,)).fetchall()
    perf = conn.execute("SELECT date, rating, comment FROM performance WHERE student_id=? ORDER BY date", (sid,)).fetchall()
    conn.close()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([f"Student: {s['name']} | Grade: {s['grade']}"])
    writer.writerow([])
    writer.writerow(["--- ATTENDANCE ---"])
    writer.writerow(["Date","Status"])
    for r in att: writer.writerow([r["date"], r["status"]])
    writer.writerow([])
    writer.writerow(["--- PERFORMANCE ---"])
    writer.writerow(["Date","Rating","Comment"])
    for r in perf: writer.writerow([r["date"], r["rating"], r["comment"]])
    output.seek(0)
    return send_file(io.BytesIO(output.getvalue().encode()), mimetype="text/csv",
                     as_attachment=True, download_name=f"{s['name'].replace(' ','_')}_report.csv")

init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=not IS_PRODUCTION)
