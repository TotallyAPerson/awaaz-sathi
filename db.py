"""SQLite storage. Raw recordings are NOT stored here: only metadata, Eidos IDs and outcomes."""
import os
import sqlite3
import time

from werkzeug.security import generate_password_hash

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
    pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'staff');
CREATE TABLE IF NOT EXISTS residents (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, room TEXT, status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL REFERENCES residents(id),
    name TEXT NOT NULL, relationship TEXT, phone_on_file TEXT,
    speaker_id TEXT UNIQUE, eidos_mode TEXT, enrolled_samples INTEGER NOT NULL DEFAULT 0,
    last_speech_seconds REAL,
    consent_given INTEGER NOT NULL DEFAULT 0, consent_by TEXT, consent_at TEXT, consent_staff_id INTEGER,
    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS verifications (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, staff_id INTEGER NOT NULL,
    resident_id INTEGER NOT NULL, contact_id INTEGER NOT NULL, request_type TEXT,
    mode TEXT NOT NULL, audio_source TEXT, decision TEXT, similarity REAL,
    outcome TEXT NOT NULL, reason TEXT, request_id TEXT, operation_id TEXT, error_code TEXT,
    idempotency_key TEXT, review_status TEXT NOT NULL DEFAULT 'pending',
    review_note TEXT, reviewed_by INTEGER, reviewed_at TEXT);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, staff_id INTEGER, action TEXT NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calibration (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, staff_id INTEGER NOT NULL,
    contact_id INTEGER NOT NULL, label TEXT NOT NULL, mode TEXT NOT NULL, audio_source TEXT,
    decision TEXT, similarity REAL, request_id TEXT, error_code TEXT);
CREATE TABLE IF NOT EXISTS mock_speakers (
    speaker_id TEXT PRIMARY KEY, voice TEXT NOT NULL, samples INTEGER NOT NULL);
"""


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def conn():
    os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
    c = sqlite3.connect(config.DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        cols = [r["name"] for r in c.execute("PRAGMA table_info(verifications)")]
        # Upgrade databases made by earlier versions.
        for col, typ in [("reason_code", "TEXT"), ("channel", "TEXT"), ("transcript", "TEXT"),
                         ("transcript_lang", "TEXT"), ("transcript_engine", "TEXT"), ("topics", "TEXT"),
                         ("risk", "INTEGER"), ("age_group", "TEXT"), ("median_f0", "REAL"),
                         ("deepfake_verdict", "TEXT"), ("deepfake_score", "REAL"), ("call_seconds", "REAL"),
                         ("speech_seconds", "REAL"), ("early", "INTEGER"), ("stream_id", "TEXT"),
                         ("caller_lang", "TEXT")]:
            if col not in cols:
                c.execute("ALTER TABLE verifications ADD COLUMN %s %s" % (col, typ))
        if not c.execute("SELECT 1 FROM staff").fetchone():
            # Demo accounts. Change these passwords before using with real people.
            for user, name, pw, role in [("staff", "Priya (Duty Staff)", "awaaz123", "staff"),
                                         ("admin", "Home Administrator", "admin123", "admin")]:
                c.execute("INSERT INTO staff (username, display_name, pw_hash, role) VALUES (?,?,?,?)",
                          (user, name, generate_password_hash(pw), role))


def q(sql, args=(), one=False):
    with conn() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    return (rows[0] if rows else None) if one else rows


def run(sql, args=()):
    with conn() as c:
        return c.execute(sql, args).lastrowid


def audit(staff_id, action, detail=""):
    run("INSERT INTO audit (ts, staff_id, action, detail) VALUES (?,?,?,?)", (now(), staff_id, action, detail))


def get_setting(key, default):
    row = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return type(default)(row["value"]) if row else default


def set_setting(key, value):
    run("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)))


# ---- simulated Eidos speaker store (demo mode only)
def mock_enroll(speaker_id, voice):
    row = q("SELECT * FROM mock_speakers WHERE speaker_id=?", (speaker_id,), one=True)
    if row is None:
        run("INSERT INTO mock_speakers VALUES (?,?,1)", (speaker_id, voice))
        return 1
    if row["samples"] >= 5:
        return None
    run("UPDATE mock_speakers SET samples=samples+1 WHERE speaker_id=?", (speaker_id,))
    return row["samples"] + 1


def mock_voice(speaker_id):
    row = q("SELECT voice FROM mock_speakers WHERE speaker_id=?", (speaker_id,), one=True)
    return row["voice"] if row else None


def mock_delete(speaker_id):
    run("DELETE FROM mock_speakers WHERE speaker_id=?", (speaker_id,))
