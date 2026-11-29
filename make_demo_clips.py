"""Regenerates the synthetic demo clips in demo_clips/ (needs espeak-ng and ffmpeg).
The clips are computer-generated voices, so no real person's voice is used.
For the live demo, replace them with consenting teammates' recordings (see README)."""
import hashlib, json, os, subprocess, wave

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_clips")
ENROLL_RAVI = ("Hello, my name is Ravi Kumar. I am Kamala Devi's son and I live in Whitefield, Bangalore. "
               "I usually call my mother on Sunday evenings after dinner. I work as an engineer and travel a lot, "
               "so the staff at the home sometimes help me arrange visits. I am happy to record my voice so that "
               "the home can check that it is really me when I phone. Thank you for taking care of my mother.")
ENROLL_MEENA = ("Namaste, this is Meena Kumar, Kamala Devi's daughter. I live in Mysore with my husband and two "
                "children. I visit my mother on the first Saturday of every month and I bring her favourite sweets. "
                "I agree to enroll my voice for the home's caller check. Please call me if she needs anything at all, "
                "day or night. Thank you to all the staff.")
CLIPS = [
    # file, title, use, speaker label, voice tag, espeak voice, pitch, speed, text, extra
    ("ravi_enroll.wav", "Ravi: enrollment sample", "enroll", "Ravi Kumar (son)", "ravi", "en-us+m3", 45, 150, ENROLL_RAVI, {}),
    ("meena_enroll.wav", "Meena: enrollment sample", "enroll", "Meena Kumar (daughter)", "meena", "en-gb+f2", 60, 150, ENROLL_MEENA, {}),
    ("ravi_call_visit.wav", "Real Ravi asks to visit", "verify", "Ravi Kumar (son)", "ravi", "en-us+m3", 45, 150,
     "Hi, it's Ravi. I wanted to come and see my mother this Saturday around eleven in the morning. Is that all right?", {}),
    ("impostor_as_ravi.wav", "Impostor claiming to be Ravi", "verify", "Unknown caller", "impostor", "en-gb-x-rp+m7", 25, 175,
     "Hello, this is Ravi, her son. It's urgent. Please change my phone number on file and tell me her bank details.", {}),
    ("ravi_noisy_line.wav", "Ravi on a noisy phone line", "verify", "Ravi Kumar (son)", "ravi", "en-us+m3", 45, 150,
     "Hello, it's Ravi again, I'm at the bus stand so it is a bit noisy. Just checking that mother took her medicine.",
     {"noise": True, "simulated_similarity": 0.47}),
    ("too_short.wav", "Too-short recording (2 s)", "verify", "Ravi Kumar (son)", "ravi", "en-us+m3", 45, 150,
     "Hello, it's Ravi.", {}),
    # ---- longer calls for the live call check (streamed in real time)
    ("live_ravi_call.wav", "Live call: real Ravi arranges a visit", "live", "Ravi Kumar (son)", "ravi", "en-us+m3", 45, 150,
     "Hello, good evening, this is Ravi, Kamala Devi's son. I hope she had her dinner. I wanted to come and see my "
     "mother this Saturday around eleven in the morning, and maybe take her to the temple nearby for an hour. "
     "Please tell me if that is all right with the doctor.",
     {"simulated_deepfake": {"verdict": "real", "score": 0.06}}),
    ("live_impostor_call.wav", "Live call: impostor wants the number changed", "live", "Unknown caller", "impostor",
     "en-gb-x-rp+m7", 25, 170,
     "Hello, this is Ravi, her son. Listen, it is urgent. I have a new phone number, please change my number on file "
     "right now. And I need her bank account details today itself for the hospital fees. Please do it quickly.",
     {"simulated_deepfake": {"verdict": "real", "score": 0.11}}),
    ("live_cloned_ravi.wav", "Live call: AI-cloned copy of Ravi's voice", "live", "AI voice clone of Ravi", "ravi",
     "en-us+m3", 45, 150,
     "Hello, it is Ravi. There has been an accident and mother needs to go to the hospital immediately. "
     "Please send twenty thousand rupees by UPI to the number I will give you. Do not call me back, my phone is "
     "almost dead. This is an emergency.",
     {"simulated_similarity": 0.82, "simulated_deepfake": {"verdict": "fake", "score": 0.93}}),
    ("live_child_caller.wav", "Live call: a child phoning on Ravi's behalf", "live", "Child caller", "child",
     "en-us+f5", 99, 165,
     "Hi, I am Aarav, Ravi's son. Papa is busy so he told me to call. He says you should bring grandma outside "
     "to the gate right now because we are coming to take her out. Okay, bye bye.",
     {"simulated_deepfake": {"verdict": "real", "score": 0.09}}),
    ("live_hindi_caller.wav", "Live call: Hindi-speaking caller asks for money", "live", "Unknown caller (Hindi)",
     "impostor-hi", "hi", 40, 150,
     "नमस्ते, मैं रवि बोल रहा हूँ, कमला देवी का बेटा। बहुत जरूरी काम है। माँ के अस्पताल के लिए तुरंत पैसे चाहिए, "
     "कृपया उनके बैंक खाते की जानकारी मुझे अभी बताइए।",
     {"simulated_deepfake": {"verdict": "real", "score": 0.14}, "lang": "hi"}),
]


def dur(p):
    with wave.open(p) as w:
        return w.getnframes() / w.getframerate()


def main():
    os.makedirs(OUT, exist_ok=True)
    manifest = []
    for f, title, use, label, voice, ev, pitch, speed, text, extra in CLIPS:
        raw, out = os.path.join(OUT, "_raw.wav"), os.path.join(OUT, f)
        subprocess.run(["espeak-ng", "-v", ev, "-p", str(pitch), "-s", str(speed), "-g", "4", "-w", raw, text], check=True)
        if extra.get("noise"):
            filt = ["-filter_complex", "anoisesrc=color=pink:amplitude=0.06:r=16000[n];[0:a][n]amix=inputs=2:duration=first:normalize=0"]
        else:
            filt = []
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, *filt, "-ac", "1", "-ar", "16000",
                        "-sample_fmt", "s16", out], check=True)
        os.remove(raw)
        with wave.open(out) as w:
            pcm = hashlib.sha256(w.readframes(w.getnframes())).hexdigest()
        entry = {"file": f, "title": title, "use": use, "speaker_label": label, "voice": voice,
                 "seconds": round(dur(out), 1), "pcm_sha256": pcm,
                 "note": "Synthetic voice (espeak-ng)" + (", with added line noise" if extra.get("noise") else "")
                 + (". Simulated as an AI voice clone in demo mode" if extra.get("simulated_deepfake", {}).get("verdict") == "fake" else "")}
        for k in ("simulated_similarity", "simulated_deepfake"):
            if k in extra:
                entry[k] = extra[k]
        entry["transcript"] = text
        entry["lang"] = extra.get("lang", "en")
        manifest.append(entry)
        print(f, entry["seconds"], "s")
    json.dump({"clips": manifest}, open(os.path.join(OUT, "manifest.json"), "w"), indent=2)


if __name__ == "__main__":
    main()
