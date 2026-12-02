import re
import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from rapidfuzz import fuzz
import httpx

from backend.config import settings

logger = logging.getLogger("agriguard.chatbot")

SEVERITY_LABELS_I18N = {
    "hi": {"Low": "कम", "Medium": "मध्यम", "High": "अधिक"},
    "pa": {"Low": "ਘੱਟ", "Medium": "ਦਰਮਿਆਨੀ", "High": "ਜ਼ਿਆਦਾ"},
}

EXPLICIT_LANG_PATTERNS = {
    "hi": [
        r"\b(in hindi|hindi me|hindi mein|hindi language|explain in hindi|speak hindi)\b",
        r"(हिंदी में|हिन्दी में)"
    ],
    "pa": [
        r"\b(in punjabi|punjabi vich|punjabi me|punjabi mein|punjabi language|explain in punjabi|speak punjabi)\b",
        r"(ਪੰਜਾਬੀ ਵਿੱਚ|ਪੰਜਾਬੀ ਵਿਚ)"
    ],
    "en": [
        r"\b(in english|english me|english mein|explain in english|speak english)\b",
        r"(अंग्रेजी में|ਅੰਗਰੇਜ਼ੀ ਵਿੱਚ)"
    ]
}


# Localized quick suggestion chips
QUICK_CHIPS_BY_LANG = {
    "en": [
        "How do I treat this?",
        "Organic option?",
        "Will it spread?",
        "How long to recover?",
        "Is it safe to harvest?"
    ],
    "hi": [
        "इसका इलाज कैसे करें?",
        "कोई देसी या जैविक उपाय?",
        "क्या यह दूसरे पौधों में फैलेगा?",
        "ठीक होने में कितने दिन लगेंगे?",
        "क्या फसल काटना सुरक्षित है?"
    ],
    "pa": [
        "ਇਸਦਾ ਇਲਾਜ ਕਿਵੇਂ ਕਰੀਏ?",
        "ਕੋਈ ਜੈਵਿਕ ਜਾਂ ਦੇਸੀ ਤਰੀਕਾ?",
        "ਕੀ ਇਹ ਦੂਜੇ ਪੌਦਿਆਂ 'ਚ ਫੈਲੇਗੀ?",
        "ਠੀਕ ਹੋਣ 'ਚ ਕਿੰਨੇ ਦਿਨ ਲੱਗਣਗੇ?",
        "ਕੀ ਫ਼ਸਲ ਕੱਟਣੀ ਸੁਰੱਖਿਅਤ ਹੈ?"
    ]
}

DEFAULT_QUICK_CHIPS = QUICK_CHIPS_BY_LANG["en"]

# Multilingual intent pattern definitions (English, Hindi transliteration + Devanagari, Punjabi transliteration + Gurmukhi)
INTENT_PATTERNS = {
    "greeting": [
        r"^(hello|hi|hey|namaste|pranam|kisan bhai|sasrikal|sat sri akal|good morning|good evening)\b",
        r"(नमस्ते|प्रणाम|सत श्री अकाल|ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ|ਹੈਲੋ|हैलो)"
    ],
    "thanks": [
        r"\b(thanks|thank you|shukriya|dhanyawad|dhanvaad|mehrbani|thx)\b",
        r"(धन्यवाद|शुक्रिया|ਧੰਨਵਾਦ|ਸ਼ੁਕਰੀਆ)"
    ],
    "what_is_this": [
        r"\b(what is this|which disease|identify|kya rog hai|kya bimari hai|rog kya hai|bimari kaun si hai|bimaari|disease name|ki bimari hai|ki rog hai)\b",
        r"(क्या रोग है|कौन सी बीमारी|रोग का नाम|यह क्या बीमारी|ਕੀ ਬਿਮਾਰੀ ਹੈ|ਕਿਹੜੀ ਬਿਮਾਰੀ)"
    ],
    "symptoms": [
        r"\b(symptom|symptoms|lakshan|sign|signs|pechan|nishan|kive pata lagge|looks like)\b",
        r"(लक्षण|पहचान|निशान|ਲੱਛਣ|ਪਛਾਣ|ਨਿਸ਼ਾਨ)"
    ],
    "causes": [
        r"\b(cause|causes|why did this happen|kyun hua|karan|reason|karan kya hai|kive hoya)\b",
        r"(कारण|क्यों हुआ|किस वजह|ਕਿਉਂ ਹੋਇਆ|ਕਾਰਨ)"
    ],
    "spread_to_other_plants": [
        r"\b(other plants|neighboring|dusre paudhe|dusre paudhon|doosre khet|bagal wale|baki fasal|fail jayega|bakiya nu vi)\b",
        r"(दूसरे पौधों|अन्य पौधों|बाकी फसल|ਦੂਜੇ ਪੌਦਿਆਂ|ਦੂਜੇ ਪੌਦੇ|ਬਾਕੀ ਫ਼ਸਲ)"
    ],
    "how_it_spreads": [
        r"\b(how does it spread|spread|failta|phailta|failega|failegi|transmission|hawa se|paani se|kive failda|failda)\b",
        r"(कैसे फैलता|कैसे फैलेगा|फैलता|फैलेगा|फैलेगी|ਕਿਵੇਂ ਫੈਲਦਾ|ਫੈਲਦਾ|ਫੈਲੇਗੀ)"
    ],
    "organic_alternative": [
        r"\b(organic|natural|home remedy|neem|desi ilaj|gharelu upchar|jaivik|qudrat|bina chemical|desi tarika)\b",
        r"(जैविक|नीम|देसी|घरेलू|जैव|ਜੈਵਿਕ|ਦੇਸੀ|ਕੁਦਰਤੀ|ਘਰੇਲੂ)"
    ],
    "chemical_safety": [
        r"\b(chemical safety|pesticide safety|fungicide safety|keetnashak|dawai precaution|side effect|ppe|kitnashak|protective gear)\b",
        r"(कीटनाशक सुरक्षा|फफूंदनाशक सुरक्षा|दवा सावधानी|सुरक्षा नियम|ਕੀਟਨਾਸ਼ਕ ਸੁਰੱਖਿਆ|ਰਸਾਇਣਕ ਸੁਰੱਖਿਆ)"
    ],
    "can_I_harvest": [
        r"\b(harvest|can i eat|safe to eat|consume|kha sakte hain|tod sakte hain|katayi|fasal katna|fasal katni|mandi)\b",
        r"(खा सकते हैं|कटाई|काटना सुरक्षित|फसल काटना|तोड़ सकते|ਕੱਟਣੀ ਸੁਰੱਖਿਅਤ|ਫ਼ਸਲ ਕੱਟਣੀ|ਤੋੜ ਸਕਦੇ|ਖਾ ਸਕਦੇ)"
    ],
    "treatment": [
        r"\b(treatment|treat|cure|control|spray|medicine|dawa|davai|upchar|ilaj|roktham|ki spray kariye|kiven theek kariye|theek kare)\b",
        r"\b(high severity|low severity|medium severity|for high|for low|for medium)\b",
        r"(इलाज|उपचार|दवाई|दवा|स्प्रे|रोकथाम|ਠੀਕ ਕਰੀਏ|ਇਲਾਜ|ਦਵਾਈ|ਸਪਰੇਅ)"
    ],
    "fertilizer": [
        r"\b(fertilizer|nutrition|khad|khaad|urea|potash|npk|poshan|diet|khurak)\b",
        r"(खाद|उर्वरक|पोषण|ਖਾਦ|ਪੋਸ਼ਣ)"
    ],
    "prevention": [
        r"\b(prevention|prevent|avoid|bachav|savdhani|rok|aage na ho|kive rokiye|bacao)\b",
        r"(बचाव|सावधानी|सावधानियाँ|रोकें|ਬਚਾਓ|ਸਾਵਧਾਨੀ)"
    ],
    "recovery_time": [
        r"\b(recovery|how long|how many days|kitne din|theek hone|kab tak theek|time to cure|kine din|kinne din)\b",
        r"(कितने दिन|ठीक होने में|कितना समय|ਕਿੰਨੇ ਦਿਨ|ਠੀਕ ਹੋਣ)"
    ],
    "when_to_see_expert": [
        r"\b(expert|doctor|scientist|krishi vigyan|kvk|officer|sahab|adhikari|dikhana chahiye)\b",
        r"(कृषि वैज्ञानिक|विशेषज्ञ|अधिकारी|ਮਾਹਿਰ|ਵਿਗਿਆਨੀ)"
    ],
}

