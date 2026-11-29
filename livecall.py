"""Live call check: verifies the caller WHILE they are talking.

    browser mic (or a demo clip)  --16 kHz PCM over a WebSocket-->  this Flask backend
        --relay with the API key-->  Eidos live-call stream  wss://platform.detectif.ai/v1/stream
                                     checks=verify,deepfake  speaker_id=<the CLAIMED contact>

Eidos starts reading after about 3 s of speech, re-checks every 2 s, and answers early when the
voice is clearly a match or clearly not (most calls within 3 to 5 s of speech). Otherwise it
decides at 15 s of speech or when the call ends. The same stream gives AI-voice (deepfake)
verdicts during the call. The API key stays here; the browser only ever talks to our backend.

Alongside Eidos, this backend also (on this computer, nothing sent elsewhere):
  * transcribes the call in short pieces (transcribe.py, optional faster-whisper)
  * estimates child or adult from voice pitch (voiceage.py, a rough hint)
Raw call audio is kept in memory only for the length of the call and never written to disk.
"""
import json
import threading
import time
import uuid
from urllib.parse import urlencode

import numpy as np

import config
import db
import eidos
import topics
import transcribe
import voiceage
from rules import REQUEST_TYPES, final_outcome, next_steps, thresholds

SR = config.STREAM_SAMPLE_RATE
BYTES_PER_S = SR * 2

CLOSE_CODES = {4401: "stream_auth", 4402: "insufficient_credits", 4403: "stream_permission",
               4429: "too_many_streams", 1013: "too_many_streams", 1003: "stream_failed",
               1011: "stream_failed", 1012: "stream_failed"}


class SpeechMeter:
    """Counts seconds of speech with a simple loudness gate on 20 ms frames."""

    def __init__(self):
        self.speech_s = 0.0
        self.floor = None
        self.rest = b""

    def feed(self, pcm):
        pcm = self.rest + pcm
        n = len(pcm) // 640 * 640          # 320 samples = 20 ms
        self.rest = pcm[n:]
        if not n:
            return
        x = np.frombuffer(pcm[:n], dtype="<i2").astype(np.float32).reshape(-1, 320) / 32768.0
        rms = np.sqrt((x * x).mean(axis=1))
        for r in rms:
            r = max(float(r), 1e-4)
            # noise floor: drops quickly to quiet frames, creeps up slowly
            self.floor = r if self.floor is None or r < self.floor else self.floor * 1.001
            if r > max(0.012, 3.0 * self.floor):
                self.speech_s += 0.02


# --------------------------------------------------------------------------- Eidos connections
class LiveStream:
    """Relay to the real Eidos live-call stream."""

    def __init__(self, speaker_id, reference, deepfake, on_msg, on_close):
        from websockets.sync.client import connect  # imported here so demo mode works without it
        params = {"checks": "verify,deepfake" if deepfake else "verify", "speaker_id": speaker_id,
                  "encoding": "pcm_s16le", "sample_rate": SR, "reference": reference}
        url = config.EIDOS_STREAM_URL + "?" + urlencode(params)
        # The key goes in the Authorization header, never in the URL (Eidos refuses keys in URLs).
        self.ws = connect(url, additional_headers={"Authorization": "Bearer " + config.EIDOS_API_KEY},
                          open_timeout=15, close_timeout=5, max_size=2 ** 22)
        self.on_msg, self.on_close = on_msg, on_close
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        from websockets.exceptions import ConnectionClosed
        code, reason = None, ""
        try:
            for raw in self.ws:
                if isinstance(raw, str):
                    try:
                        self.on_msg(json.loads(raw))
                    except ValueError:
                        pass
            if self.ws.close_rcvd:
                code, reason = self.ws.close_rcvd.code, self.ws.close_rcvd.reason
        except ConnectionClosed as exc:
            if exc.rcvd:
                code, reason = exc.rcvd.code, exc.rcvd.reason
        except Exception as exc:  # network dropped
            reason = str(exc)
        self.on_close(code, reason)

    def send_audio(self, pcm):
        self.ws.send(pcm)

    def stop(self):
        try:
            self.ws.send(json.dumps({"type": "stop"}))
        except Exception:
            pass

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


