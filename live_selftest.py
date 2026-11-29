"""Checks the REAL Eidos live-call stream from this computer, before a demo.

    python live_selftest.py            (or double-click live_selftest.bat)

What it does, using the key in .env:
  1. Enrolls a temporary test speaker with demo_clips/ravi_enroll.wav (a synthetic voice).
  2. Streams demo_clips/live_ravi_call.wav to wss://platform.detectif.ai/v1/stream in real time
     (100 ms chunks, like the browser does) with checks=verify,deepfake.
  3. Prints every message Eidos sends back, then the verdict.
  4. Deletes the temporary speaker again.

It costs a few seconds of Eidos credits. Add --fast to stream faster than real time,
or --clip <file> to stream a different WAV.
"""
import argparse
import json
import sys
import threading
import time
import uuid

import config
import eidos
import livecall
import voiceage


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", default="demo_clips/live_ravi_call.wav")
    ap.add_argument("--enroll", default="demo_clips/ravi_enroll.wav")
    ap.add_argument("--fast", action="store_true", help="stream 4x faster than real time")
    ap.add_argument("--no-deepfake", action="store_true")
    args = ap.parse_args()

    if not config.EIDOS_API_KEY:
        sys.exit("No EIDOS_API_KEY in .env. Paste your key there first (never in the code).")
    try:
        import websockets  # noqa: F401
    except ImportError:
        sys.exit("The 'websockets' package is missing. Run setup.bat again.")

    client = eidos.LiveEidos(config.EIDOS_API_KEY, config.EIDOS_BASE_URL)
    speaker_id = "selftest_" + uuid.uuid4().hex[:10]
    print("1) Enrolling temporary speaker", speaker_id, "with", args.enroll)
    try:
        r = client.enroll(args.enroll, speaker_id, "Awaaz Sathi self-test", eidos.new_idempotency_key())
    except eidos.EidosError as e:
        sys.exit("   Enroll failed: %s %s" % (e.code, e))
    print("   ok:", json.dumps(r)[:300])

    done = threading.Event()
    closed = {}

    def on_msg(m):
        print("   <-", json.dumps(m)[:400])
        if m.get("type") == "completed":
            done.set()

    def on_close(code, reason):
        closed.update(code=code, reason=reason)
        done.set()

    try:
        print("2) Opening the live stream (checks=%s)" % ("verify" if args.no_deepfake else "verify,deepfake"))
        try:
            st = livecall.LiveStream(speaker_id, "selftest-" + uuid.uuid4().hex[:8],
                                     not args.no_deepfake, on_msg, on_close)
        except Exception as e:
            print("   Could not open the stream:", e)
            print("   A 401 means the key is wrong; 403 means it lacks stream permission;"
                  " a timeout usually means the network blocks WebSockets.")
            return 1
        pcm = voiceage.read_pcm16k(args.clip)
        if not pcm:
            print("   Could not read", args.clip, "(needs a WAV file)")
            return 1
        step = 3200  # 100 ms of 16 kHz 16-bit mono
        delay = 0.025 if args.fast else 0.1
        print("   streaming %.1f s of audio from %s" % (len(pcm) / 32000, args.clip))
        t0 = time.time()
        for i in range(0, len(pcm), step):
            if done.is_set():
                break
            st.send_audio(pcm[i:i + step])
            time.sleep(max(0, t0 + (i // step + 1) * delay - time.time()))
        print("3) Audio sent, asking Eidos to finish")
        st.stop()
        done.wait(30)
        if closed:
            print("   stream closed:", closed)
        try:
            st.close()
        except Exception:
            pass
    finally:
        print("4) Deleting temporary speaker")
        try:
            client.delete(speaker_id)
            print("   deleted")
        except eidos.EidosError as e:
            print("   could not delete (%s). Remove %s from the Eidos dashboard." % (e.code, speaker_id))
    print("\nIf you saw a 'verification' message above, live calls will work in the app.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