# Clean exemplar phrases for fuzzy fallback (never split regex noise)
INTENT_EXEMPLARS = {
    "greeting": ["hello", "namaste", "sat sri akal", "good morning", "नमस्ते", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ"],
    "thanks": ["thank you", "thanks", "dhanyawad", "shukriya", "धन्यवाद", "ਧੰਨਵਾਦ"],
    "what_is_this": ["what disease is this", "identify this disease", "kya bimari hai", "यह कौन सी बीमारी है", "ਇਹ ਕਿਹੜੀ ਬਿਮਾਰੀ ਹੈ"],
    "symptoms": ["what are the symptoms", "signs of disease", "bimari ke lakshan", "रोग के लक्षण", "ਬਿਮਾਰੀ ਦੇ ਲੱਛਣ"],
    "causes": ["what causes this", "why did this happen", "bimari ka karan", "रोग का कारण", "ਬਿਮਾਰੀ ਦਾ ਕਾਰਨ"],
    "how_it_spreads": ["how does it spread", "will it spread", "kaise failta hai", "यह कैसे फैलता है", "ਇਹ ਕਿਵੇਂ ਫੈਲਦੀ ਹੈ"],
    "spread_to_other_plants": ["will it spread to other plants", "dusre paudhon me failega", "क्या यह दूसरे पौधों में फैलेगा", "ਕੀ ਇਹ ਦੂਜੇ ਪੌਦਿਆਂ ਵਿੱਚ ਫੈਲੇਗੀ"],
    "treatment": ["how do i treat this", "what spray should i use", "iska ilaj kya hai", "इसका इलाज कैसे करें", "ਇਸਦਾ ਇਲਾਜ ਕਿਵੇਂ ਕਰੀਏ"],
    "organic_alternative": ["organic treatment option", "home remedy neem", "desi ilaj", "जैविक या देसी उपाय", "ਜੈਵਿਕ ਜਾਂ ਦੇਸੀ ਤਰੀਕਾ"],
    "chemical_safety": ["chemical spray safety", "protective gear while spraying", "दवा छिड़काव की सुरक्षा", "ਦਵਾਈ ਛਿੜਕਾਅ ਸੁਰੱਖਿਆ"],
    "fertilizer": ["which fertilizer to apply", "soil nutrition", "kaun si khad dale", "कौन सी खाद डालें", "ਕਿਹੜੀ ਖਾਦ ਪਾਈਏ"],
    "prevention": ["how to prevent in future", "field precautions", "bachav ke upay", "बचाव और सावधानी", "ਬਚਾਓ ਦੇ ਤਰੀਕੇ"],
    "recovery_time": ["how long to recover", "how many days to heal", "theek hone me kitne din", "ठीक होने में कितने दिन लगेंगे", "ਠੀਕ ਹੋਣ ਵਿੱਚ ਕਿੰਨੇ ਦਿਨ ਲੱਗਣਗੇ"],
    "can_I_harvest": ["is it safe to harvest", "can i eat the fruit", "fasal kaat sakte hain", "क्या फसल काटना सुरक्षित है", "ਕੀ ਫ਼ਸਲ ਕੱਟਣੀ ਸੁਰੱਖਿਅਤ ਹੈ"],
    "when_to_see_expert": ["when to consult expert", "contact agriculture officer", "विशेषज्ञ से कब मिलें", "ਮਾਹਿਰ ਨੂੰ ਕਦੋਂ ਦਿਖਾਈਏ"],
}


class AgriBotEngine:
    """Local, grounded AgriBot engine combining regex/keywords, fuzzy match, TF-IDF FAQ retrieval, and optional Ollama adapter."""

    def __init__(self):
        self._vectorizer = None
        self._i18n_kb: Optional[Dict[str, Any]] = None

    def _get_i18n_kb(self) -> Dict[str, Any]:
        if self._i18n_kb is None:
            i18n_path = Path("knowledge/diseases_i18n.json")
            if i18n_path.exists():
                try:
                    with open(i18n_path, "r", encoding="utf-8") as f:
                        self._i18n_kb = json.load(f)
                except Exception as e:
                    logger.warning(f"Could not load i18n KB: {e}")
                    self._i18n_kb = {}
            else:
                self._i18n_kb = {}
        return self._i18n_kb

    def _get_vectorizer(self):
        if self._vectorizer is None:
            try:
                from sklearn.feature_extraction.text import TfidfVectorizer
                self._vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
            except ImportError:
                self._vectorizer = False
        return self._vectorizer

    def _has_explicit_language_request(self, text: str) -> Optional[str]:
        low = text.lower()
        for lang_code, pats in EXPLICIT_LANG_PATTERNS.items():
            for pat in pats:
                if re.search(pat, low, re.IGNORECASE):
                    return lang_code
        return None

    def detect_language(self, text: str, preferred_language: Optional[str] = None) -> str:
        """Detects language from explicit request, script, or transliterated keywords, falling back to preferred_language."""
        explicit = self._has_explicit_language_request(text)
        if explicit:
            return explicit
        # Devanagari script: 0900-097F
        if re.search(r"[\u0900-\u097F]", text):
            return "hi"
        # Gurmukhi script: 0A00-0A7F
        if re.search(r"[\u0A00-\u0A7F]", text):
            return "pa"
        # Transliterated Hindi/Punjabi keywords
        hi_pa_keywords = {
            "kya", "kyun", "ilaj", "karan", "bimari", "rog", "dawa", "davai",
            "khet", "paudhe", "fasal", "kive", "hovega", "theek", "desi", "khad", "khaad",
            "batao", "samjhao", "dasso"
        }
        words = set(re.findall(r"[a-zA-Z]+", text.lower()))
        if words & hi_pa_keywords:
            if preferred_language == "pa":
                return "pa"
            return "hi_latin"
        if preferred_language in ("hi", "pa", "en"):
            return preferred_language
        return "en"

    def match_intent(self, text: str, faq_list: Optional[List[Dict[str, Any]]] = None) -> Tuple[str, float]:
        """
        Determines the intent from text via regex patterns, whole-phrase fuzzy match, and FAQ TF-IDF similarity.
        Returns: (intent_name, confidence_score)
        """
        cleaned_text = text.lower().strip()
        if not cleaned_text:
            return "unknown", 0.0

        # 1. Direct Regex / Keyword Matching
        for intent, patterns in INTENT_PATTERNS.items():
            for pat in patterns:
                if re.search(pat, cleaned_text, re.IGNORECASE):
                    return intent, 0.95

        # 2. Whole-Phrase Fuzzy Matching against Curated Exemplars
        best_intent = "unknown"
        best_score = 0.0
        for intent, phrases in INTENT_EXEMPLARS.items():
            for phrase in phrases:
                score = fuzz.token_set_ratio(phrase.lower(), cleaned_text)
                if score > best_score:
                    best_score = score
                    best_intent = intent

        if best_score >= 82.0:
            return best_intent, round(best_score / 100.0, 2)

        # 3. TF-IDF matching against Disease FAQs if available
        if faq_list:
            vec = self._get_vectorizer()
            if vec:
                try:
                    from sklearn.metrics.pairwise import cosine_similarity
                    faq_corpus = [f"{item['q']} {' '.join(item.get('keywords', []))}" for item in faq_list]
                    tfidf_mat = vec.fit_transform(faq_corpus + [cleaned_text])
                    sims = cosine_similarity(tfidf_mat[-1:], tfidf_mat[:-1])[0]
                    max_sim_idx = sims.argmax()
                    max_sim = float(sims[max_sim_idx])

                    if max_sim >= 0.35:
                        matched_q = faq_list[max_sim_idx]["q"].lower()
                        if "treat" in matched_q or "spray" in matched_q or "manage" in matched_q:
                            return "treatment", max_sim
                        if "organic" in matched_q or "natural" in matched_q:
                            return "organic_alternative", max_sim
                        if "spread" in matched_q:
                            return "spread_to_other_plants", max_sim
                        if "harvest" in matched_q or "eat" in matched_q:
                            return "can_I_harvest", max_sim
                        if "recovery" in matched_q or "long" in matched_q:
                            return "recovery_time", max_sim
                        if "symptom" in matched_q:
                            return "symptoms", max_sim
                        if "cause" in matched_q:
                            return "causes", max_sim
                        if "prevent" in matched_q:
                            return "prevention", max_sim
                        if "fertilizer" in matched_q or "nutrient" in matched_q:
                            return "fertilizer", max_sim
                        if "disease" in matched_q or "what" in matched_q:
                            return "what_is_this", max_sim
                except Exception as e:
                    logger.debug(f"TF-IDF matching fallback: {e}")

        return "unknown", 0.0

    def _resolve_severity_from_context(
        self,
        severity: Optional[str],
        user_message: str,
        recent_history: Optional[List[Dict[str, str]]]
    ) -> str:
        sev = severity if severity in ["Low", "Medium", "High"] else "Medium"
        query_lower = (user_message or "").lower()

        if any(k in query_lower for k in ["high", "अधिक", "ज़्यादा", "ज्यादा", "ਜ਼ਿਆਦਾ"]):
            return "High"
        if any(k in query_lower for k in ["low", "कम", "ਘੱਟ"]):
            return "Low"
        if any(k in query_lower for k in ["medium", "मध्यम", "ਦਰਮਿਆਨੀ"]):
            return "Medium"

        if recent_history:
            for msg in reversed(recent_history[-20:]):
                if msg.get("role") != "user":
                    continue
                content_lower = msg.get("content", "").lower()
                if any(k in content_lower for k in ["high", "अधिक", "ज़्यादा", "ज्यादा", "ਜ਼ਿਆਦਾ"]):
                    return "High"
                if any(k in content_lower for k in ["low", "कम", "ਘੱਟ"]):
                    return "Low"
                if any(k in content_lower for k in ["medium", "मध्यम", "ਦਰਮਿਆਨੀ"]):
                    return "Medium"
        return sev

    def generate_response(
        self,
        intent: str,
        insight: Optional[Dict[str, Any]],
        severity: Optional[str] = "Medium",
        language: str = "en",
        recent_history: Optional[List[Dict[str, str]]] = None,
        user_message: str = ""
    ) -> str:
        """
        Synthesizes grounded advice based on the detected intent and disease knowledge entry.
        Never invents facts. Reminds users of product labels on chemical recommendations.
        Supports English, Hindi (hi / hi_latin), and Punjabi (pa) localized framing.
        """
        sev = self._resolve_severity_from_context(severity, user_message, recent_history)
        lang_key = "hi" if language in ("hi", "hi_latin") else ("pa" if language == "pa" else "en")

        # Resolve localized KB entry when responding in Hindi or Punjabi (zero English mixing)
        loc_insight = None
        if insight and lang_key in ("hi", "pa"):
            class_id = insight.get("class_id", "")
            loc_insight = self._get_i18n_kb().get(class_id, {}).get(lang_key)

        active_insight = loc_insight or insight
        sev_display = SEVERITY_LABELS_I18N.get(lang_key, {}).get(sev, sev)

        default_crop = {"hi": "फसल", "pa": "ਫ਼ਸਲ"}.get(lang_key, "crop")
        default_disease = {"hi": "पहचानी गई स्थिति", "pa": "ਪਛਾਣੀ ਗਈ ਸਥਿਤੀ"}.get(lang_key, "the condition")
        crop = active_insight.get("crop", default_crop) if active_insight else default_crop
        disease = active_insight.get("disease_name", default_disease) if active_insight else default_disease
        is_healthy = insight.get("disease_type") == "healthy" if insight else False

        # Follow-up intent preservation: e.g. "and for high severity?" after "organic"
        if intent == "treatment" and recent_history:
            q_low = user_message.lower()
            if ("high" in q_low or "low" in q_low or "medium" in q_low) and not any(
                w in q_low for w in ["treat", "spray", "medicine", "cure", "ilaj", "upchar", "इलाज", "ਇਲਾਜ"]
            ):
                for prev in reversed(recent_history[-6:]):
                    if prev.get("role") == "user":
                        prev_intent, _ = self.match_intent(prev.get("content", ""))
                        if prev_intent == "organic_alternative":
                            intent = "organic_alternative"
                        break

        # Greeting & Thanks
        if intent == "greeting":
            if lang_key == "hi":
                return f"नमस्ते किसान भाई! मैं एग्रीबॉट हूँ। आपकी {crop} की फसल और {disease} के समाधान में मैं आपकी क्या सहायता कर सकता हूँ?"
            if lang_key == "pa":
                return f"ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ ਕਿਸਾਨ ਵੀਰ ਜੀ! ਮੈਂ ਐਗਰੀਬੋਟ ਹਾਂ। ਤੁਹਾਡੀ {crop} ਦੀ ਫ਼ਸਲ ਲਈ ਮੈਂ ਕੀ ਮਦਦ ਕਰ ਸਕਦਾ ਹਾਂ?"
            return f"Hello! I am AgriBot, your personal farm health assistant. How can I help you manage your {crop}?"

        if intent == "thanks":
            if lang_key == "hi":
                return "आपका स्वागत है किसान भाई! अपनी फसल का ध्यान रखें और कोई भी संशय हो तो अवश्य पूछें।"
            if lang_key == "pa":
                return "ਜੀ ਆਇਆਂ ਨੂੰ! ਆਪਣੀ ਫ਼ਸਲ ਦਾ ਖ਼ਿਆਲ ਰੱਖੋ ਅਤੇ ਕੋਈ ਵੀ ਸਵਾਲ ਹੋਵੇ ਤਾਂ ਜ਼ਰੂਰ ਪੁੱਛੋ।"
            return "You are very welcome! Healthy crops lead to abundant harvests. Feel free to ask anytime."

        # General chat (no report attached)
        if not active_insight:
            if lang_key == "hi":
                return (
                    "मैं फसल रोगों की पहचान और प्रबंधन में आपकी सहायता के लिए यहाँ हूँ। "
                    "कृपया पहले अपनी फसल की पत्ती की साफ फोटो स्कैन या अपलोड करें, "
                    "या फसल सुरक्षा से जुड़ा कोई सामान्य प्रश्न पूछें।"
                )
            if lang_key == "pa":
                return (
                    "ਮੈਂ ਫ਼ਸਲਾਂ ਦੀਆਂ ਬਿਮਾਰੀਆਂ ਦੀ ਪਛਾਣ ਅਤੇ ਇਲਾਜ ਵਿੱਚ ਤੁਹਾਡੀ ਮਦਦ ਕਰਨ ਲਈ ਇੱਥੇ ਹਾਂ। "
                    "ਕਿਰਪਾ ਕਰਕੇ ਪਹਿਲਾਂ ਆਪਣੀ ਫ਼ਸਲ ਦੇ ਪੱਤੇ ਦੀ ਸਾਫ਼ ਫੋਟੋ ਸਕੈਨ ਜਾਂ ਅਪਲੋਡ ਕਰੋ, "
                    "ਜਾਂ ਫ਼ਸਲ ਸੁਰੱਖਿਆ ਬਾਰੇ ਕੋਈ ਆਮ ਸਵਾਲ ਪੁੱਛੋ।"
                )
            return (
                "I am here to help you identify and manage crop diseases. "
                "Please scan or upload a clear photo of your crop leaf first, "
                "or ask me general questions about crop disease prevention."
            )

        # Grounded responses based on Knowledge Base Entry
        if intent == "what_is_this":
            if is_healthy:
                if lang_key == "hi":
                    return f"अच्छी खबर! आपकी **{crop}** की पत्ती स्वस्थ दिख रही है और किसी संक्रमण के लक्षण नहीं हैं। नियमित सिंचाई और संतुलित पोषण बनाए रखें।"
                if lang_key == "pa":
                    return f"ਵਧੀਆ ਖ਼ਬਰ! ਤੁਹਾਡੀ **{crop}** ਦੀ ਫ਼ਸਲ ਤੰਦਰੁਸਤ ਦਿਖਾਈ ਦੇ ਰਹੀ ਹੈ ਅਤੇ ਬਿਮਾਰੀ ਦੇ ਕੋਈ ਲੱਛਣ ਨਹੀਂ ਹਨ। ਨਿਯਮਤ ਸਿੰਚਾਈ ਅਤੇ ਖਾਦ ਪ੍ਰਬੰਧਨ ਜਾਰੀ ਰੱਖੋ।"
                return f"Great news! Your {crop} appears healthy with no visible signs of infection or severe pest damage. Maintain regular watering and soil nutrition."

            sci = insight.get("scientific_name", "")
            summary = active_insight.get("summary", "")
            if lang_key == "hi":
                return f"आपकी **{crop}** की फसल में **{disease}** की पहचान हुई है।\n\n{summary}"
            if lang_key == "pa":
                return f"ਤੁਹਾਡੀ **{crop}** ਦੀ ਫ਼ਸਲ ਵਿੱਚ **{disease}** ਦੀ ਪਛਾਣ ਹੋਈ ਹੈ।\n\n{summary}"
            return f"Your {crop} has been diagnosed with **{disease}** ({sci}). {summary}"

        if intent == "symptoms":
            s_list = active_insight.get("symptoms", [])
            s_text = " • " + "\n • ".join(s_list) if s_list else ""
            if lang_key == "hi":
                return f"**{crop}** में **{disease}** के मुख्य लक्षण:\n{s_text}"
            if lang_key == "pa":
                return f"**{crop}** ਵਿੱਚ **{disease}** ਦੇ ਮੁੱਖ ਲੱਛਣ:\n{s_text}"
            return f"Key symptoms of **{disease}** on {crop} include:\n{s_text or 'Foliar discoloration and spots.'}"

        if intent in ("causes", "how_it_spreads"):
            c_list = active_insight.get("causes_and_spread", [])
            c_text = " • " + "\n • ".join(c_list) if c_list else ""
            if lang_key == "hi":
                return f"**{disease}** के कारण और फैलने के तरीके:\n{c_text}"
            if lang_key == "pa":
                return f"**{disease}** ਦੇ ਕਾਰਨ ਅਤੇ ਫੈਲਾਅ:\n{c_text}"
            return f"Causes and spread factors for **{disease}**:\n{c_text or 'High humidity, overhead water splash, and spores.'}"

        if intent == "treatment":
            if is_healthy:
                if lang_key == "hi":
                    return f"आपकी **{crop}** की फसल स्वस्थ है, इसलिए किसी उपचार की आवश्यकता नहीं है। खेत की साप्ताहिक निगरानी जारी रखें।"
                if lang_key == "pa":
                    return f"ਤੁਹਾਡੀ **{crop}** ਦੀ ਫ਼ਸਲ ਤੰਦਰੁਸਤ ਹੈ, ਇਸ ਲਈ ਕਿਸੇ ਦਵਾਈ ਜਾਂ ਇਲਾਜ ਦੀ ਲੋੜ ਨਹੀਂ ਹੈ। ਖੇਤ ਦੀ ਹਫ਼ਤਾਵਾਰੀ ਜਾਂਚ ਕਰਦੇ ਰਹੋ।"
                return f"No curative treatment is needed because your {crop} is healthy. Keep soil well-drained and scout weekly."

            t_plan = active_insight.get("treatment_by_severity", {}).get(sev, {})
            immediate = t_plan.get("immediate_actions", [])
            chem = t_plan.get("chemical_options", [])

            if lang_key == "hi":
                resp = [f"**{sev_display} गंभीरता के लिए उपचार योजना ({crop} - {disease}):**"]
                if immediate:
                    resp.append("\n**तुरंत किए जाने वाले उपाय:**")
                    resp.extend([f" • {a}" for a in immediate])
                if chem:
                    resp.append("\n**अनुमोदित सक्रिय घटक:**")
                    resp.extend([f" • **{c['active_ingredient']}**: {c['note']}" for c in chem])
                resp.append(
                    "\n⚠️ **सुरक्षा निर्देश:** हमेशा दवा की बोतल पर लिखा लेबल ध्यान से पढ़ें, दस्ताने और मास्क पहनें, तथा स्थानीय कृषि विभाग या कृषि विज्ञान केंद्र की सलाह का पालन करें।"
                )
                return "\n".join(resp)

            if lang_key == "pa":
                resp = [f"**{sev_display} ਗੰਭੀਰਤਾ ਲਈ ਇਲਾਜ ਯੋਜਨਾ ({crop} - {disease}):**"]
                if immediate:
                    resp.append("\n**ਤੁਰੰਤ ਕੀਤੇ ਜਾਣ ਵਾਲੇ ਕਦਮ:**")
                    resp.extend([f" • {a}" for a in immediate])
                if chem:
                    resp.append("\n**ਸਿਫ਼ਾਰਸ਼ ਕੀਤੇ ਐਕਟਿਵ ਤੱਤ:**")
                    resp.extend([f" • **{c['active_ingredient']}**: {c['note']}" for c in chem])
                resp.append(
                    "\n⚠️ **ਸੁਰੱਖਿਆ ਨੋਟਿਸ:** ਦਵਾਈ ਵਰਤਣ ਤੋਂ ਪਹਿਲਾਂ ਬੋਤਲ 'ਤੇ ਲਿਖਿਆ ਲੇਬਲ ਜ਼ਰੂਰ ਪੜ੍ਹੋ, ਦਸਤਾਨੇ ਤੇ ਮਾਸਕ ਪਾਓ, ਅਤੇ ਖੇਤੀਬਾੜੀ ਅਧਿਕਾਰੀ ਦੀ ਸਲਾਹ ਲਵੋ।"
                )
                return "\n".join(resp)

            resp = [f"**Action Plan for {sev} Severity ({disease} on {crop}):**"]
            if immediate:
                resp.append("\n**Immediate cultural steps:**")
                for a in immediate:
                    resp.append(f" • {a}")
            if chem:
                resp.append("\n**Recommended Active Ingredients:**")
                for c in chem:
                    resp.append(f" • **{c['active_ingredient']}**: {c['note']}")
            resp.append(
                "\n⚠️ **Safety Reminder:** Always read the product label for exact application timing, wear personal protective equipment (gloves, mask), and follow your district agriculture department advice."
            )
            return "\n".join(resp)

        if intent == "organic_alternative":
            if is_healthy:
                if lang_key == "hi":
                    return f"स्वस्थ {crop} के लिए जैविक देखभाल: अच्छी सड़ी हुई गोबर की खाद, कम्पोस्ट और मल्चिंग का उपयोग करें।"
                if lang_key == "pa":
                    return f"ਤੰਦਰੁਸਤ {crop} ਲਈ ਜੈਵਿਕ ਸੰਭਾਲ: ਗਲੀ-ਸੜੀ ਰੂੜੀ ਦੀ ਖਾਦ ਅਤੇ ਮਲਚਿੰਗ ਦੀ ਵਰਤੋਂ ਕਰੋ।"
                return f"For healthy {crop}, organic maintenance includes well-rotted farmyard manure, compost tea, and mulching."

            t_plan = active_insight.get("treatment_by_severity", {}).get(sev, {})
            organic = t_plan.get("organic_options", [])
            if not organic:
                organic = active_insight.get("treatment_by_severity", {}).get("Low", {}).get("organic_options", [])

            if lang_key == "hi":
                resp = [f"**{disease} ({sev_display} स्तर) के लिए जैविक एवं देसी उपाय:**"]
                resp.extend([f" • {o}" for o in organic])
                resp.append("\nसंक्रमित पत्तियों को खेत से दूर सुरक्षित नष्ट करें और सूखे मौसम में ही छंटाई करें।")
                return "\n".join(resp)
            if lang_key == "pa":
                resp = [f"**{disease} ({sev_display} ਪੱਧਰ) ਲਈ ਜੈਵਿਕ ਅਤੇ ਦੇਸੀ ਨੁਸਖੇ:**"]
                resp.extend([f" • {o}" for o in organic])
                resp.append("\nਬਿਮਾਰ ਪੱਤਿਆਂ ਨੂੰ ਖੇਤ ਤੋਂ ਬਾਹਰ ਨਸ਼ਟ ਕਰੋ ਅਤੇ ਸੁੱਕੇ ਮੌਸਮ ਵਿੱਚ ਹੀ ਕਟਾਈ ਕਰੋ।")
                return "\n".join(resp)

            resp = [f"**Organic & Biological Solutions for {disease} ({sev} Severity):**"]
            for o in organic:
                resp.append(f" • {o}")
            resp.append("\nEnsure infected leaves are destroyed safely and prune in dry weather.")
            return "\n".join(resp)

        if intent == "chemical_safety":
            if lang_key == "hi":
                return (
                    "**रासायनिक छिड़काव सुरक्षा नियम:**\n"
                    "1. **सुरक्षा उपकरण:** हमेशा दस्ताने, चश्मा और मास्क पहनें।\n"
                    "2. **छिड़काव का समय:** शांत सुबह या शाम के समय छिड़काव करें; तेज धूप या हवा में छिड़काव न करें।\n"
                    "3. **मधुमक्खियों की सुरक्षा:** फूल आने पर जब मधुमक्खियाँ सक्रिय हों तब छिड़काव न करें।\n"
                    "4. **कटाई से पहले का अंतराल:** दवा की बोतल पर लिखा प्रतीक्षा समय अवश्य पूरा करें।"
                )
            if lang_key == "pa":
                return (
                    "**ਰਸਾਇਣਕ ਛਿੜਕਾਅ ਸੁਰੱਖਿਆ ਨਿਯਮ:**\n"
                    "1. **ਸੁਰੱਖਿਆ ਸਾਮਾਨ:** ਹਮੇਸ਼ਾ ਦਸਤਾਨੇ, ਐਨਕ ਅਤੇ ਮਾਸਕ ਪਾ ਕੇ ਛਿੜਕਾਅ ਕਰੋ।\n"
                    "2. **ਛਿੜਕਾਅ ਦਾ ਸਮਾਂ:** ਸਵੇਰੇ ਜਾਂ ਸ਼ਾਮ ਨੂੰ ਸ਼ਾਂਤ ਮੌਸਮ ਵਿੱਚ ਸਪਰੇਅ ਕਰੋ; ਤੇਜ਼ ਧੁੱਪ ਜਾਂ ਹਵਾ ਵਿੱਚ ਨਾ ਕਰੋ।\n"
                    "3. **ਮਧੂ-ਮੱਖੀਆਂ ਦੀ ਰੱਖਿਆ:** ਫੁੱਲਾਂ ਦੇ ਸਮੇਂ ਮਧੂ-ਮੱਖੀਆਂ ਦੀ ਮੌਜੂਦਗੀ ਵਿੱਚ ਸਪਰੇਅ ਤੋਂ ਬਚੋ।\n"
                    "4. **ਕਟਾਈ ਤੋਂ ਪਹਿਲਾਂ ਦਾ ਸਮਾਂ:** ਬੋਤਲ 'ਤੇ ਲਿਖੇ ਉਡੀਕ ਸਮੇਂ ਦੀ ਪਾਲਣਾ ਜ਼ਰੂਰ ਕਰੋ।"
                )
            return (
                "**Chemical Application & Safety Protocol:**\n"
                "1. **Protective Gear:** Always wear chemical-resistant gloves, eye goggles, and a respiratory mask.\n"
                "2. **Spray Timing:** Spray during calm early morning or late evening hours. Never spray against the wind or during hot midday sun.\n"
                "3. **Pollinator Protection:** Avoid spraying flowers when honeybees are foraging.\n"
                "4. **Pre-Harvest Interval (PHI):** Check the container label for the mandatory waiting period between spraying and harvest."
            )

        if intent == "fertilizer":
            f_list = active_insight.get("fertilizer_and_nutrition", [])
            f_text = " • " + "\n • ".join(f_list) if f_list else ""
            if lang_key == "hi":
                return f"**{crop} के लिए खाद एवं पोषण सलाह:**\n{f_text}"
            if lang_key == "pa":
                return f"**{crop} ਲਈ ਖਾਦ ਅਤੇ ਪੋਸ਼ਣ ਸਲਾਹ:**\n{f_text}"
            return f"**Fertilizer & Soil Nutrition Advice for {crop}:**\n{f_text or 'Maintain balanced N-P-K.'}"

        if intent == "prevention":
            p_list = active_insight.get("precautions_and_prevention", [])
            p_text = " • " + "\n • ".join(p_list) if p_list else ""
            if lang_key == "hi":
                return f"**भविष्य में बचाव एवं खेत की स्वच्छता:**\n{p_text}"
            if lang_key == "pa":
                return f"**ਬਚਾਓ ਅਤੇ ਖੇਤ ਦੀ ਸਫ਼ਾਈ:**\n{p_text}"
            return f"**Prevention & Field Hygiene:**\n{p_text or 'Sanitize tools and practice crop rotation.'}"

        if intent == "recovery_time":
            outlook = active_insight.get("recovery_outlook", "")
            if lang_key == "hi":
                return f"**सुधार की समय-सीमा:** {outlook or 'सही उपचार से 10 से 14 दिनों में सुधार दिखने लगता है।'}"
            if lang_key == "pa":
                return f"**ਠੀਕ ਹੋਣ ਦੀ ਸੰਭਾਵਨਾ:** {outlook or 'ਸਹੀ ਇਲਾਜ ਨਾਲ 10 ਤੋਂ 14 ਦਿਨਾਂ ਵਿੱਚ ਸੁਧਾਰ ਦਿਖਾਈ ਦਿੰਦਾ ਹੈ।'}"
            return f"**Recovery Outlook:** {outlook or 'Moderate recovery expected in 10-14 days.'}"

        if intent == "spread_to_other_plants":
            if is_healthy:
                if lang_key == "hi":
                    return f"आपकी {crop} की फसल स्वस्थ है, इसलिए दूसरे पौधों में रोग फैलने का खतरा नहीं है।"
                if lang_key == "pa":
                    return f"ਤੁਹਾਡੀ {crop} ਦੀ ਫ਼ਸਲ ਤੰਦਰੁਸਤ ਹੈ, ਇਸ ਲਈ ਦੂਜੇ ਪੌਦਿਆਂ ਵਿੱਚ ਬਿਮਾਰੀ ਫੈਲਣ ਦਾ ਖ਼ਤਰਾ ਨਹੀਂ ਹੈ।"
                return f"Your {crop} is healthy, so there is no disease pathogen to spread to other plants."

            if lang_key == "hi":
                return (
                    f"**फैलने का जोखिम:** हाँ, **{disease}** बारिश के छींटों, हवा और गंदे कृषि औजारों से आसपास के पौधों में तेजी से फैल सकता है। "
                    "एक पौधे से दूसरे पौधे में काम करते समय कैंची और औजारों को साफ करें तथा ऊपर से सिंचाई करने से बचें।"
                )
            if lang_key == "pa":
                return (
                    f"**ਫੈਲਣ ਦਾ ਖ਼ਤਰਾ:** ਹਾਂ, **{disease}** ਮੀਂਹ ਦੇ ਛਿੱਟਿਆਂ, ਹਵਾ ਅਤੇ ਸੰਦਾਂ ਰਾਹੀਂ ਨੇੜਲੇ ਪੌਦਿਆਂ ਵਿੱਚ ਫੈਲ ਸਕਦੀ ਹੈ। "
                    "ਕਟਾਈ ਵਾਲੇ ਸੰਦਾਂ ਨੂੰ ਸਾਫ਼ ਕਰੋ ਅਤੇ ਪੱਤਿਆਂ ਉੱਪਰ ਪਾਣੀ ਪਾਉਣ ਤੋਂ ਬਚੋ।"
                )
            return (
                f"**Spread Risk:** Yes, pathogens causing {disease} can spread rapidly to nearby plants through rain splashes, wind currents, and contaminated hands or shears. "
                "Disinfect your pruning shears with alcohol between plants and avoid overhead watering."
            )

        if intent == "can_I_harvest":
            if is_healthy:
                if lang_key == "hi":
                    return f"हाँ, आपकी {crop} की फसल स्वस्थ है और आप पकी हुई उपज सामान्य रूप से काट सकते हैं।"
                if lang_key == "pa":
                    return f"ਹਾਂ, ਤੁਹਾਡੀ {crop} ਦੀ ਫ਼ਸਲ ਤੰਦਰੁਸਤ ਹੈ ਅਤੇ ਤੁਸੀਂ ਪੱਕੀ ਹੋਈ ਫ਼ਸਲ ਆਮ ਵਾਂਗ ਕੱਟ ਸਕਦੇ ਹੋ।"
                return f"Yes, you can harvest ripe produce from your healthy {crop} normally."

            if lang_key == "hi":
                return (
                    f"{crop} के स्वस्थ और बिना संक्रमित भागों को अच्छी तरह धोकर उपयोग किया जा सकता है। "
                    "हालांकि, यदि हाल ही में कोई रासायनिक दवा छिड़की गई है, तो कटाई से पहले **दवा की बोतल पर लिखे कटाई-पूर्व प्रतीक्षा समय का पालन अवश्य करें**।"
                )
            if lang_key == "pa":
                return (
                    f"{crop} ਦੇ ਬਿਨਾਂ ਬਿਮਾਰੀ ਵਾਲੇ ਸਾਫ਼ ਹਿੱਸਿਆਂ ਨੂੰ ਚੰਗੀ ਤਰ੍ਹਾਂ ਧੋ ਕੇ ਵਰਤਿਆ ਜਾ ਸਕਦਾ ਹੈ। "
                    "ਪਰ ਜੇਕਰ ਹਾਲ ਹੀ ਵਿੱਚ ਕੋਈ ਰਸਾਇਣਕ ਸਪਰੇਅ ਕੀਤੀ ਗਈ ਹੈ, ਤਾਂ ਕਟਾਈ ਤੋਂ ਪਹਿਲਾਂ **ਬੋਤਲ 'ਤੇ ਲਿਖੇ ਉਡੀਕ ਸਮੇਂ ਦੀ ਪਾਲਣਾ ਜ਼ਰੂਰ ਕਰੋ**।"
                )
            return (
                f"Uninfected parts of {crop} can be harvested and consumed after thorough washing. "
                "However, if any synthetic chemical fungicide or pesticide was recently applied, you **MUST observe the Pre-Harvest Interval (PHI)** on the chemical bottle label before picking."
            )

        if intent == "when_to_see_expert":
            advice = active_insight.get("when_to_consult_expert", "")
            if lang_key == "hi":
                return f"**कृषि विशेषज्ञ से कब मिलें:** {advice or 'यदि रोग 30 प्रतिशत से अधिक फसल में फैल जाए तो कृषि विज्ञान केंद्र से संपर्क करें।'}"
            if lang_key == "pa":
                return f"**ਖੇਤੀ ਮਾਹਿਰ ਨਾਲ ਕਦੋਂ ਸੰਪਰਕ ਕਰੀਏ:** {advice or 'ਜੇ ਬਿਮਾਰੀ 30 ਫੀਸਦੀ ਤੋਂ ਵੱਧ ਫ਼ਸਲ ਵਿੱਚ ਫੈਲ ਜਾਵੇ ਤਾਂ ਕ੍ਰਿਸ਼ੀ ਵਿਗਿਆਨ ਕੇਂਦਰ ਨਾਲ ਸੰਪਰਕ ਕਰੋ।'}"
            return f"**Expert Guidance:** {advice or 'Consult your local Krishi Vigyan Kendra or extension officer if disease exceeds 30% of the canopy.'}"

        # Unknown intent: Honest fallback without hallucination
        closest_advice = active_insight.get("summary", "")
        if lang_key == "hi":
            return (
                f"मैं इस विशिष्ट प्रश्न का निश्चित उत्तर नहीं दे सकता। "
                f"**{crop}** में **{disease}** के संबंध में: {closest_advice}\n\n"
                f"सटीक सलाह के लिए कृपया प्रभावित पत्तियों के नमूने अपने नजदीकी कृषि विज्ञान केंद्र या कृषि अधिकारी को दिखाएं।"
            )
        if lang_key == "pa":
            return (
                f"ਮੈਂ ਇਸ ਖਾਸ ਸਵਾਲ ਦਾ ਪੱਕਾ ਜਵਾਬ ਨਹੀਂ ਦੇ ਸਕਦਾ। "
                f"**{crop}** ਵਿੱਚ **{disease}** ਬਾਰੇ: {closest_advice}\n\n"
                f"ਵਧੇਰੇ ਜਾਣਕਾਰੀ ਲਈ ਕਿਰਪਾ ਕਰਕੇ ਨਜ਼ਦੀਕੀ ਕ੍ਰਿਸ਼ੀ ਵਿਗਿਆਨ ਕੇਂਦਰ ਜਾਂ ਖੇਤੀਬਾੜੀ ਅਧਿਕਾਰੀ ਨਾਲ ਸੰਪਰਕ ਕਰੋ।"
            )
        return (
            f"I cannot fully answer that specific question with certainty. "
            f"Regarding **{disease}** on **{crop}**: {closest_advice}\n\n"
            f"For specialized diagnosis or chemical formulations, please show sample leaves to your local Agriculture Extension Officer or Krishi Vigyan Kendra (KVK)."
        )

    async def get_reply(
        self,
        user_message: str,
        insight: Optional[Dict[str, Any]] = None,
        severity: Optional[str] = "Medium",
        recent_history: Optional[List[Dict[str, str]]] = None,
        preferred_language: Optional[str] = None
    ) -> Tuple[str, str, List[str]]:
        """
        Orchestrates answering: tries Ollama if configured, otherwise uses local rules engine.
        Returns: (reply_text, detected_intent, quick_chips)
        """
        language = self.detect_language(user_message, preferred_language=preferred_language)
        chip_lang = "hi" if language in ("hi", "hi_latin") else ("pa" if language == "pa" else "en")
        localized_chips = QUICK_CHIPS_BY_LANG.get(chip_lang, DEFAULT_QUICK_CHIPS)

        faq_list = insight.get("faq", []) if insight else []
        intent, conf = self.match_intent(user_message, faq_list=faq_list)

        # If user asked purely to switch/explain in a language (e.g. "explain in hindi"), carry over previous intent or summarize diagnosis
        if intent == "unknown" and self._has_explicit_language_request(user_message):
            carried_intent = None
            if recent_history:
                for prev in reversed(recent_history[-10:]):
                    if prev.get("role") == "user":
                        p_int, _ = self.match_intent(prev.get("content", ""), faq_list=faq_list)
                        if p_int not in ("unknown", "greeting", "thanks"):
                            carried_intent = p_int
                            break
            intent = carried_intent or ("what_is_this" if insight else "greeting")

        # Optional Ollama Adapter
        if settings.CHATBOT_BACKEND == "ollama":
            try:
                system_prompt = (
                    f"You are AgriBot, an agricultural crop doctor. Ground your answer strictly on this data:\n"
                    f"Crop: {insight.get('crop') if insight else 'Unknown'}\n"
                    f"Disease: {insight.get('disease_name') if insight else 'Unknown'}\n"
                    f"Severity: {severity}\n"
                    f"Preferred language: {chip_lang}\n"
                    f"Details: {json.dumps(insight) if insight else 'None'}\n"
                    f"Answer in simple, clear sentences. Never invent chemical brand names or dosages."
                )
                async with httpx.AsyncClient(timeout=4.0) as client:
                    resp = await client.post(
                        f"{settings.OLLAMA_BASE_URL}/api/generate",
                        json={
                            "model": settings.OLLAMA_MODEL,
                            "prompt": f"{system_prompt}\nUser: {user_message}\nAgriBot:",
                            "stream": False
                        }
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        reply = data.get("response", "").strip()
                        if reply:
                            return reply, intent, localized_chips
            except Exception as e:
                logger.warning(f"Ollama backend unavailable, falling back to local rule engine: {e}")

        # Local Rules / Retrieval Engine
        reply = self.generate_response(
            intent=intent,
            insight=insight,
            severity=severity,
            language=language,
            recent_history=recent_history,
            user_message=user_message
        )
        return reply, intent, localized_chips


bot_engine = AgriBotEngine()
