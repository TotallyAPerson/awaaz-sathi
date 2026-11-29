"""Awaaz Sathi settings. Secrets come from the .env file next to this script
(or real environment variables). The Eidos API key never leaves the backend."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_env_file(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(os.path.join(BASE_DIR, ".env"))

EIDOS_API_KEY = os.environ.get("EIDOS_API_KEY", "").strip()
EIDOS_BASE_URL = os.environ.get("EIDOS_BASE_URL", "https://platform.detectif.ai").rstrip("/")
# Default mode when the app starts: "live" needs a key; "demo" simulates Eidos offline.
DEFAULT_MODE = "live" if EIDOS_API_KEY else "demo"

SECRET_KEY = os.environ.get("FLASK_SECRET_KEY") or "change-me-awaaz-sathi-dev-only"
DB_PATH = os.path.join(BASE_DIR, "data", "awaaz_sathi.db")
DEMO_CLIP_DIR = os.path.join(BASE_DIR, "demo_clips")
TMP_DIR = os.path.join(BASE_DIR, "data", "tmp")

# Eidos audio limits (from the Eidos speaker-verification docs).
ENROLL_MIN_S, ENROLL_MAX_S = 15, 60
VERIFY_MIN_S, VERIFY_MAX_S = 3, 60
MAX_UPLOAD_MB = 25
ALLOWED_EXT = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".webm", ".m4a", ".aac", ".aiff", ".aif"}

# Our own review band on Eidos's similarity score (-1..1). Eidos decides match / no_match;
# results close to the line are sent to a human. These numbers are the team's choice,
# not Eidos's, and should be calibrated with your own consenting test recordings.
WEAK_MATCH_BELOW = float(os.environ.get("WEAK_MATCH_BELOW", "0.50"))
BORDERLINE_NO_MATCH_ABOVE = float(os.environ.get("BORDERLINE_NO_MATCH_ABOVE", "0.35"))

# Repeated failed attempts against one contact within this many hours raise an alert.
ALERT_WINDOW_HOURS = 24
ALERT_FAILED_ATTEMPTS = 2

# ---- Live call checks (Eidos live-call stream, wss://platform.detectif.ai/v1/stream)
EIDOS_STREAM_URL = os.environ.get("EIDOS_STREAM_URL", "wss://platform.detectif.ai/v1/stream")
# Also run DetectifAI's AI-voice (deepfake) check on the same stream. Set STREAM_DEEPFAKE=0 to turn it off.
STREAM_DEEPFAKE = os.environ.get("STREAM_DEEPFAKE", "1").strip() != "0"
LIVE_MAX_SECONDS = 600          # longest live check we allow from the app (Eidos allows 2 hours)
STREAM_SAMPLE_RATE = 16000      # the browser sends 16 kHz, 16-bit mono PCM

# ---- Transcription (runs on this computer with faster-whisper; audio is not sent anywhere else)
# TRANSCRIBE=auto uses faster-whisper when it is installed; TRANSCRIBE=off turns transcripts off.
TRANSCRIBE = os.environ.get("TRANSCRIBE", "auto").strip().lower()
# tiny / base / small. "small" is better for Indian languages but slower on a laptop CPU.
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "base").strip()
