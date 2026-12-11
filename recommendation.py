"""Personalized study recommendation service with optional Gemini API enrichment."""

import requests
from flask import current_app
from models import Analysis, Assessment, Recommendation, Topic, db


def call_gemini_text(prompt: str, timeout: int = 12) -> str | None:
    """Call Google Gemini REST API server-side if GEMINI_API_KEY is configured.

    Returns generated text or None on unconfigured/error states so deterministic
    Python fallbacks always keep the app functional.
    """
    api_key = current_app.config.get("GEMINI_API_KEY", "")
    model = current_app.config.get("GEMINI_MODEL", "gemini-2.0-flash")
    if not api_key:
        return None

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 600},
    }
    try:
        response = requests.post(url, json=payload, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        candidates = data.get("candidates", [])
        if not candidates:
            return None
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "\n".join(p.get("text", "") for p in parts if p.get("text"))
        return text.strip() or None
    except Exception:
        return None


def _build_deterministic_recommendation(topic: Topic, analysis: Analysis) -> tuple[str, str]:
    """Generate structured recommendation text and priority using Python logic."""
    avg = analysis.average_percentage
    status = analysis.performance_status
    subj_name = topic.subject.subject_name if topic.subject else "General"

    if status == "Weak":
        priority = "High"
        text = (
            f"Priority revision needed for '{topic.topic_name}' ({subj_name}), currently at {avg}%. "
            "Break the topic into core definitions, solve 10 foundational problems daily, "
            "and schedule a 45-60 minute focused review block."
        )
    elif status == "Average":
        priority = "Medium"
        text = (
            f"Strengthen '{topic.topic_name}' ({subj_name}) from {avg}% toward 80%+. "
            "Review mistakes from previous assessments, summarize key formulas/concepts, "
            "and complete 5 timed practice questions every 2 days."
        )
    else:
        priority = "Low"
        text = (
            f"Maintain your strong mastery in '{topic.topic_name}' ({subj_name}) at {avg}%. "
            "Schedule a brief 20-minute weekly recap and attempt mixed application problems."
        )
    return text, priority


def sync_recommendations_for_user(user_id: int) -> list[Recommendation]:
    """Ensure prioritized recommendations exist for all analysed topics without duplicates."""
    analyses = (
        Analysis.query.filter_by(user_id=user_id)
        .order_by(Analysis.average_percentage.asc())
        .all()
    )

    active_topic_ids = {a.topic_id for a in analyses}
    existing_recs = Recommendation.query.filter_by(user_id=user_id).all()

    # Remove recommendations for topics that no longer have analysis data
    for rec in existing_recs:
        if rec.topic_id not in active_topic_ids:
            db.session.delete(rec)

    recs_by_topic = {
        rec.topic_id: rec
        for rec in Recommendation.query.filter_by(user_id=user_id).all()
    }

    for analysis in analyses:
        topic = db.session.get(Topic, analysis.topic_id)
        if not topic:
            continue
        text, priority = _build_deterministic_recommendation(topic, analysis)
        existing = recs_by_topic.get(topic.id)
        if existing:
            # Update priority and text if still pending or in progress
            if existing.status != "Completed":
                existing.priority = priority
                existing.recommendation_text = text
        else:
            db.session.add(
                Recommendation(
                    user_id=user_id,
                    topic_id=topic.id,
                    recommendation_text=text,
                    priority=priority,
                    status="Pending",
                )
            )

    db.session.commit()
    return get_ordered_recommendations(user_id)


def get_ordered_recommendations(user_id: int) -> list[Recommendation]:
    """Return recommendations ordered by priority (High -> Medium -> Low)."""
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    recs = Recommendation.query.filter_by(user_id=user_id).all()
    return sorted(
        recs,
        key=lambda r: (
            1 if r.status == "Completed" else 0,
            priority_rank.get(r.priority, 3),
            -r.created_at.timestamp(),
        ),
    )


def get_recommendation_study_guide(recommendation: Recommendation) -> dict:
    """Return detailed improvement tips, daily target, simplified explanation, and practice prompts."""
    topic = recommendation.topic
    subject_name = topic.subject.subject_name if topic and topic.subject else "Subject"
    analysis = Analysis.query.filter_by(
        user_id=recommendation.user_id, topic_id=recommendation.topic_id
    ).first()
    recent_assessments = (
        Assessment.query.filter_by(
            user_id=recommendation.user_id, topic_id=recommendation.topic_id
        )
        .order_by(Assessment.assessment_date.desc())
        .limit(5)
        .all()
    )

    avg = analysis.average_percentage if analysis else 0.0
    status = analysis.performance_status if analysis else "Average"

    if status == "Weak":
        daily_target = "45–60 minutes daily + 10 foundational practice problems"
        revision_activities = [
            f"Re-read core notes and definitions for {topic.topic_name}.",
            "Create a 1-page summary sheet of key rules, formulas, or steps.",
            "Re-solve missed questions from past assessments without looking at solutions.",
        ]
    elif status == "Average":
        daily_target = "30 minutes every alternate day + 5 medium-difficulty problems"
        revision_activities = [
            f"Identify recurring error patterns across your {topic.topic_name} quizzes.",
            "Practice timed problem sets to boost accuracy above 80%.",
            "Teach or summarize the concept aloud in simple terms.",
        ]
    else:
        daily_target = "15–20 minutes weekly spaced repetition"
        revision_activities = [
            f"Complete 3 challenging or cross-topic problems in {topic.topic_name}.",
            "Review flashcards once a week to retain long-term mastery.",
        ]

    practice_questions = [
        f"Define the core principles of {topic.topic_name} in your own words.",
        f"Solve a step-by-step worked problem in {topic.topic_name} and verify each intermediate step.",
        f"Explain one common mistake students make in {topic.topic_name} and how to avoid it.",
    ]

    simplified_explanation = (
        f"{topic.topic_name} ({subject_name}) focuses on understanding foundational rules "
        f"and applying them step-by-step. {topic.description or 'Start with core concepts before tackling complex problems.'}"
    )

    # Optional Gemini API enrichment
    ai_enriched = call_gemini_text(
        f"You are an academic study coach. A student has an average score of {avg}% "
        f"({status}) in topic '{topic.topic_name}' under subject '{subject_name}'. "
        f"Topic description: '{topic.description or 'N/A'}'. "
        "Provide: 1) A brief simplified explanation (3 sentences), "
        "2) 3 actionable improvement tips, and 3) 3 short practice questions."
    )

    return {
        "daily_target": daily_target,
        "revision_activities": revision_activities,
        "practice_questions": practice_questions,
        "simplified_explanation": simplified_explanation,
        "ai_enriched": ai_enriched,
        "analysis": analysis,
        "recent_assessments": recent_assessments,
    }
