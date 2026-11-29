"""Tags a call transcript with what the caller is asking about, and scores how risky the
call is, so the human-review queue can be sorted (riskiest first) and filtered.

Simple keyword lists in English, romanised Hindi and the scripts of the app's languages.
They are a sorting aid for staff, not a decision. Add words your callers really use.
"""
import re

TOPIC_WORDS = {
    "money": [
        "money", "bank", "account", "upi", "gpay", "google pay", "paytm", "phonepe", "transfer", "payment", "pay ",
        "otp", "pin", "card", "cash", "rupees", "lakh", "fees", "loan", "cheque", "deposit",
        "paisa", "paise", "rupaye", "khata", "पैसा", "पैसे", "बैंक", "खाता", "रुपये", "ओटीपी", "भुगतान",
        "ಹಣ", "ಬ್ಯಾಂಕ್", "ಖಾತೆ", "ರೂಪಾಯಿ", "பணம்", "வங்கி", "டబ్బు", "బ్యాంక్", "പണം", "ബാങ്ക്",
        "पैसे", "টাকা", "ব্যাংক", "પૈસા", "બેંક", "ਪੈਸੇ", "ਬੈਂਕ", "ଟଙ୍କା", "ବ୍ୟାଙ୍କ", "پیسے", "بینک", "টকা", "বেংক", "पैसो", "पयशे", "बँक",
    ],
    "contact_change": [
        "change my number", "new number", "phone number", "change the number", "update my number", "different number",
        "email", "address change", "number badal", "naya number", "नंबर बदल", "नया नंबर", "फोन नंबर",
        "ಸಂಖ್ಯೆ ಬದಲಿಸಿ", "ಹೊಸ ನಂಬರ್", "புதிய எண்", "కొత్త నంబర్", "പുതിയ നമ്പർ", "नवीन नंबर", "নতুন নম্বর",
        "નવો નંબર", "ਨਵਾਂ ਨੰਬਰ", "ନୂଆ ନମ୍ବର", "نیا نمبر", "নতুন নম্বৰ", "नयाँ नम्बर", "नवो नंबर", "नव नंबर",
    ],
    "visit": [
        "visit", "come and see", "come to see", "pick her up", "pick him up", "take her out", "take him out",
        "outside", "gate", "temple", "drop her", "milne", "मिलने", "मिलना", "बाहर", "ले जाना",
        "ಭೇಟಿ", "ಹೊರಗೆ", "பார்க்க", "வெளியே", "కలవడానికి", "బయటకు", "കാണാൻ", "പുറത്ത്", "भेटायला",
        "দেখা করতে", "મળવા", "ਮਿਲਣ", "ଦେଖା", "ملنے", "লগ কৰিবলৈ", "भेट्न", "भेटूंक", "भेंट करय",
    ],
    "medical": [
        "medicine", "tablet", "doctor", "hospital", "clinic", "surgery", "operation", "ambulance", "blood",
        "dawai", "dawa", "दवा", "दवाई", "डॉक्टर", "अस्पताल", "ಔಷಧ", "ವೈದ್ಯ", "ಆಸ್ಪತ್ರೆ", "மருந்து", "மருத்துவமனை",
        "మందు", "ఆసుపత్రి", "മരുന്ന്", "ആശുപത്രി", "औषध", "রুগ্ন", "ওষুধ", "হাসপাতাল", "દવા", "હોસ્પિટલ",
        "ਦਵਾਈ", "ਹਸਪਤਾਲ", "ଔଷଧ", "ଡାକ୍ତରଖାନା", "دوا", "ہسپتال", "হস্পিতাল", "চিকিৎসালয়", "औषधि", "इस्पितळ", "दवाइ",
    ],
    "urgent": [
        "urgent", "emergency", "immediately", "right now", "right away", "quickly", "hurry", "asap", "today itself",
        "jaldi", "turant", "abhi", "जल्दी", "तुरंत", "अभी", "ತುರ್ತು", "ಬೇಗ", "ಈಗಲೇ", "அவசரம்", "உடனே",
        "అత్యవసరం", "వెంటనే", "അടിയന്തരം", "ഉടനെ", "लगेच", "তাড়াতাড়ি", "এখনই", "તાત્કાલિક", "ਤੁਰੰਤ",
        "ଜରୁରୀ", "فوری", "جلدی", "জৰুৰী", "এতিয়াই", "तुरुन्तै", "अहिले नै", "तातडीन", "बेगीन",
    ],
    "private_info": [
        "address", "aadhaar", "aadhar", "pan card", "date of birth", "password", "details", "documents", "report",
        "pata", "आधार", "जानकारी", "ವಿಳಾಸ", "ಆಧಾರ್", "முகவரி", "ஆதார்", "చిరునామా", "ആധാർ", "पत्ता",
        "ঠিকানা", "સરનામું", "ଠିକଣା",
    ],
}

# How much each signal adds to the 0-100 risk score used to sort the review queue.
TOPIC_RISK = {"money": 20, "contact_change": 15, "private_info": 15, "urgent": 10, "visit": 5, "medical": 5}
OUTCOME_RISK = {"no_match": 40, "review": 25, "match": 0}

# A suggested request type when staff left it as a routine call but the words say otherwise.
TOPIC_TO_REQUEST = [("money", "urgent"), ("contact_change", "contact_change"), ("private_info", "info"),
                    ("urgent", "urgent"), ("visit", "visit")]


def _has(text, word):
    # Latin-script words must match whole words ("pin" should not match "keeping");
    # Indian-script words are matched as substrings so that suffixes still match.
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None
    return word in text


def tag(text):
    """Topics mentioned in the transcript, with the words that matched."""
    if not text:
        return {}
    low = " " + re.sub(r"\s+", " ", text.lower()) + " "
    found = {}
    for topic, words in TOPIC_WORDS.items():
        hits = sorted({w.strip() for w in words if _has(low, w.strip().lower())})
        if hits:
            found[topic] = hits[:6]
    return found


def suggest_request(found):
    for topic, req in TOPIC_TO_REQUEST:
        if topic in found:
            return req
    return None


def risk(outcome, sensitive, topics, deepfake_verdict=None, age_group=None, repeat_failures=0):
    score = OUTCOME_RISK.get(outcome, 25)
    score += 15 if sensitive else 0
    score += sum(TOPIC_RISK.get(t, 0) for t in (topics or {}))
    score += 40 if deepfake_verdict == "fake" else 0
    score += 15 if age_group == "possible_child" else 0
    score += 10 if repeat_failures else 0
    return min(100, score)


def risk_level(score):
    return "high" if score >= 60 else "medium" if score >= 30 else "low"