class DemoStream:
    """Offline stand-in that sends Eidos-shaped stream messages on the same timetable
    (first verify reading at 3 s of speech, early answer when clear, otherwise at 15 s;
    AI-voice early verdict from 4.5 s, live updates every 10 s). Every message says simulated."""

    def __init__(self, speaker_id, reference, deepfake, on_msg, on_close, clip=None):
        self.on_msg, self.on_close, self.deepfake = on_msg, on_close, deepfake
        self.meter, self.seconds = SpeechMeter(), 0.0
        self.stream_id = "str_demo_" + uuid.uuid4().hex[:16]
        self.ref = reference
        self.verified = None
        self.df_early_sent, self.df_next, self.df_updates = False, 10.0, 0
        enrolled = db.mock_voice(speaker_id)
        voice = clip["voice"] if clip else "unknown-mic"
        if enrolled is None:
            self.sim = None
        elif clip and voice == enrolled and "simulated_similarity" in clip:
            self.sim = clip["simulated_similarity"]
        elif voice == enrolled:
            self.sim = 0.79
        elif voice.startswith("unknown"):
            self.sim = 0.42     # unknown voice in demo mode: deliberately borderline
        else:
            self.sim = 0.11
        df = (clip or {}).get("simulated_deepfake", {"verdict": "real", "score": 0.07})
        self.df_verdict, self.df_score = df["verdict"], df["score"]
        self.speaker_id = speaker_id
        self.closed = False
        self._send({"type": "ready", "stream_id": self.stream_id, "reference": reference,
                    "checks": ["verify", "deepfake"] if deepfake else ["verify"], "request_id": "req_demo_" + uuid.uuid4().hex[:16]})

    def _send(self, msg):
        msg.setdefault("stream_id", self.stream_id)
        msg.setdefault("reference", self.ref)
        msg["simulated"] = True
        self.on_msg(msg)

    def _verification(self, early):
        if self.sim is None:
            self._send({"type": "error", "code": "speaker_not_found", "message": "No speaker with this speaker_id exists."})
            return
        self.verified = {"type": "verification", "final": True, "early": early,
                         "operation_id": "op_demo_" + uuid.uuid4().hex[:16], "object": "speaker.verification",
                         "speaker_id": self.speaker_id,
                         "result": {"decision": "match" if self.sim >= 0.45 else "no_match", "similarity": self.sim,
                                    "duration_seconds": round(self.meter.speech_s, 1)}}
        self._send(dict(self.verified))

    def _df(self, early):
        wobble = ((self.df_updates * 37) % 7 - 3) / 100.0
        score = round(min(0.99, max(0.01, self.df_score + wobble)), 2)
        self.df_updates += 1
        self._send({"type": "deepfake", "early": early, "final": False, "sequence": self.df_updates,
                    "seconds": round(self.seconds, 1), "speech_seconds": round(self.meter.speech_s, 1),
                    "window_seconds": 10, "verdict": self.df_verdict, "score": score})

    def send_audio(self, pcm):
        if self.closed:
            return
        self.seconds += len(pcm) / BYTES_PER_S
        self.meter.feed(pcm)
        sp = self.meter.speech_s
        decisive = self.sim is not None and (self.sim >= 0.6 or self.sim <= 0.25)
        if self.verified is None and ((decisive and sp >= 3.6) or sp >= 15.0):
            self._verification(early=sp < 15.0)
        if self.deepfake:
            if not self.df_early_sent and sp >= 4.5 and (self.df_score >= 0.8 or self.df_score <= 0.2):
                self.df_early_sent = True
                self._df(early=True)
            if sp >= self.df_next:
                self.df_next += 10.0
                self._df(early=False)

    def stop(self):
        if self.closed:
            return
        sp = self.meter.speech_s
        if self.verified is None and sp >= 3.0:
            self._verification(early=False)
        results = {}
        if self.verified:
            results["verification"] = {k: self.verified[k] for k in ("operation_id", "object", "speaker_id", "result", "early")}
        else:
            results["verification"] = {"error": {"code": "insufficient_speech", "message": "Less than 3 s of speech."}}
        if self.deepfake:
            if sp >= 4.0:
                results["deepfake"] = {"object": "deepfake.detection", "final": True, "updates": self.df_updates,
                                       "result": {"verdict": self.df_verdict, "score": self.df_score,
                                                  "duration_seconds": round(self.seconds, 1), "scored_seconds": round(sp, 1)}}
            else:
                results["deepfake"] = {"error": {"code": "insufficient_speech"}}
        self._send({"type": "completed", "status": "completed", "seconds": round(self.seconds, 1),
                    "speech_seconds": round(sp, 1), "ended_by": "client_stop", "results": results})
        self.closed = True
        self.on_close(1000, "")

    def close(self):
        self.closed = True


