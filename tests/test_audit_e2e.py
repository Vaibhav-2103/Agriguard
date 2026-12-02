import pytest
from pathlib import Path
from sqlalchemy import inspect
from backend.services.chatbot import bot_engine, QUICK_CHIPS_BY_LANG


@pytest.mark.asyncio
async def test_all_multilingual_quick_chips():
    expected_intents = [
        "treatment",
        "organic_alternative",
        {"how_it_spreads", "spread_to_other_plants"},
        "recovery_time",
        "can_I_harvest",
    ]
    for lang, chips in QUICK_CHIPS_BY_LANG.items():
        assert len(chips) == 5
        for chip, exp in zip(chips, expected_intents):
            intent, score = bot_engine.match_intent(chip)
            if isinstance(exp, set):
                assert intent in exp, f"[{lang}] Chip '{chip}' mapped to '{intent}' instead of {exp}"
            else:
                assert intent == exp, f"[{lang}] Chip '{chip}' mapped to '{intent}' instead of '{exp}'"
            assert score >= 0.8


@pytest.mark.asyncio
async def test_chatbot_multilingual_responses_and_followups():
    import re
    dummy_insight = {
        "class_id": "Tomato___Early_blight",
        "crop": "Tomato",
        "disease_name": "Early blight",
        "scientific_name": "Alternaria solani",
        "disease_type": "fungal",
        "summary": "Early blight causes concentric dark leaf rings.",
        "symptoms": ["Concentric rings on older leaves."],
        "causes_and_spread": ["Warm humid weather and rain splash."],
        "treatment_by_severity": {
            "Low": {
                "immediate_actions": ["Remove lower leaves."],
                "organic_options": ["Neem oil spray."],
                "chemical_options": [],
            },
            "Medium": {
                "immediate_actions": ["Prune infected leaves."],
                "organic_options": ["Trichoderma foliar spray."],
                "chemical_options": [
                    {
                        "active_ingredient": "Chlorothalonil",
                        "note": "Contact protectant.",
                        "caution": "Wear gloves and mask.",
                    }
                ],
            },
            "High": {
                "immediate_actions": ["Isolate heavily infected plants immediately."],
                "organic_options": ["High-frequency Bacillus subtilis + neem rotation."],
                "chemical_options": [
                    {
                        "active_ingredient": "Azoxystrobin",
                        "note": "Systemic fungicide for severe outbreaks.",
                        "caution": "Observe pre-harvest interval.",
                    }
                ],
            },
        },
        "fertilizer_and_nutrition": ["Avoid excess nitrogen; balance potassium."],
        "precautions_and_prevention": ["3-year crop rotation."],
        "recovery_outlook": "10 to 14 days with prompt care.",
        "when_to_consult_expert": "Consult KVK if >30% canopy affected.",
    }

    # Hindi Devanagari treatment response: 100% pure Hindi (zero ASCII English words)
    reply_hi, intent_hi, chips_hi = await bot_engine.get_reply(
        "इसका इलाज कैसे करें?", dummy_insight, severity="Medium", preferred_language="hi"
    )
    assert intent_hi == "treatment"
    assert "सुरक्षा निर्देश" in reply_hi
    assert not re.search(r"[A-Za-z]", reply_hi), f"Found English letters in Hindi reply: {reply_hi}"
    assert chips_hi == QUICK_CHIPS_BY_LANG["hi"]

    # Punjabi Gurmukhi harvest & treatment responses: 100% pure Punjabi (zero ASCII English words)
    reply_pa, intent_pa, chips_pa = await bot_engine.get_reply(
        "ਕੀ ਫ਼ਸਲ ਕੱਟਣੀ ਸੁਰੱਖਿਅਤ ਹੈ?", dummy_insight, severity="Medium", preferred_language="pa"
    )
    assert intent_pa == "can_I_harvest"
    assert not re.search(r"[A-Za-z]", reply_pa), f"Found English letters in Punjabi reply: {reply_pa}"
    assert chips_pa == QUICK_CHIPS_BY_LANG["pa"]

    reply_pa_treat, intent_pa_treat, _ = await bot_engine.get_reply(
        "ਇਸਦਾ ਇਲਾਜ ਕਿਵੇਂ ਕਰੀਏ?", dummy_insight, severity="Medium", preferred_language="pa"
    )
    assert intent_pa_treat == "treatment"
    assert not re.search(r"[A-Za-z]", reply_pa_treat), f"Found English letters in Punjabi treatment: {reply_pa_treat}"

    # Explicit "explain in hindi" follow-up after an English question
    hist_en = [
        {"role": "user", "content": "What are the symptoms?"},
        {"role": "assistant", "content": "Key symptoms of Early blight..."},
    ]
    reply_switch_hi, intent_switch_hi, _ = await bot_engine.get_reply(
        "explain in hindi", dummy_insight, severity="Medium", recent_history=hist_en, preferred_language="en"
    )
    assert intent_switch_hi == "symptoms"
    assert "लक्षण" in reply_switch_hi
    assert not re.search(r"[A-Za-z]", reply_switch_hi), f"Found English letters after 'explain in hindi': {reply_switch_hi}"

    # Explicit "explain in punjabi" follow-up
    reply_switch_pa, intent_switch_pa, _ = await bot_engine.get_reply(
        "explain in punjabi", dummy_insight, severity="Medium", recent_history=hist_en, preferred_language="en"
    )
    assert intent_switch_pa == "symptoms"
    assert "ਲੱਛਣ" in reply_switch_pa
    assert not re.search(r"[A-Za-z]", reply_switch_pa), f"Found English letters after 'explain in punjabi': {reply_switch_pa}"

    # Follow-up retaining organic intent & switching to High severity
    history = [
        {"role": "user", "content": "Organic option?"},
        {"role": "assistant", "content": "Organic & Biological Solutions..."},
    ]
    reply_followup, _, _ = await bot_engine.get_reply(
        "and for high severity?",
        dummy_insight,
        severity="Low",
        recent_history=history,
        preferred_language="en",
    )
    assert "Bacillus subtilis" in reply_followup
    assert "High Severity" in reply_followup


