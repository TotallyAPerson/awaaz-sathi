"""Call transcripts, made on this computer with faster-whisper (an offline Whisper model).

Eidos does not transcribe, so this is a separate, optional piece. Nothing here sends audio
anywhere: the model runs locally. The first run downloads the model (about 150 MB for "base").

If faster-whisper is not installed, or TRANSCRIBE=off, the app still works; it just has no
transcripts (demo clips then show their prepared sample transcript, labelled as such).
"""
import queue
import threading
import time

import numpy as np

import config

# Whisper language codes for the languages in the app. Odia is not supported by Whisper,
# so Odia calls fall back to automatic language detection.
WHISPER_LANGS = {"en", "hi", "kn", "ta", "te", "ml", "mr", "bn", "gu", "pa", "ur", "as", "ne"}
# Konkani and Maithili are not in Whisper; the closest supported language gives a usable transcript.
CLOSEST_LANG = {"kok": "mr", "mai": "hi"}

_model = None


def _wl(lang):
    """Whisper language code for an app language, or None to let Whisper detect it."""
    lang = CLOSEST_LANG.get(lang, lang)
    return lang if lang in WHISPER_LANGS else None
_lock = threading.Lock()
_state = {"status": "not_loaded", "detail": ""}


def installed():
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def enabled():
    return config.TRANSCRIBE != "off" and installed()


def status():
    if config.TRANSCRIBE == "off":
        return {"engine": None, "status": "off"}
    if not installed():
        return {"engine": None, "status": "not_installed"}
    return {"engine": "whisper-" + config.WHISPER_MODEL, "status": _state["status"], "detail": _state["detail"]}


def get_model():
    """Load the model once (thread-safe). Returns None if it cannot be loaded."""
    global _model
    if _model is not None or not enabled():
        return _model
    with _lock:
        if _model is None:
            _state["status"] = "loading"
            try:
                from faster_whisper import WhisperModel
                _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
                _state.update(status="ready", detail="")
            except Exception as exc:  # no network on first run, broken install, ...
                _state.update(status="error", detail=str(exc)[:200])
                return None
    return _model


def preload():
    """Load the model in the background when the app starts, so the first call is not slow."""
    if enabled():
        threading.Thread(target=get_model, daemon=True).start()


def transcribe_pcm(pcm16, lang=None):
    """16 kHz mono int16 bytes -> (text, detected_language). Returns ("", None) on any problem."""
    model = get_model()
    if model is None or not pcm16:
        return "", None
    audio = np.frombuffer(pcm16, dtype="<i2").astype(np.float32) / 32768.0
    if len(audio) < config.STREAM_SAMPLE_RATE * 0.6:
        return "", None
    try:
        segments, info = model.transcribe(
            audio, language=_wl(lang), beam_size=1,
            vad_filter=True, condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, info.language
    except Exception:
        return "", None


class LiveTranscriber:
    """Transcribes a live call in short pieces on a background thread.

    feed() takes 16 kHz int16 audio as it arrives. Every few seconds (cut at a quiet moment
    when possible) the piece is transcribed and on_text(text, start_s, end_s, lang) is called.
    """
    PIECE_S, MAX_PIECE_S = 5.0, 9.0

    def __init__(self, on_text, lang=None):
        self.on_text, self.lang = on_text, lang
        self.q = queue.Queue()
        self.buf = bytearray()
        self.piece_start = 0.0
        self.total_s = 0.0
        self.quiet_run = 0.0
        self.detected = None
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()

    def feed(self, pcm16):
        self.buf += pcm16
        n = len(pcm16) // 2
        self.total_s += n / config.STREAM_SAMPLE_RATE
        x = np.frombuffer(pcm16, dtype="<i2").astype(np.float32) / 32768.0
        loud = len(x) and float(np.sqrt(np.mean(x * x))) > 0.015
        self.quiet_run = 0.0 if loud else self.quiet_run + n / config.STREAM_SAMPLE_RATE
        piece_s = len(self.buf) / 2 / config.STREAM_SAMPLE_RATE
        if (piece_s >= self.PIECE_S and self.quiet_run >= 0.25) or piece_s >= self.MAX_PIECE_S:
            self._cut()

    def _cut(self):
        if self.buf:
            self.q.put((bytes(self.buf), self.piece_start, self.total_s))
        self.buf = bytearray()
        self.piece_start = self.total_s

    def _work(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            pcm, start, end = item
            text, lang = transcribe_pcm(pcm, self.lang or self.detected)
            if lang and not self.lang:
                self.detected = lang  # keep the first detected language for the rest of the call
            if text:
                self.on_text(text, round(start, 1), round(end, 1), lang)

    def finish(self, timeout=25.0):
        """Transcribe what is left and wait (up to timeout) for the queue to empty."""
        self._cut()
        self.q.put(None)
        self.thread.join(timeout)
        return not self.thread.is_alive()


def transcribe_file_pcm(pcm16, lang=None):
    """Whole-recording transcript for the 'Check a recording' flow."""
    t0 = time.time()
    text, detected = transcribe_pcm(pcm16, lang)
    return {"text": text, "lang": detected, "seconds": round(time.time() - t0, 1)}


def transcribe_path(path, lang=None):
    """Any audio file faster-whisper can decode (it uses PyAV, so WebM/MP3/M4A work too)."""
    model = get_model()
    if model is None:
        return "", None
    try:
        segments, info = model.transcribe(path, language=_wl(lang),
                                          beam_size=1, vad_filter=True, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments).strip(), info.language
    except Exception:
        return "", None
