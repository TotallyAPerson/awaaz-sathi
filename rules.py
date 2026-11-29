"""How Awaaz Sathi turns Eidos results into what staff see: match / no match / needs human review,
plus the next steps. Shared by the recording check (app.py) and the live call check (livecall.py)."""
import config
import db

REQUEST_TYPES = {
    "checkin": ("Routine call / check-in", False),
    "visit": ("Arrange or change a visit", True),
    "contact_change": ("Change a phone number or contact detail", True),
    "urgent": ("Urgent instruction (health, money, travel)", True),
    "info": ("Asking for private information about the resident", True),
}


def thresholds():
    """Review band on Eidos similarity. Defaults come from config/.env; the calibration page can change them."""
    return {"weak_match_below": db.get_setting("weak_match_below", config.WEAK_MATCH_BELOW),
            "borderline_no_match_above": db.get_setting("borderline_no_match_above", config.BORDERLINE_NO_MATCH_ABOVE)}


REASONS = {
    "weak_match": "Eidos says match, but the similarity is close to the line.",
    "match": "The voice matches the enrolled sample for this contact.",
    "borderline": "Eidos says no match, but the similarity is close to the line.",
    "no_match": "The voice does not match the enrolled sample for this contact.",
    "deepfake_suspected": "DetectifAI's AI-voice check says this voice may be computer-generated or cloned.",
}


def classify(result):
    """Turn an Eidos verify response into (outcome, reason_code): match / no_match / review."""
    decision = result["result"]["decision"]
    sim = result["result"].get("similarity")
    th = thresholds()
    if decision == "match":
        if sim is not None and sim < th["weak_match_below"]:
            return "review", "weak_match"
        return "match", "match"
    if sim is not None and sim > th["borderline_no_match_above"]:
        return "review", "borderline"
    return "no_match", "no_match"


def final_outcome(decision, similarity, deepfake_verdict=None, error_code=None):
    """Outcome for a check that may also have an AI-voice verdict.
    A voice that sounds like the contact but is flagged as AI-generated is the cloned-voice
    scam this app exists to stop, so it is never shown as a match."""
    if deepfake_verdict == "fake":
        return "no_match", "deepfake_suspected"
    if error_code or not decision:
        code = error_code or "insufficient_speech"
        return "review", ("err_" + code) if code in ERROR_REASONS else "err_other"
    return classify({"result": {"decision": decision, "similarity": similarity}})


ERROR_REASONS = {
    "audio_too_short": "The recording was too short to check.",
    "audio_too_long": "The recording was too long (60 s maximum).",
    "insufficient_speech": "Not enough clear speech in the recording.",
    "silent_audio": "The recording was silent.",
    "corrupt_audio": "The audio file could not be read.",
    "speaker_not_found": "This contact's voice profile was not found in Eidos. Re-enroll the contact.",
    "insufficient_credits": "The Eidos account is out of credits.",
    "network_error": "Eidos could not be reached.",
    "missing_api_key": "No Eidos API key is configured.",
    "stream_auth": "Eidos refused the API key for the live stream.",
    "stream_permission": "The API key is not allowed to use live streams (needs speakers:verify).",
    "too_many_streams": "Too many live checks are running on this Eidos account. Try again in a minute.",
    "stream_failed": "The live connection to Eidos failed.",
}


def next_steps(outcome, request_type, reason_code=None, age_group=None, suggested_request=None):
    """Step codes; the browser shows them in the staff member's language."""
    effective = request_type
    if request_type == "checkin" and suggested_request:
        effective = suggested_request  # the caller's own words say this is not a routine call
    _, sensitive = REQUEST_TYPES.get(effective, REQUEST_TYPES["checkin"])
    if reason_code == "deepfake_suspected":
        steps = ["step_deepfake", "step_dont_act", "step_end_callback", "step_tell_supervisor"]
    elif outcome == "match":
        steps = ["step_sensitive", "step_callback_first", "step_signoff"] if sensitive else ["step_continue"]
    elif outcome == "no_match":
        steps = ["step_dont_act", "step_end_callback", "step_tell_supervisor"]
    else:
        steps = ["step_unverified", "step_secret_question", "step_retry", "step_mark_outcome"]
    if effective != request_type and outcome != "no_match":
        steps.insert(0, "step_auto_sensitive")
    if age_group == "possible_child":
        steps.insert(0, "step_child")
    return {"steps": steps, "sensitive": sensitive, "request_type": effective, "chosen_request_type": request_type}
