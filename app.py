"""Awaaz Sathi: voice-verification workflow for elder-care homes, built on DetectifAI Eidos.

Run:  python app.py   then open http://127.0.0.1:5000
"""
import functools
import json
import os
import secrets
import uuid

from flask import Flask, jsonify, request, send_from_directory, session, render_template, abort
from werkzeug.security import check_password_hash

import config
import db
import eidos
import livecall
import topics
import transcribe
import voiceage
from rules import (REQUEST_TYPES, REASONS, ERROR_REASONS, thresholds, classify, final_outcome,
                   next_steps)

app = Flask(__name__)
try:  # live calls need flask-sock (a WebSocket add-on for Flask) and websockets
    from flask_sock import Sock
    sock = Sock(app)
    app.config["SOCK_SERVER_OPTIONS"] = {"ping_interval": 20}
except ImportError:
    sock = None
app.secret_key = config.SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_MB * 1024 * 1024
STATE = {"mode": config.DEFAULT_MODE}

# --------------------------------------------------------------------------- helpers
def login_required(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("staff_id"):
            return jsonify(error="Please sign in."), 401
        return fn(*a, **kw)
    return wrapper


def bad(msg, status=400, code=None, **extra):
    """Error response. `code` lets the browser show the message in the staff member's language."""
    return jsonify(error=msg, code=code, **extra), status


def staff_id():
    return session["staff_id"]


def save_upload_or_clip(min_s, max_s):
    """Return (temp_path, source_label, is_temp). Accepts an uploaded/recorded file or a demo clip."""
    clip = request.form.get("demo_clip")
    if clip:
        name = os.path.basename(clip)
        path = os.path.join(config.DEMO_CLIP_DIR, name)
        if not os.path.isfile(path):
            raise ValueError("Unknown demo clip.")
        return path, "demo clip: " + name, False
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Record or choose an audio file first.")
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in config.ALLOWED_EXT:
        raise ValueError("Unsupported file type %s. Use WAV, MP3, M4A, OGG, WebM or FLAC." % (ext or "(none)"))
    os.makedirs(config.TMP_DIR, exist_ok=True)
    path = os.path.join(config.TMP_DIR, uuid.uuid4().hex + ext)
    f.save(path)
    dur = eidos.wav_duration(path)
    if dur is not None and not (min_s <= dur <= max_s):
        os.remove(path)
        raise ValueError("Recording is %.1f s long; it must be %d to %d seconds." % (dur, min_s, max_s))
    source = "browser recording" if f.filename.startswith("recording") else "uploaded file"
    return path, source, True


def contact_row(cid):
    return db.q("""SELECT c.*, r.name AS resident_name, r.room AS resident_room
                   FROM contacts c JOIN residents r ON r.id=c.resident_id WHERE c.id=?""", (cid,), one=True)


def public_contact(c):
    c = dict(c)
    c["enrolled"] = bool(c["speaker_id"] and c["enrolled_samples"])
    return c


# --------------------------------------------------------------------------- pages
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/demo_clips/<path:name>")
def demo_clip_file(name):
    if not session.get("staff_id"):
        abort(401)
    return send_from_directory(config.DEMO_CLIP_DIR, os.path.basename(name))


# --------------------------------------------------------------------------- auth
@app.post("/api/login")
def login():
    data = request.get_json(force=True)
    user = db.q("SELECT * FROM staff WHERE username=?", (data.get("username", "").strip(),), one=True)
    if not user or not check_password_hash(user["pw_hash"], data.get("password", "")):
        return bad("Wrong username or password.", 401, code="wrong_login")
    session.clear()
    session["staff_id"] = user["id"]
    db.audit(user["id"], "login")
    return me()


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    if not session.get("staff_id"):
        return jsonify(signed_in=False)
    s = db.q("SELECT id, username, display_name, role FROM staff WHERE id=?", (staff_id(),), one=True)
    if not s:
        session.clear()
        return jsonify(signed_in=False)
    return jsonify(signed_in=True, staff=s, mode=STATE["mode"], key_configured=bool(config.EIDOS_API_KEY),
                   request_types={k: v[0] for k, v in REQUEST_TYPES.items()}, thresholds=thresholds(),
                   limits={"enroll": [config.ENROLL_MIN_S, config.ENROLL_MAX_S],
                           "verify": [config.VERIFY_MIN_S, config.VERIFY_MAX_S]},
                   live_calls=live_calls_status(), transcription=transcribe.status(),
                   deepfake=config.STREAM_DEEPFAKE)


def live_calls_status():
    if sock is None:
        return {"ready": False, "reason": "flask_sock_missing"}
    try:
        import websockets  # noqa: F401
    except ImportError:
        return {"ready": STATE["mode"] == "demo", "reason": "websockets_missing"}
    return {"ready": True}


@app.post("/api/mode")
@login_required
def set_mode():
    mode = request.get_json(force=True).get("mode")
    if mode not in ("live", "demo"):
        return bad("Mode must be live or demo.")
    if mode == "live" and not config.EIDOS_API_KEY:
        return bad("Add EIDOS_API_KEY to the .env file and restart the app to use live Eidos.", code="no_key")
    STATE["mode"] = mode
    db.audit(staff_id(), "mode", mode)
    return jsonify(mode=mode)


# --------------------------------------------------------------------------- residents & contacts
@app.get("/api/residents")
@login_required
def residents():
    rows = db.q("SELECT * FROM residents WHERE status!='removed' ORDER BY name")
    for r in rows:
        r["contacts"] = [public_contact(c) for c in db.q(
            "SELECT * FROM contacts WHERE resident_id=? AND active=1 ORDER BY name", (r["id"],))]
    return jsonify(rows)


@app.post("/api/residents")
@login_required
def add_resident():
    d = request.get_json(force=True)
    name = (d.get("name") or "").strip()
    if not name:
        return bad("Resident name is required.")
    rid = db.run("INSERT INTO residents (name, room, created_at) VALUES (?,?,?)",
                 (name[:100], (d.get("room") or "").strip()[:30], db.now()))
    db.audit(staff_id(), "add_resident", name)
    return jsonify(id=rid)


@app.post("/api/residents/<int:rid>/contacts")
@login_required
def add_contact(rid):
    d = request.get_json(force=True)
    if not db.q("SELECT 1 FROM residents WHERE id=?", (rid,), one=True):
        return bad("Resident not found.", 404)
    name = (d.get("name") or "").strip()
    if not name:
        return bad("Contact name is required.")
    cid = db.run("""INSERT INTO contacts (resident_id, name, relationship, phone_on_file, created_at)
                    VALUES (?,?,?,?,?)""",
                 (rid, name[:100], (d.get("relationship") or "").strip()[:40],
                  (d.get("phone") or "").strip()[:30], db.now()))
    db.audit(staff_id(), "add_contact", "%s (resident %d)" % (name, rid))
    return jsonify(id=cid)


@app.patch("/api/contacts/<int:cid>")
@login_required
def update_contact(cid):
    d = request.get_json(force=True)
    c = contact_row(cid)
    if not c:
        return bad("Contact not found.", 404)
    db.run("UPDATE contacts SET relationship=?, phone_on_file=? WHERE id=?",
           ((d.get("relationship") or c["relationship"] or "")[:40], (d.get("phone") or c["phone_on_file"] or "")[:30], cid))
    db.audit(staff_id(), "update_contact", str(cid))
    return jsonify(ok=True)


@app.post("/api/contacts/<int:cid>/consent")
@login_required
def record_consent(cid):
    d = request.get_json(force=True)
    if not d.get("agreed") or not (d.get("consent_by") or "").strip():
        return bad("Tick the consent box and type the name of the person giving consent.", code="consent_incomplete")
    db.run("UPDATE contacts SET consent_given=1, consent_by=?, consent_at=?, consent_staff_id=? WHERE id=?",
           (d["consent_by"].strip()[:100], db.now(), staff_id(), cid))
    db.audit(staff_id(), "consent", "contact %d by %s" % (cid, d["consent_by"].strip()))
    return jsonify(ok=True)


@app.delete("/api/contacts/<int:cid>")
@login_required
def remove_contact(cid):
    """Removes the contact and deletes their voice profile from Eidos."""
    c = contact_row(cid)
    if not c:
        return bad("Contact not found.", 404)
    warning = None
    if c["speaker_id"] and c["enrolled_samples"]:
        try:
            eidos.client(c["eidos_mode"] or "demo").delete(c["speaker_id"])
        except eidos.EidosError as e:
            if e.code != "speaker_not_found":
                return bad("Could not delete the voice profile from Eidos: " + e.message, 502)
            warning = "Voice profile was already gone from Eidos."
    db.run("UPDATE contacts SET active=0, speaker_id=NULL, enrolled_samples=0, consent_given=0 WHERE id=?", (cid,))
    db.audit(staff_id(), "remove_contact", "contact %d, voice profile deleted" % cid)
    return jsonify(ok=True, warning=warning)


@app.post("/api/contacts/<int:cid>/enroll")
@login_required
def enroll(cid):
    c = contact_row(cid)
    if not c or not c["active"]:
        return bad("Contact not found.", 404)
    if not c["consent_given"]:
        return bad("Record the contact's consent before enrolling their voice.", code="need_consent")
    mode = STATE["mode"]
    if c["enrolled_samples"] and c["eidos_mode"] != mode:
        return bad("This contact was enrolled in %s mode. Switch to %s mode, or remove and re-add the contact."
                   % (c["eidos_mode"], c["eidos_mode"]))
    try:
        path, source, is_temp = save_upload_or_clip(config.ENROLL_MIN_S, config.ENROLL_MAX_S)
    except ValueError as e:
        return bad(str(e), code="bad_audio")
    speaker_id = c["speaker_id"] or "awaaz-c%d-%s" % (cid, secrets.token_hex(4))
    idem = eidos.new_idempotency_key()
    try:
        res = eidos.client(mode).enroll(path, speaker_id, "%s (%s of %s)" % (
            c["name"], c["relationship"] or "contact", c["resident_name"]), idem)
    except eidos.EidosError as e:
        db.audit(staff_id(), "enroll_failed", "contact %d: %s" % (cid, e.code))
        return bad(ERROR_REASONS.get(e.code, e.message), 422 if e.status == 422 else 502,
                   code="err_" + e.code if e.code in ERROR_REASONS else None, eidos=e.as_dict())
    finally:
        if is_temp and os.path.exists(path):
            os.remove(path)  # do not keep raw recordings
    samples = res.get("speaker", {}).get("samples", (c["enrolled_samples"] or 0) + 1)
    speech = res.get("quality", {}).get("speech_seconds")
    db.run("UPDATE contacts SET speaker_id=?, eidos_mode=?, enrolled_samples=?, last_speech_seconds=? WHERE id=?",
           (speaker_id, mode, samples, speech, cid))
    db.audit(staff_id(), "enroll", "contact %d sample %d via %s, request %s" % (cid, samples, source, res.get("request_id")))
    return jsonify(ok=True, samples=samples, quality=res.get("quality"), request_id=res.get("request_id"),
                   operation_id=res.get("operation_id"), simulated=res.get("simulated", False), mode=mode)


# --------------------------------------------------------------------------- verification
@app.post("/api/verify")
@login_required
def verify():
    try:
        cid = int(request.form.get("contact_id", "0"))
    except ValueError:
        cid = 0
    c = contact_row(cid)
    if not c or not c["active"]:
        return bad("Choose the contact the caller claims to be.", code="choose_contact")
    if not c["enrolled_samples"]:
        return bad("%s has no enrolled voice yet. Enroll them first." % c["name"])
    request_type = request.form.get("request_type", "checkin")
    if request_type not in REQUEST_TYPES:
        request_type = "checkin"
    mode = c["eidos_mode"]
    if mode != STATE["mode"]:
        return bad("%s was enrolled in %s mode. Switch to %s mode to check against that profile."
                   % (c["name"], mode, mode))
    try:
        path, source, is_temp = save_upload_or_clip(config.VERIFY_MIN_S, config.VERIFY_MAX_S)
    except ValueError as e:
        return bad(str(e), code="bad_audio")
    caller_lang = (request.form.get("caller_lang") or "").strip()[:5] or None
    idem = eidos.new_idempotency_key()
    decision = similarity = request_id = operation_id = error_code = None
    simulated = mode == "demo"
    extra = analyse_recording(path, caller_lang)
    try:
        # Always the claimed CONTACT's speaker_id, never the resident's.
        res = eidos.client(mode).verify(path, c["speaker_id"], idem)
        decision = res["result"]["decision"]
        similarity = res["result"].get("similarity")
        request_id, operation_id = res.get("request_id"), res.get("operation_id")
        outcome, reason_code = classify(res)
        reason = REASONS[reason_code]
    except eidos.EidosError as e:
        outcome = "review"
        reason_code = "err_" + e.code if e.code in ERROR_REASONS else "err_other"
        reason = ERROR_REASONS.get(e.code, "The check could not be completed (%s)." % e.code)
        error_code, request_id = e.code, e.request_id
    finally:
        if is_temp and os.path.exists(path):
            os.remove(path)
    age, tr = extra["age"], extra["transcript"]
    found = topics.tag(tr["text"])
    suggested = topics.suggest_request(found)
    guidance = next_steps(outcome, request_type, reason_code, age["group"], suggested)
    repeat = db.q("""SELECT COUNT(*) n FROM verifications WHERE contact_id=? AND outcome!='match'
                     AND created_at >= datetime('now','localtime','-1 day')""", (cid,), one=True)["n"]
    risk = topics.risk(outcome, guidance["sensitive"], found, None, age["group"], repeat)
    vid = db.run("""INSERT INTO verifications (created_at, staff_id, resident_id, contact_id, request_type, mode,
                    audio_source, decision, similarity, outcome, reason, reason_code, request_id, operation_id,
                    error_code, idempotency_key, channel, transcript, transcript_lang, transcript_engine, topics,
                    risk, age_group, median_f0, caller_lang)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (db.now(), staff_id(), c["resident_id"], cid, request_type, mode, source, decision, similarity,
                  outcome, reason, reason_code, request_id, operation_id, error_code, idem, "recording",
                  tr["text"] or None, tr["lang"], tr["engine"], json.dumps(found) if found else None, risk,
                  age["group"], age["median_f0"], caller_lang))
    return jsonify(id=vid, outcome=outcome, reason=reason, reason_code=reason_code, decision=decision,
                   similarity=similarity,
                   request_id=request_id, operation_id=operation_id, error_code=error_code,
                   simulated=simulated, contact=c["name"], relationship=c["relationship"],
                   resident=c["resident_name"], phone_on_file=c["phone_on_file"],
                   guidance=guidance, age=age, transcript=tr, topics=found, suggested_request=suggested,
                   risk=risk, risk_level=topics.risk_level(risk))


def analyse_recording(path, caller_lang):
    """Child/adult hint and transcript for an uploaded or recorded clip (both run on this computer)."""
    pcm = voiceage.read_pcm16k(path)
    if pcm is not None:
        tracker = voiceage.PitchTracker()
        tracker.feed(pcm)
        age = tracker.estimate()
    else:
        age = {"group": "unclear", "median_f0": None, "voiced_seconds": 0}
    tr = {"text": "", "lang": None, "engine": None}
    if transcribe.enabled():
        text, lang = transcribe.transcribe_pcm(pcm, caller_lang) if pcm else transcribe.transcribe_path(path, caller_lang)
        tr = {"text": text, "lang": lang, "engine": "whisper-" + config.WHISPER_MODEL if text else None}
    else:
        clip = eidos._find_clip(path)
        if clip and clip.get("transcript"):
            tr = {"text": clip["transcript"], "lang": clip.get("lang", "en"), "engine": "sample"}
    return {"age": age, "transcript": tr}


@app.post("/api/verifications/<int:vid>/review")
@login_required
def review(vid):
    d = request.get_json(force=True)
    status = d.get("status")
    if status not in ("confirmed", "escalated", "rejected"):
        return bad("Pick an outcome.")
    db.run("UPDATE verifications SET review_status=?, review_note=?, reviewed_by=?, reviewed_at=? WHERE id=?",
           (status, (d.get("note") or "")[:500], staff_id(), db.now(), vid))
    db.audit(staff_id(), "review", "verification %d -> %s" % (vid, status))
    return jsonify(ok=True)


@app.get("/api/verifications")
@login_required
def history():
    rows = db.q("""SELECT v.*, r.name AS resident_name, c.name AS contact_name, c.relationship,
                   s.display_name AS staff_name, rs.display_name AS reviewer_name
                   FROM verifications v JOIN residents r ON r.id=v.resident_id
                   JOIN contacts c ON c.id=v.contact_id JOIN staff s ON s.id=v.staff_id
                   LEFT JOIN staff rs ON rs.id=v.reviewed_by ORDER BY v.id DESC LIMIT 200""")
    for r in rows:
        r["request_label"] = REQUEST_TYPES.get(r["request_type"], ("",))[0]
        r["topics"] = json.loads(r["topics"]) if r.get("topics") else {}
        r["risk_level"] = topics.risk_level(r["risk"] or 0) if r.get("risk") is not None else None
    return jsonify(rows)


@app.get("/api/review-queue")
@login_required
def review_queue():
    """Checks that still need a person, riskiest first. Filter by topic or search the transcripts."""
    rows = db.q("""SELECT v.*, r.name AS resident_name, c.name AS contact_name, c.relationship, c.phone_on_file,
                   s.display_name AS staff_name FROM verifications v
                   JOIN residents r ON r.id=v.resident_id JOIN contacts c ON c.id=v.contact_id
                   JOIN staff s ON s.id=v.staff_id
                   WHERE v.review_status='pending' AND (v.outcome!='match' OR v.deepfake_verdict='fake'
                         OR v.age_group='possible_child' OR v.risk >= 30)
                   ORDER BY v.id DESC LIMIT 300""")
    counts = {}
    for r in rows:
        r["topics"] = json.loads(r["topics"]) if r.get("topics") else {}
        if r.get("risk") is None:   # older rows made before risk scores existed
            r["risk"] = topics.risk(r["outcome"], REQUEST_TYPES.get(r["request_type"], ("", False))[1], {})
        r["risk_level"] = topics.risk_level(r["risk"])
        for tp in r["topics"]:
            counts[tp] = counts.get(tp, 0) + 1
        for flag, on in (("deepfake", r.get("deepfake_verdict") == "fake"), ("child", r.get("age_group") == "possible_child")):
            if on:
                counts[flag] = counts.get(flag, 0) + 1
    return jsonify(items=rows, counts=counts)


@app.get("/api/dashboard")
@login_required
def dashboard():
    counts = db.q("""SELECT outcome, COUNT(*) n FROM verifications
                     WHERE created_at >= datetime('now','localtime','-1 day') GROUP BY outcome""")
    pending = db.q("""SELECT COUNT(*) n FROM verifications
                      WHERE review_status='pending' AND outcome!='match'""", one=True)["n"]
    alerts = db.q("""SELECT c.id, c.name AS contact_name, r.name AS resident_name, COUNT(*) n,
                     MAX(v.created_at) last_at FROM verifications v
                     JOIN contacts c ON c.id=v.contact_id JOIN residents r ON r.id=v.resident_id
                     WHERE v.outcome!='match' AND v.review_status!='confirmed' AND v.created_at >= datetime('now','localtime',?)
                     GROUP BY c.id HAVING n >= ? ORDER BY n DESC""",
                  ("-%d hours" % config.ALERT_WINDOW_HOURS, config.ALERT_FAILED_ATTEMPTS))
    totals = db.q("""SELECT (SELECT COUNT(*) FROM residents WHERE status!='removed') residents,
                     (SELECT COUNT(*) FROM contacts WHERE active=1) contacts,
                     (SELECT COUNT(*) FROM contacts WHERE active=1 AND enrolled_samples>0) enrolled""", one=True)
    return jsonify(today={r["outcome"]: r["n"] for r in counts}, pending_reviews=pending, alerts=alerts,
                   totals=totals, mode=STATE["mode"])


# --------------------------------------------------------------------------- calibration
def suggest_thresholds(rows):
    """Suggest the review band from labelled test clips.
    same = clips of the enrolled person, different = clips of other people claiming to be them."""
    same = [r["similarity"] for r in rows if r["label"] == "same" and r["similarity"] is not None]
    diff = [r["similarity"] for r in rows if r["label"] == "different" and r["similarity"] is not None]
    if len(same) < 2 or len(diff) < 2:
        return {"ready": False, "need_same": max(0, 2 - len(same)), "need_different": max(0, 2 - len(diff))}
    lo_same, hi_diff = min(same), max(diff)
    if hi_diff < lo_same:          # clean gap: anything inside it goes to a person
        low, high, overlap = hi_diff, lo_same, False
    else:                          # overlap: the overlapping range goes to a person
        low, high, overlap = lo_same, hi_diff, True
    return {"ready": True, "overlap": overlap,
            "borderline_no_match_above": round(low, 3), "weak_match_below": round(high, 3),
            "same_min": round(lo_same, 3), "different_max": round(hi_diff, 3),
            "n_same": len(same), "n_different": len(diff)}


@app.get("/api/calibration")
@login_required
def calibration():
    rows = db.q("""SELECT k.*, c.name AS contact_name FROM calibration k JOIN contacts c ON c.id=k.contact_id
                   WHERE k.mode=? ORDER BY k.id""", (STATE["mode"],))
    return jsonify(samples=rows, thresholds=thresholds(), suggestion=suggest_thresholds(rows), mode=STATE["mode"],
                   defaults={"weak_match_below": config.WEAK_MATCH_BELOW,
                             "borderline_no_match_above": config.BORDERLINE_NO_MATCH_ABOVE})


@app.post("/api/calibration")
@login_required
def add_calibration():
    """Run one labelled test clip through Eidos verify. Kept out of the call history."""
    try:
        cid = int(request.form.get("contact_id", "0"))
    except ValueError:
        cid = 0
    label = request.form.get("label")
    c = contact_row(cid)
    if not c or not c["enrolled_samples"]:
        return bad("Choose an enrolled contact.", code="choose_contact")
    if label not in ("same", "different"):
        return bad("Say whose voice this clip is.", code="choose_label")
    if c["eidos_mode"] != STATE["mode"]:
        return bad("%s was enrolled in %s mode. Switch modes first." % (c["name"], c["eidos_mode"]), code="wrong_mode")
    try:
        path, source, is_temp = save_upload_or_clip(config.VERIFY_MIN_S, config.VERIFY_MAX_S)
    except ValueError as e:
        return bad(str(e), code="bad_audio")
    decision = similarity = request_id = error_code = None
    try:
        res = eidos.client(STATE["mode"]).verify(path, c["speaker_id"], eidos.new_idempotency_key())
        decision, similarity = res["result"]["decision"], res["result"].get("similarity")
        request_id = res.get("request_id")
    except eidos.EidosError as e:
        error_code, request_id = e.code, e.request_id
    finally:
        if is_temp and os.path.exists(path):
            os.remove(path)
    db.run("""INSERT INTO calibration (created_at, staff_id, contact_id, label, mode, audio_source, decision,
              similarity, request_id, error_code) VALUES (?,?,?,?,?,?,?,?,?,?)""",
           (db.now(), staff_id(), cid, label, STATE["mode"], source, decision, similarity, request_id, error_code))
    if error_code:
        return bad(ERROR_REASONS.get(error_code, error_code), 422,
                   code="err_" + error_code if error_code in ERROR_REASONS else None)
    return jsonify(ok=True, similarity=similarity, decision=decision)


@app.delete("/api/calibration")
@login_required
def clear_calibration():
    db.run("DELETE FROM calibration WHERE mode=?", (STATE["mode"],))
    return jsonify(ok=True)


@app.post("/api/calibration/apply")
@login_required
def apply_thresholds():
    d = request.get_json(force=True)
    if d.get("reset"):
        db.run("DELETE FROM settings WHERE key IN ('weak_match_below','borderline_no_match_above')")
    else:
        try:
            high, low = float(d["weak_match_below"]), float(d["borderline_no_match_above"])
        except (KeyError, TypeError, ValueError):
            return bad("Both thresholds must be numbers.")
        if not (-1 <= low <= high <= 1):
            return bad("The lower threshold must be below the upper one, both between -1 and 1.")
        db.set_setting("weak_match_below", high)
        db.set_setting("borderline_no_match_above", low)
    db.audit(staff_id(), "thresholds", json.dumps(thresholds()))
    return jsonify(thresholds=thresholds())


# --------------------------------------------------------------------------- demo helpers
@app.get("/api/demo/clips")
@login_required
def demo_clips():
    path = os.path.join(config.DEMO_CLIP_DIR, "manifest.json")
    if not os.path.exists(path):
        return jsonify([])
    with open(path, encoding="utf-8") as fh:
        clips = json.load(fh)["clips"]
    return jsonify([{k: c.get(k) for k in ("file", "title", "use", "speaker_label", "seconds", "note", "lang")}
                    for c in clips])


@app.post("/api/demo/seed")
@login_required
def demo_seed():
    if db.q("SELECT 1 FROM residents WHERE name='Kamala Devi' AND status!='removed'", one=True):
        return jsonify(ok=True, created=False)
    rid = db.run("INSERT INTO residents (name, room, created_at) VALUES (?,?,?)", ("Kamala Devi", "Room 12", db.now()))
    for name, rel, phone in [("Ravi Kumar", "Son", "+91 98450 00012"), ("Meena Kumar", "Daughter", "+91 98450 00034")]:
        db.run("INSERT INTO contacts (resident_id, name, relationship, phone_on_file, created_at) VALUES (?,?,?,?,?)",
               (rid, name, rel, phone, db.now()))
    db.audit(staff_id(), "demo_seed")
    return jsonify(ok=True, created=True)


# --------------------------------------------------------------------------- live call (WebSocket)
if sock is not None:
    @sock.route("/ws/call")
    def live_call(ws):
        """Browser sends 16 kHz PCM; we relay it to the Eidos live-call stream and send results back."""
        def fail(code, msg):
            ws.send(json.dumps({"ev": "error", "code": code, "message": msg, "fatal": True}))
        if not session.get("staff_id"):
            return fail("signed_out", "Please sign in.")
        try:
            cid = int(request.args.get("contact_id", "0"))
        except ValueError:
            cid = 0
        c = contact_row(cid)
        if not c or not c["active"]:
            return fail("choose_contact", "Choose the contact the caller claims to be.")
        if not c["enrolled_samples"]:
            return fail("not_enrolled", "%s has no enrolled voice yet. Enroll them first." % c["name"])
        if c["eidos_mode"] != STATE["mode"]:
            return fail("wrong_mode", "%s was enrolled in %s mode. Switch to %s mode first."
                        % (c["name"], c["eidos_mode"], c["eidos_mode"]))
        clip = request.args.get("demo_clip") or None
        if clip and STATE["mode"] != "demo" and not os.path.isfile(os.path.join(config.DEMO_CLIP_DIR, os.path.basename(clip))):
            clip = None
        livecall.CallSession(ws, session["staff_id"], c, request.args.get("request_type", "checkin"),
                             (request.args.get("caller_lang") or "")[:5], STATE["mode"],
                             os.path.basename(clip) if clip else None).run()


@app.errorhandler(413)
def too_big(_):
    return bad("File is larger than %d MB." % config.MAX_UPLOAD_MB, 413)


db.init()
transcribe.preload()

if __name__ == "__main__":
    print("\n  Awaaz Sathi running at  http://127.0.0.1:5000")
    print("  Eidos mode: %s%s\n" % (STATE["mode"], "" if config.EIDOS_API_KEY else "  (no EIDOS_API_KEY in .env, demo only)"))
    app.run(host="127.0.0.1", port=5000, debug=False)