# --------------------------------------------------------------------------- one live call
def demo_manifest():
    return {c["file"]: c for c in eidos._manifest_clips()}


class CallSession:
    def __init__(self, ws, staff_id, contact, request_type, caller_lang, mode, demo_clip=None):
        self.ws, self.staff_id, self.c = ws, staff_id, contact
        self.request_type = request_type if request_type in REQUEST_TYPES else "checkin"
        self.caller_lang = caller_lang or None
        self.mode = mode
        self.clip = demo_manifest().get(demo_clip) if demo_clip else None
        self.call_id = "awaaz-call-" + uuid.uuid4().hex[:12]
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.upstream_closed = threading.Event()
        self.meter, self.pitch = SpeechMeter(), voiceage.PitchTracker()
        self.seconds = 0.0
        self.stream_id = None
        self.verification = None
        self.deepfake_updates = []
        self.completed = None
        self.error_code = None
        self.pieces = []           # transcript pieces
        self.sample_words, self.sample_sent = [], 0
        self.last_level = 0.0
        self.last_age = None
        self.deepfake_on = config.STREAM_DEEPFAKE

    # ---- sending to the browser (from several threads)
    def emit(self, ev, **data):
        try:
            with self.lock:
                self.ws.send(json.dumps({"ev": ev, **data}))
        except Exception:
            pass  # the browser went away; the call is still recorded

    # ---- messages from Eidos (or the demo stand-in)
    def on_upstream(self, msg):
        typ = msg.get("type")
        sim = bool(msg.get("simulated"))
        if typ == "ready":
            self.stream_id = msg.get("stream_id")
            self.emit("stream_ready", stream_id=self.stream_id, simulated=sim)
        elif typ == "verification":
            self.verification = msg
            res = msg.get("result") or {}
            outcome, reason = final_outcome(res.get("decision"), res.get("similarity"), self._df_verdict())
            self.emit("verification", decision=res.get("decision"), similarity=res.get("similarity"),
                      early=msg.get("early"), speech_seconds=round(self.meter.speech_s, 1),
                      outcome=outcome, reason_code=reason, operation_id=msg.get("operation_id"), simulated=sim)
        elif typ == "deepfake":
            upd = {k: msg.get(k) for k in ("verdict", "score", "early", "final", "seconds", "speech_seconds", "sequence")}
            self.deepfake_updates.append(upd)
            self.emit("deepfake", simulated=sim, **upd)
        elif typ == "completed":
            self.completed = msg
            self.done.set()
        elif typ == "error":
            self.error_code = msg.get("code") or "stream_failed"
            self.emit("error", code=self.error_code, message=msg.get("message", ""))

    def on_upstream_close(self, code, reason):
        if not self.completed and code not in (1000, None):
            self.error_code = self.error_code or CLOSE_CODES.get(code, "stream_failed")
            self.emit("error", code=self.error_code, message="Eidos closed the stream (%s %s)" % (code, reason))
        elif not self.completed and code is None and not self.done.is_set():
            self.error_code = self.error_code or "network_error"
            self.emit("error", code=self.error_code, message=reason or "Connection to Eidos lost.")
        self.upstream_closed.set()
        self.done.set()

    def _df_verdict(self):
        if self.completed:
            r = ((self.completed.get("results") or {}).get("deepfake") or {}).get("result")
            if r:
                return r.get("verdict")
        # during the call: act on a clear "fake" from any live reading (staff can still review)
        return "fake" if any(u.get("verdict") == "fake" for u in self.deepfake_updates) else None

    # ---- transcripts
    def on_text(self, text, start, end, lang):
        piece = {"text": text, "start": start, "end": end, "lang": lang}
        self.pieces.append(piece)
        found = topics.tag(" ".join(p["text"] for p in self.pieces))
        self.emit("transcript", engine="whisper-" + config.WHISPER_MODEL, sample=False, topics=found, **piece)

    def _sample_transcript_tick(self, end=False):
        """No speech-to-text installed: show a demo clip's prepared transcript in step with the audio."""
        if not self.sample_words:
            return
        total = max(1.0, self.clip.get("seconds", 10.0))
        upto = int(len(self.sample_words) * min(1.0, self.seconds / total))
        if end and self.seconds >= total * 0.9:
            upto = len(self.sample_words)   # the whole clip was played
        if upto - self.sample_sent >= 6 or (upto == len(self.sample_words) and upto > self.sample_sent):
            text = " ".join(self.sample_words[self.sample_sent:upto])
            start = round(total * self.sample_sent / len(self.sample_words), 1)
            self.sample_sent = upto
            piece = {"text": text, "start": start, "end": round(self.seconds, 1), "lang": self.clip.get("lang", "en")}
            self.pieces.append(piece)
            found = topics.tag(" ".join(p["text"] for p in self.pieces))
            self.emit("transcript", engine="sample", sample=True, topics=found, **piece)

    # ---- audio from the browser
    def on_audio(self, pcm):
        if len(pcm) % 2:
            pcm = pcm[:-1]
        self.seconds += len(pcm) / BYTES_PER_S
        self.meter.feed(pcm)
        self.pitch.feed(pcm)
        try:
            self.upstream.send_audio(pcm)
        except Exception:
            self.upstream_closed.set()
        if self.transcriber:
            self.transcriber.feed(pcm)
        else:
            self._sample_transcript_tick()
        if self.seconds - self.last_level >= 0.5:
            self.last_level = self.seconds
            age = self.pitch.estimate()
            self.emit("level", seconds=round(self.seconds, 1), speech_seconds=round(self.meter.speech_s, 1))
            if age["group"] != "unclear" and (self.last_age is None or age["group"] != self.last_age["group"]
                                              or abs((age["median_f0"] or 0) - (self.last_age["median_f0"] or 0)) >= 8):
                self.last_age = age
                self.emit("age", **age)

    # ---- the call
    def run(self):
        sid = self.c["speaker_id"]
        use_whisper = transcribe.enabled()
        self.transcriber = transcribe.LiveTranscriber(self.on_text, self.caller_lang) if use_whisper else None
        if not use_whisper and self.clip and self.clip.get("transcript"):
            self.sample_words = self.clip["transcript"].split()
        self.emit("ready", call_id=self.call_id, mode=self.mode, deepfake=self.deepfake_on,
                  transcript=("whisper-" + config.WHISPER_MODEL) if use_whisper else ("sample" if self.sample_words else None),
                  thresholds=thresholds())
        try:
            if self.mode == "live":
                if not config.EIDOS_API_KEY:
                    raise eidos.EidosError(0, "missing_api_key", "No Eidos API key is configured.")
                self.upstream = LiveStream(sid, self.call_id, self.deepfake_on, self.on_upstream, self.on_upstream_close)
            else:
                self.upstream = DemoStream(sid, self.call_id, self.deepfake_on, self.on_upstream,
                                           self.on_upstream_close, self.clip)
        except eidos.EidosError as e:
            self.emit("error", code=e.code, message=e.message, fatal=True)
            return
        except Exception as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            code = {401: "stream_auth", 403: "stream_permission", 429: "too_many_streams"}.get(status, "stream_failed")
            self.emit("error", code=code, message="Could not open the Eidos live stream: %s" % e, fatal=True)
            db.audit(self.staff_id, "live_call_failed", "%s: %s" % (code, e))
            return
        db.audit(self.staff_id, "live_call_start", "contact %d, %s" % (self.c["id"], self.call_id))
        idle_since = time.time()
        while True:
            try:
                msg = self.ws.receive(timeout=0.5)
            except Exception:
                break  # browser disconnected
            if isinstance(msg, (bytes, bytearray)):
                idle_since = time.time()
                self.on_audio(bytes(msg))
            elif isinstance(msg, str):
                try:
                    if json.loads(msg).get("type") == "stop":
                        break
                except ValueError:
                    pass
            if self.upstream_closed.is_set():
                break
            if time.time() - idle_since > 30 or self.seconds > config.LIVE_MAX_SECONDS:
                break
        self.finish()

    def finish(self):
        self.emit("ending")
        self.upstream.stop()
        self.done.wait(25)           # wait for the final verification / completed message
        self.upstream.close()
        if self.transcriber:
            self.transcriber.finish()
        self._sample_transcript_tick(end=True)
        results = (self.completed or {}).get("results") or {}
        v = self.verification or results.get("verification") or {}
        res = v.get("result") or {}
        err = self.error_code or ((v.get("error") or {}).get("code") if not res else None)
        decision, similarity = res.get("decision"), res.get("similarity")
        df_final = (results.get("deepfake") or {}).get("result") or {}
        df_verdict = df_final.get("verdict") or self._df_verdict()
        df_score = df_final.get("score")
        if df_score is None and self.deepfake_updates:
            df_score = self.deepfake_updates[-1].get("score")
        age = self.pitch.estimate()
        transcript = " ".join(p["text"] for p in self.pieces).strip()
        lang = next((p["lang"] for p in self.pieces if p.get("lang")), None)
        engine = ("sample" if self.sample_words else "whisper-" + config.WHISPER_MODEL) if transcript else None
        found = topics.tag(transcript)
        suggested = topics.suggest_request(found)
        outcome, reason_code = final_outcome(decision, similarity, df_verdict, err if not decision else None)
        guidance = next_steps(outcome, self.request_type, reason_code, age["group"], suggested)
        repeat = db.q("""SELECT COUNT(*) n FROM verifications WHERE contact_id=? AND outcome!='match'
                         AND created_at >= datetime('now','localtime','-1 day')""", (self.c["id"],), one=True)["n"]
        risk = topics.risk(outcome, guidance["sensitive"], found, df_verdict, age["group"], repeat)
        speech = (self.completed or {}).get("speech_seconds") or round(self.meter.speech_s, 1)
        source = "live call (%s)" % ("demo clip: " + self.clip["file"] if self.clip else "microphone")
        vid = db.run("""INSERT INTO verifications (created_at, staff_id, resident_id, contact_id, request_type, mode,
                        audio_source, decision, similarity, outcome, reason, reason_code, request_id, operation_id,
                        error_code, idempotency_key, channel, transcript, transcript_lang, transcript_engine, topics,
                        risk, age_group, median_f0, deepfake_verdict, deepfake_score, call_seconds, speech_seconds,
                        early, stream_id, caller_lang)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (db.now(), self.staff_id, self.c["resident_id"], self.c["id"], self.request_type, self.mode,
                      source, decision, similarity, outcome, reason_code, reason_code, self.stream_id,
                      v.get("operation_id"), err, self.call_id, "live", transcript or None, lang, engine,
                      json.dumps(found) if found else None, risk, age["group"], age["median_f0"], df_verdict,
                      df_score, round(self.seconds, 1), speech, 1 if v.get("early") else 0, self.stream_id,
                      self.caller_lang))
        db.audit(self.staff_id, "live_call_end", "verification %d, %s, %s" % (vid, outcome, self.call_id))
        self.emit("final", id=vid, outcome=outcome, reason_code=reason_code, decision=decision, similarity=similarity,
                  early=bool(v.get("early")), error_code=err, operation_id=v.get("operation_id"),
                  stream_id=self.stream_id, simulated=self.mode == "demo", contact=self.c["name"],
                  relationship=self.c["relationship"], resident=self.c["resident_name"],
                  phone_on_file=self.c["phone_on_file"], guidance=guidance,
                  deepfake={"verdict": df_verdict, "score": df_score, "checked": self.deepfake_on},
                  age=age, transcript={"text": transcript, "lang": lang, "engine": engine}, topics=found,
                  suggested_request=suggested, risk=risk, risk_level=topics.risk_level(risk),
                  call_seconds=round(self.seconds, 1), speech_seconds=speech)
        # Let the browser close the socket after it has the result, so nothing cuts off the last message.
        end = time.time() + 5
        while time.time() < end:
            try:
                if self.ws.receive(timeout=0.5) is None and not getattr(self.ws, "connected", True):
                    break
            except Exception:
                break
