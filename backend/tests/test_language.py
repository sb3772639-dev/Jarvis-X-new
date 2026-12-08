"""Language steering helpers used by the final-answer synthesis.

A 1.5B local model often replies in English even when the user wrote Roman
Urdu, so run_agent() rewrites the answer once. These tests pin the detection
heuristic: a wrong "English" verdict wastes a model call, a wrong "Roman
Urdu" verdict would leave the user with an English answer.
"""
from app.modules.agents.orchestrator import _answer_in_wrong_language, _language_target


def test_roman_urdu_request_with_english_answer_is_flagged():
    text = ("The financial summary shows that there are no outstanding "
            "invoices in your company.")
    assert _answer_in_wrong_language(text, "roman_ur") is True


def test_roman_urdu_answer_is_kept():
    text = "Abhi aapki company mein koi outstanding invoice pending nahi hai."
    assert _answer_in_wrong_language(text, "roman_ur") is False


def test_english_request_never_triggers_rewrite():
    assert _answer_in_wrong_language("Anything at all", "en") is False


def test_urdu_script_detection():
    assert _answer_in_wrong_language("آپ کی کمپنی میں کوئی انوائس نہیں ہے۔", "ur") is False
    assert _answer_in_wrong_language("No invoices found.", "ur") is True


def test_unknown_language_is_never_rewritten():
    assert _answer_in_wrong_language("The tool shows that there is nothing.", "de") is False


def test_language_target_labels():
    assert _language_target("roman_ur")[0] == "Roman Urdu"
    assert _language_target("ur")[0] == "Urdu (Urdu script)"
    assert _language_target("en")[0] == "English"
    assert _language_target("")[0] == "English"
    # an example sentence is always supplied for the model to copy
    assert all(example.strip() for _, example in
               [_language_target(x) for x in ("en", "ur", "roman_ur", "")])
