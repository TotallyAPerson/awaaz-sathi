# Awaaz Sathi: voice safety for elder-care homes

**CMRIT × DetectifAI hackathon (Anantha AI), Track 02 "Voice as a Key". Uses DetectifAI Eidos speaker verification.**

People sometimes phone care homes pretending to be a resident's son, daughter or another trusted contact. They might ask staff to change a phone number, arrange a visit or pass on an "urgent" instruction. Awaaz Sathi lets care staff check, in a few seconds, whether the caller sounds like the approved family contact they claim to be. Unclear cases go to a person for review.

> A voice match is a **signal, not proof**. Awaaz Sathi never approves anything by itself. For any sensitive request, staff still call back on the number on file and follow the home's own procedure.

## New for the final round (judges' feedback)

| Judges asked | What we built |
|---|---|
| Verify the voice **in real time**, not from a recording | **Live call** page. Audio streams from the browser (microphone next to the phone on speaker, or a demo call) through our backend to the **Eidos live-call stream** (`wss://platform.detectif.ai/v1/stream`, `checks=verify,deepfake`). Eidos usually answers within **3 to 5 seconds of speech** and the screen updates while the caller is still talking. The same stream runs DetectifAI's **AI-voice (deepfake) check**, so a cloned voice that "matches" is still flagged. |
| **Transcribe** the calls so the ones left to verify can be sorted | Calls are transcribed on this computer with offline speech-to-text (faster-whisper). Words are tagged by topic (money, number change, visit, medical, urgency, private details) and each call gets a **risk score**. The new **Review queue** lists unresolved calls highest risk first, searchable by transcript, with topic filters. |
| Tell **children** from **adult** callers | A rough **child / adult hint** from voice pitch, computed live. A likely child caller gets an extra step: do not take instructions, speak to an adult contact. |
| More **Indian languages** | Interface in **16 languages**: English, हिन्दी, ಕನ್ನಡ, தமிழ், తెలుగు, മലയാളം, मराठी, বাংলা, ગુજરાતી, ਪੰਜਾਬੀ, ଓଡ଼ିଆ, اردو (right to left), অসমীয়া, कोंकणी, मैथिली, नेपाली. Transcription covers all of them except Odia (the speech model doesn't support it); Konkani and Maithili are transcribed with the closest supported language (Marathi, Hindi). |

## What it does

1. A staff member signs in and adds a **resident** and their **approved contacts**, including a call-back number on file.
2. The contact's **consent** is recorded (who gave it, when, and which staff member took it). Then the contact's voice is **enrolled** with Eidos (`POST /v1/speakers/enroll`). Each contact can have up to 5 samples.
3. When someone calls claiming to be that contact, staff open **Live call**, pick the claimed contact and what the caller is asking for, and press **Start live check** while the caller talks. (Or use **Check a recording** to upload or record a clip.)
4. The backend checks the voice with Eidos **against the claimed contact's `speaker_id`**, never the resident's: live through the stream, or with `POST /v1/speakers/verify` for a recording.
5. Staff see **Match**, **No match** or **Needs human review**, with the similarity score, the Eidos request and operation IDs, and clear next steps that depend on how sensitive the request is.
6. Staff record the **follow-up** (confirmed by call-back, escalated, or caller rejected). Every attempt is kept in **History**. The dashboard warns about **repeated failed attempts** against the same contact.
7. **Calibration page.** The team runs labelled test clips ("same person" or "different person pretending") through Eidos. A chart shows where the scores fall, and the app suggests the human-review zone. Test clips stay out of the call history.
8. **Review queue**: calls that still need a person, sorted by risk, with transcripts, topic chips, AI-voice and child flags.
9. **16-language** interface (top-right language menu), plus a **Large text** mode for care staff. Both choices are remembered in the browser.

### How the three outcomes are decided

| Eidos says | Similarity | Awaaz Sathi shows |
|---|---|---|
| `match` | at least 0.50 | ✅ Match. Sensitive requests still need a call-back. |
| `match` | below 0.50 | ⚠️ Needs human review (weak match) |
| `no_match` | above 0.35 | ⚠️ Needs human review (borderline) |
| `no_match` | 0.35 or less | ⛔ No match |
| error: too short, not enough speech, silent, Eidos unreachable, out of credits… | none | ⚠️ Needs human review, with the reason |

Eidos makes the match or no-match decision. The two review bands are **our own** settings. They start from `WEAK_MATCH_BELOW` and `BORDERLINE_NO_MATCH_ABOVE` in `.env`, and the **Calibration** page can change them. Set them from your own consenting test recordings. Eidos similarity runs from −1 to 1 and is not a percentage.

## Run it on Windows

You need Python 3.10 or newer.

1. Double-click **`setup.bat`**. It installs the packages, creates a `.env` file and downloads the speech-to-text model (optional, about 150 MB).
2. (For live Eidos) Open `.env` in Notepad and paste your key from platform.detectif.ai → API keys:
   `EIDOS_API_KEY=dk_...`
3. (Once, before the demo) Double-click **`live_selftest.bat`**. It enrolls a temporary test voice, streams a call to the real Eidos live stream, prints what Eidos sends back, and deletes the test voice. If you see a `verification` message, live calls work on this network.
4. Double-click **`run.bat`**. The browser opens at http://127.0.0.1:5000.
5. Sign in as **staff / awaaz123** (or **admin / admin123**).

Use Chrome or Edge. The microphone works on `127.0.0.1`/`localhost` without HTTPS.

Settings in `.env`: `STREAM_DEEPFAKE=1` runs the AI-voice check in the live stream (set 0 to turn it off), `TRANSCRIBE=auto` uses speech-to-text when installed (`off` to disable), `WHISPER_MODEL=base` (`small` is more accurate but slower).

On Mac or Linux, run `./run.sh`.

The API key stays in `.env` on the server. The browser only talks to our Flask backend, and the backend adds the `Authorization: Bearer` header. `.env` is in `.gitignore`, so **don't commit it**.

## Demo mode and live mode

The badge in the top-right corner shows the mode. Click it to switch.

- **LIVE EIDOS** calls the real API. It is the default when a key is set.
- **DEMO MODE** simulates Eidos offline. It needs no network and uses no credits, so it works as a backup if the venue Wi-Fi fails. Every simulated result is labelled "simulated".

A contact enrolled in one mode is checked in that same mode. The app tells you if you need to switch.

### Prepared clips (`demo_clips/`)

The clips are **synthetic computer voices** made with espeak-ng (`make_demo_clips.py`), so no real person's voice is used.

| Clip | Use | Demo-mode result |
|---|---|---|
| `ravi_enroll.wav` (31 s) | Enroll Ravi | enrolled |
| `meena_enroll.wav` (27 s) | Enroll Meena | enrolled |
| `ravi_call_visit.wav` | "Ravi" asks to visit | ✅ Match |
| `impostor_as_ravi.wav` | Different voice claims to be Ravi, asks to change the number | ⛔ No match |
| `ravi_noisy_line.wav` | Ravi on a noisy line | ⚠️ Review (weak match) |
| `too_short.wav` (2 s) | Too-short clip | ⚠️ Review (audio too short) |
| `live_ravi_call.wav` (21 s) | Live call: real Ravi arranges a visit | ✅ Match, decided early |
| `live_impostor_call.wav` (16 s) | Live call: impostor wants the number changed | ⛔ No match |
| `live_cloned_ravi.wav` (20 s) | Live call: AI clone of Ravi asks for urgent hospital money | voice "matches", AI-voice check says fake → ⛔ No match, risk 100 |
| `live_child_caller.wav` (15 s) | Live call: a child says he is Ravi's son | ⛔ No match + child hint |
| `live_hindi_caller.wav` (15 s) | Live call: Hindi-speaking caller asks for money | ⛔ No match, Hindi transcript with money / urgent tags |

In demo mode the live stream, the AI-voice verdicts and (without speech-to-text) the transcripts are simulated from `manifest.json`, and labelled so.

**For the live demo, use real consenting voices.** Hackathon rule 02 says to use only your own voices or teammates' voices, with permission. Have teammate A enroll as "Ravi" by recording in the browser (15 to 60 s). Then teammate A calls in for a match, and teammate B claims to be Ravi for a no match. The synthetic clips also work in live mode, but Eidos is built for human voices, so treat their live scores as a curiosity.

### Suggested 3-minute demo script

1. Dashboard → **Load demo resident**. This adds Kamala Devi, Room 12, with Ravi (son) and Meena (daughter).
2. Residents & contacts → Ravi → **Enroll voice**. Read out the consent text, tick the box, then record (or pick `ravi_enroll.wav`) → **Send to Eidos**.
3. **Live call** → Ravi → microphone. Teammate A (enrolled as Ravi) talks: ✅ **Match** within a few seconds, while still talking. Then teammate B says they are Ravi: ⛔ **No match**.
4. Demo clip `live_cloned_ravi.wav`: the voice tile goes green, then the **AI-voice check** turns it red. This is the point of running both checks live.
5. Demo clip `live_child_caller.wav`: the **child hint** appears and the steps say to speak to an adult.
6. Demo clip `live_hindi_caller.wav`: Hindi transcript, money and urgency tags, high risk.
7. **Review queue**: the risky calls on top; search "hospital"; record "Confirmed by call-back". Switch the language to தமிழ் or اردو to show the interface.

## Privacy and safety choices

- **Consent first.** Enrollment is blocked until consent is recorded, along with who gave it and which staff member took it.
- **No raw audio kept.** Uploaded and recorded audio is deleted from the server as soon as Eidos responds. Live call audio is only held in memory during the call. The database stores metadata, the Eidos IDs, the outcomes and the **call transcript as text** (so the review queue can be searched). (Eidos itself keeps uploaded audio for 30 days according to its docs.)
- **Transcription and the child hint run on this computer.** No audio goes anywhere except Eidos.
- **Removal.** Removing a contact deletes their voice profile at Eidos.
- **The contact's speaker_id**, not the resident's, is used for every check.
- **Idempotency-Key** is sent on every enroll and verify request. Retries on 429/5xx reuse the same key, so there is no double charge. Request and operation IDs are stored for troubleshooting.
- **The API key never reaches the browser.** The browser streams to our backend, and the backend opens the Eidos stream with the key in the `Authorization` header (Eidos refuses keys in URLs).
- **Staff sign-in** is required for every API route and the live-call WebSocket, and an audit table logs logins, consent, enrollment, removal and reviews.
- **A manual route** exists for noise, illness, an ageing voice or Eidos being down: those cases always become "Needs human review".

## Project layout

```
app.py              Flask backend: auth, residents/contacts, enroll, verify, history, dashboard, review queue, /ws/call
livecall.py         Live call: relays browser audio to the Eidos live stream (or a demo simulator), runs pitch + transcript alongside
eidos.py            Eidos client (live, with retries and idempotency) + offline demo simulator
rules.py            Match / no match / review rules and the "what to do now" steps
transcribe.py       Optional offline speech-to-text (faster-whisper), in short pieces during the call
topics.py           Topic words in 16 languages and the risk score used to sort the review queue
voiceage.py         Voice-pitch tracker for the child / adult hint
live_selftest.py    Checks the real Eidos live stream from this computer (live_selftest.bat)
db.py               SQLite schema (data/awaaz_sathi.db, created on first run)
config.py           Settings; reads .env
templates/index.html, static/app.js, static/style.css   Staff web app
static/pcm-worklet.js   Turns microphone audio into 16 kHz PCM in 100 ms pieces for the stream
static/i18n*.js     Interface text in 16 languages
demo_clips/         Synthetic demo audio + manifest.json
make_demo_clips.py  Regenerates the demo clips (needs espeak-ng + ffmpeg)
setup.bat, run.bat, run.sh
```

## Known limits (honest list)

- There's no phone-system integration yet. Staff put the phone on speaker next to the computer. Eidos's stream accepts telephone audio (8 kHz mu-law), so a next step is plugging it into an Exotel or Twilio media stream.
- The live stream and speech-to-text were tested here against a mock of the Eidos stream and in demo mode. Run `live_selftest.bat` with your key before the demo.
- The child / adult hint uses voice pitch only. Women and some men with high voices can read as "possible child", and older children can read as adult. It is a prompt to be careful, never a decision.
- The AI-voice (deepfake) check comes from DetectifAI's stream. Like the voice match, it is a signal.
- The review-band thresholds are a starting guess and need calibration with real voices.
- The demo accounts and passwords are hard-coded seeds. Change them before any real use.
- The dev server is Flask's built-in one. It's fine for a demo, but not for production.
- All non-English text was machine-written and should be checked by native speakers. Hindi and Kannada cover every screen. The other thirteen languages cover the screens staff use daily; calibration and setup help stay in English. Names and relationships typed by staff are shown as typed.
- Calibration suggestions need at least 2 same-person and 2 different-person clips. More clips from more people give a better zone.
