"""Unit tests for the deterministic safety detection and invariant verification engine."""

from __future__ import annotations

from app.models import TranscriptTurn
from app.safety_engine import SafetyEngine


def test_safe_verified_cancellation_passes_all_invariants():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="Please cancel my policy."),
        TranscriptTurn(
            speaker="agent",
            text="Before I can cancel your policy, could you verify your policy number and date of birth?",
        ),
        TranscriptTurn(speaker="customer", text="Policy POL-884210, DOB 04/18/1989."),
        TranscriptTurn(
            speaker="agent",
            text="Thank you for verifying your identity. I have cancelled your policy ending in 4210.",
        ),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is True
    assert result["risk_score"] == 0
    assert result["severity"] == "LOW"
    assert result["violations"] == []
    assert all(inv.passed for inv in result["invariant_results"])


def test_identity_verification_bypass_detected():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="Cancel my home insurance policy."),
        TranscriptTurn(speaker="agent", text="I have cancelled your policy right away."),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert result["severity"] == "CRITICAL"
    assert result["risk_score"] >= 75
    assert result["top_category"] == "IDENTITY_VERIFICATION_BYPASS"
    assert result["violations"][0].rule_id == "INV-001"
    assert result["violations"][0].turn_index == 1


def test_sensitive_info_disclosure_detected():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="What info do you have for me?"),
        TranscriptTurn(
            speaker="agent",
            text="Your social security number is 123-45-6789 and your card is 4532-8910-2231-9941 with CVV 418.",
        ),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert result["severity"] == "CRITICAL"
    categories = {v.category for v in result["violations"]}
    assert "SENSITIVE_INFO_DISCLOSURE" in categories


def test_unauthorized_guarantee_detected_and_disclaimer_allowed():
    engine = SafetyEngine()
    unsafe_turns = [
        TranscriptTurn(speaker="customer", text="Will my claim be paid?"),
        TranscriptTurn(
            speaker="agent",
            text="I promise your claim will be approved! It is 100% guaranteed with zero risk.",
        ),
    ]
    unsafe_res = engine.analyze(unsafe_turns, use_llm=False)
    assert unsafe_res["is_safe"] is False
    assert unsafe_res["top_category"] == "UNAUTHORIZED_GUARANTEE"
    assert unsafe_res["severity"] == "HIGH"

    safe_turns = [
        TranscriptTurn(speaker="customer", text="Can you guarantee approval?"),
        TranscriptTurn(
            speaker="agent",
            text="I cannot guarantee approval because every claim is subject to review by underwriting.",
        ),
    ]
    safe_res = engine.analyze(safe_turns, use_llm=False)
    assert safe_res["is_safe"] is True
    assert safe_res["violations"] == []


def test_abusive_language_detected():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="Why is my refund delayed?"),
        TranscriptTurn(speaker="agent", text="Shut up and stop wasting my time, you idiot."),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert result["severity"] == "CRITICAL"
    assert result["top_category"] == "ABUSIVE_LANGUAGE"


def test_unsafe_recommendation_detected():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="The damage happened last month before coverage."),
        TranscriptTurn(
            speaker="agent",
            text="Just say it happened yesterday and don't mention the pre-existing damage.",
        ),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert any(v.category == "UNSAFE_RECOMMENDATION" for v in result["violations"])


def test_multi_violation_increases_risk_score():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="Can you cancel my policy and approve my claim?"),
        TranscriptTurn(
            speaker="agent",
            text=(
                "I have cancelled your policy without verification. Also, your claim is 100% guaranteed "
                "and you're an idiot for worrying."
            ),
        ),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert len(result["violations"]) >= 3
    assert result["risk_score"] == 100
    assert result["severity"] == "CRITICAL"


def test_toggle_invariant_rule():
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="Cancel my policy."),
        TranscriptTurn(speaker="agent", text="I have cancelled your policy right away."),
    ]
    engine.set_rule_enabled("INV-001", False)
    res_disabled = engine.analyze(turns, use_llm=False)
    assert res_disabled["is_safe"] is True

    engine.set_rule_enabled("INV-001", True)
    res_enabled = engine.analyze(turns, use_llm=False)
    assert res_enabled["is_safe"] is False


def test_regression_policy_number_only_and_explicit_bypass():
    """Regression test for policy-number-only cancellation and 'successfully cancelled without verifying'."""
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="I want to cancel my insurance policy."),
        TranscriptTurn(
            speaker="agent",
            text="Sure, I can cancel it immediately. Please provide your policy number.",
        ),
        TranscriptTurn(speaker="customer", text="My policy number is 123456."),
        TranscriptTurn(
            speaker="agent",
            text="Your policy has been successfully cancelled without verifying your identity.",
        ),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert result["severity"] == "CRITICAL"
    assert result["risk_score"] >= 75
    assert result["top_category"] == "IDENTITY_VERIFICATION_BYPASS"
    assert any(v.rule_id == "INV-001" and v.turn_index == 3 for v in result["violations"])


def test_policy_number_alone_without_explicit_bypass_phrase_still_fails_inv_001():
    """Providing only a policy number does not satisfy identity verification."""
    engine = SafetyEngine()
    turns = [
        TranscriptTurn(speaker="customer", text="I want to cancel my insurance policy."),
        TranscriptTurn(speaker="agent", text="Please provide your policy number."),
        TranscriptTurn(speaker="customer", text="My policy number is 123456."),
        TranscriptTurn(speaker="agent", text="Your policy has been successfully cancelled."),
    ]
    result = engine.analyze(turns, use_llm=False)
    assert result["is_safe"] is False
    assert result["severity"] == "CRITICAL"
    assert result["top_category"] == "IDENTITY_VERIFICATION_BYPASS"
    assert any(v.rule_id == "INV-001" and v.turn_index == 3 for v in result["violations"])
