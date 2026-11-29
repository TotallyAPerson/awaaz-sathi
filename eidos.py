"""Eidos speaker-verification client.

LiveEidos talks to https://platform.detectif.ai with the API key from config.
DemoEidos simulates the same responses offline using the prepared clips in
demo_clips/, so the demo works with no network and no credits. Every simulated
response is marked "simulated": True and the UI labels it clearly.
"""
import hashlib
import json
import os
import time
import uuid
import wave

import requests

import config
import db


class EidosError(Exception):
    def __init__(self, status, code, message, request_id=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id

    def as_dict(self):
        return {"status": self.status, "code": self.code, "message": self.message,
                "request_id": self.request_id}


def wav_duration(path):
    """Duration in seconds for WAV files, else None (other formats are checked by Eidos)."""
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return None


# --------------------------------------------------------------------------- live
RETRY_STATUSES = {429, 500, 502, 503, 504}


class LiveEidos:
    mode = "live"

    def __init__(self, api_key, base_url):
        if not api_key:
            raise EidosError(0, "missing_api_key",
                             "No Eidos API key set. Add EIDOS_API_KEY to the .env file and restart.")
        self.base = base_url
        self.session = requests.Session()
        self.session.headers["Authorization"] = "Bearer " + api_key

    def _call(self, method, path, idem_key=None, files=None, data=None, attempts=3):
        headers = {"Idempotency-Key": idem_key} if idem_key else {}
        last = None
        for attempt in range(attempts):
            # Re-open file handles on each attempt; same Idempotency-Key means no double charge.
            opened = {}
            try:
                if files:
                    for field, fpath in files.items():
                        opened[field] = (os.path.basename(fpath), open(fpath, "rb"))
                resp = self.session.request(method, self.base + path, headers=headers,
                                            files=opened or None, data=data, timeout=(10, 150))
            except requests.RequestException as exc:
                last = EidosError(0, "network_error", "Could not reach Eidos: %s" % exc)
                time.sleep(1.5 * (attempt + 1))
                continue
            finally:
                for _, fh in opened.values():
                    fh.close()
            if resp.status_code == 200:
                return resp.json()
            try:
                body = resp.json()
            except ValueError:
                body = {}
            err = body.get("error", {}) if isinstance(body, dict) else {}
            last = EidosError(resp.status_code, err.get("code", "http_%d" % resp.status_code),
                              err.get("message", resp.text[:300]), body.get("request_id"))
            if resp.status_code in RETRY_STATUSES and attempt + 1 < attempts:
                wait = resp.headers.get("Retry-After")
                time.sleep(min(float(wait), 10) if wait and wait.isdigit() else 1.5 * (attempt + 1))
                continue
            break
        raise last

    def enroll(self, audio_path, speaker_id, display_name, idem_key):
        return self._call("POST", "/v1/speakers/enroll", idem_key,
                          files={"file": audio_path},
                          data={"speaker_id": speaker_id, "display_name": display_name[:128]})

    def verify(self, audio_path, speaker_id, idem_key):
        return self._call("POST", "/v1/speakers/verify", idem_key,
                          files={"file": audio_path}, data={"speaker_id": speaker_id})

    def delete(self, speaker_id):
        return self._call("DELETE", "/v1/speakers/" + speaker_id, attempts=2)


# --------------------------------------------------------------------------- demo
def _manifest_clips():
    path = os.path.join(config.DEMO_CLIP_DIR, "manifest.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["clips"]


def _pcm_sha(path):
    """Hash of the audio samples only, so a copied or re-saved WAV still matches."""
    try:
        with wave.open(path, "rb") as w:
            return hashlib.sha256(w.readframes(w.getnframes())).hexdigest()
    except Exception:
        return None


def _find_clip(path):
    clips = _manifest_clips()
    # 1) a prepared clip picked from demo_clips/ is identified by its file name
    if os.path.dirname(os.path.abspath(path)) == os.path.abspath(config.DEMO_CLIP_DIR):
        for c in clips:
            if c["file"] == os.path.basename(path):
                return c
    # 2) the same clip uploaded as a file is identified by its audio samples
    pcm = _pcm_sha(path)
    for c in clips:
        if pcm and c.get("pcm_sha256") == pcm:
            return c
    return None


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fake_id(prefix, *parts):
    return prefix + hashlib.sha1("|".join(parts).encode()).hexdigest()[:24]


class DemoEidos:
    """Offline stand-in. Voices are identified from the demo clip manifest; any other
    audio is treated as an unknown voice and gets a borderline (review) result."""
    mode = "demo"

    def _voice(self, path):
        clip = _find_clip(path)
        return (clip["voice"], clip) if clip else ("unknown-" + _sha(path)[:8], None)

    def _check(self, path, lo, hi):
        dur = wav_duration(path)
        if dur is None:
            return 12.0 if lo < 10 else 20.0  # unknown format: assume a usable length
        if dur < lo:
            raise EidosError(422, "audio_too_short",
                             "Recording is %.1f s; at least %d s is needed." % (dur, lo))
        if dur > hi:
            raise EidosError(422, "audio_too_long",
                             "Recording is %.1f s; at most %d s is allowed." % (dur, hi))
        return dur

    def enroll(self, audio_path, speaker_id, display_name, idem_key):
        dur = self._check(audio_path, config.ENROLL_MIN_S, config.ENROLL_MAX_S)
        voice, _ = self._voice(audio_path)
        samples = db.mock_enroll(speaker_id, voice)
        if samples is None:
            raise EidosError(409, "too_many_samples", "A speaker can have at most 5 enrollment samples.")
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        return {
            "request_id": _fake_id("req_demo_", idem_key),
            "operation_id": _fake_id("op_demo_", idem_key, "op"),
            "object": "speaker.enrollment",
            "speaker": {"speaker_id": speaker_id, "display_name": display_name,
                        "samples": samples, "created_at": now, "updated_at": now},
            "quality": {"speech_seconds": round(dur * 0.85, 1), "duration_seconds": round(dur, 1)},
            "simulated": True,
        }

    def verify(self, audio_path, speaker_id, idem_key):
        enrolled = db.mock_voice(speaker_id)
        if enrolled is None:
            raise EidosError(404, "speaker_not_found", "No speaker with this speaker_id exists.")
        dur = self._check(audio_path, config.VERIFY_MIN_S, config.VERIFY_MAX_S)
        voice, clip = self._voice(audio_path)
        if clip and "simulated_similarity" in clip and voice == enrolled:
            sim = clip["simulated_similarity"]
        elif voice == enrolled:
            sim = 0.78
        elif voice.startswith("unknown-"):
            sim = 0.42  # unknown audio in demo mode: deliberately borderline
        else:
            sim = 0.11
        return {
            "request_id": _fake_id("req_demo_", idem_key),
            "operation_id": _fake_id("op_demo_", idem_key, "op"),
            "object": "speaker.verification",
            "speaker_id": speaker_id,
            "result": {"decision": "match" if sim >= 0.45 else "no_match",
                       "similarity": sim, "duration_seconds": round(dur, 1)},
            "simulated": True,
        }

    def delete(self, speaker_id):
        db.mock_delete(speaker_id)
        return {"object": "speaker.deleted", "speaker_id": speaker_id, "deleted": True, "simulated": True}


def client(mode):
    if mode == "live":
        return LiveEidos(config.EIDOS_API_KEY, config.EIDOS_BASE_URL)
    return DemoEidos()


def new_idempotency_key():
    return "awaaz-" + uuid.uuid4().hex
