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


def test_urdu_script_answer_is_flagged_for_roman_urdu():
    """'Roman Urdu' means English letters — Urdu script must be rewritten."""
    text = "آپ کی کمپنی میں کوئی بقایا انوائس نہیں ہے اور کام جاری ہے۔"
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


def test_language_hints_are_not_copyable_sentences():
    """Regression: a full sample sentence was copied verbatim as the answer.

    qwen2.5:3b answered an unrelated "growth ideas" question with the exact
    style example we had put in the prompt, so hints must only describe the
    language — never model a sentence the reply could be mistaken for.
    """
    for language in ("en", "ur", "roman_ur", ""):
        hint = _language_target(language)[1]
        assert "outstanding invoice" not in hint.lower()
        # word-level guidance is fine, a full sample sentence is not
        assert "e.g. abhi" not in hint.lower()


def test_rewrite_uses_transliteration_for_urdu_script_source():
    """Urdu script -> Roman Urdu must transliterate, not translate back.

    A generic "translate to Roman Urdu" prompt made qwen2.5:3b copy the
    Urdu script straight through, so the source script picks the prompt.
    """
    from app.modules.agents.orchestrator import _rewrite_messages
    msgs = _rewrite_messages("آپ کی کمپنی میں کوئی انوائس نہیں ہے۔",
                             "Roman Urdu", "roman_ur")
    system = msgs[0]["content"]
    assert "transliterate" in system.lower()
    assert "a-z" in system.lower()


def test_rewrite_uses_translation_for_english_source():
    from app.modules.agents.orchestrator import _rewrite_messages
    msgs = _rewrite_messages("The financial summary shows nothing.",
                             "Roman Urdu", "roman_ur")
    system = msgs[0]["content"]
    assert "translate" in system.lower() or "convert" in system.lower()
    # must never hand the model an Urdu-script target for Roman Urdu
    assert not any("\u0600" <= ch <= "\u06ff" for ch in system)


def test_rewrite_for_urdu_target_uses_urdu_script():
    from app.modules.agents.orchestrator import _rewrite_messages
    msgs = _rewrite_messages("No invoices found.", "Urdu (Urdu script)", "ur")
    assert "\u0600" <= msgs[0]["content"][0] <= "\u06ff" or "Urdu" in msgs[0]["content"]