def test_language_preference_endpoint_and_chat_persistence(client, farmer_token):
    headers = {"Authorization": f"Bearer {farmer_token}"}

    # Update user language to Punjabi
    res = client.patch("/api/auth/language", json={"preferred_language": "pa"}, headers=headers)
    assert res.status_code == 200
    assert res.json()["preferred_language"] == "pa"

    # Reject unsupported language
    bad_res = client.patch("/api/auth/language", json={"preferred_language": "fr"}, headers=headers)
    assert bad_res.status_code == 422

    # Upload a sample leaf and run chat grounded on report in Hindi
    leaf_path = Path("tests/data/leaf_sample.jpg")
    with open(leaf_path, "rb") as f:
        rep_res = client.post(
            "/api/reports",
            files={"image": ("leaf.jpg", f, "image/jpeg")},
            data={"crop": "Tomato", "location": "Plot 7"},
            headers=headers,
        )
    assert rep_res.status_code == 201
    report_id = rep_res.json()["id"]

    chat_res = client.post(
        "/api/chat",
        json={"message": "क्या फसल काटना सुरक्षित है?", "report_id": report_id, "language": "hi"},
        headers=headers,
    )
    assert chat_res.status_code == 200
    chat_data = chat_res.json()
    assert chat_data["detected_intent"] == "can_I_harvest"
    assert chat_data["language"] == "hi"
    conv_id = chat_data["conversation_id"]

    # Verify conversation history persisted in DB
    hist_res = client.get(f"/api/conversations/{conv_id}/messages", headers=headers)
    assert hist_res.status_code == 200
    msgs = hist_res.json()
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["role"] == "assistant"


def test_database_schema_tables_and_columns(db_session):
    inspector = inspect(db_session.bind)
    tables = set(inspector.get_table_names())
    expected_tables = {"users", "reports", "conversations", "messages", "expert_reviews", "processing_logs"}
    assert expected_tables.issubset(tables)

    user_cols = {c["name"] for c in inspector.get_columns("users")}
    assert {"id", "name", "email", "password_hash", "role", "preferred_language", "created_at"}.issubset(user_cols)

    report_cols = {c["name"] for c in inspector.get_columns("reports")}
    assert {
        "id", "user_id", "image_path", "overlay_path", "crop", "location", "notes",
        "predicted_class", "confidence", "top3_json", "severity", "severity_ratio",
        "status", "insight_json", "created_at"
    }.issubset(report_cols)
