"""AI Study Assistant service supporting rule-based guidance and optional Gemini API."""

from models import Assessment, Topic
from services.analysis import build_analytics_summary
from services.curriculum import student_can_access_subject
from services.recommendation import call_gemini_text


def answer_student_question(
    user_id: int, question: str, mode: str = "qa", topic_id: int | None = None
) -> dict:
    """Generate personalized explanation, summary, practice questions, or strategy."""
    question = (question or "").strip()
    summary = build_analytics_summary(user_id)
    topic_insights = {
        item["topic"].id: item for item in summary["topic_insights"]
    }
    topic = None
    if topic_id:
        candidate = Topic.query.filter_by(id=topic_id, is_active=True).first()
        if candidate and student_can_access_subject(user_id, candidate.subject):
            topic = candidate

    weak_names = [item["topic"].topic_name for item in summary["weak_topics"]]

    topic_context = ""
    analysis = None
    if topic:
        analysis = topic_insights.get(topic.id)
        assessments = (
            Assessment.query.filter_by(
                user_id=user_id, topic_id=topic.id, attempt_status="completed"
            )
            .order_by(Assessment.assessment_date.desc())
            .limit(3)
            .all()
        )
        avg_str = (
            f"{analysis['average_percentage']}% ({analysis['performance_status']})"
            if analysis and analysis["average_percentage"] is not None
            else "Not yet assessed"
        )
        scores_str = ", ".join(f"{a.assessment_name}: {a.percentage}%" for a in assessments) or "None"
        topic_context = (
            f"Selected Topic: {topic.topic_name} (Subject: {topic.subject.subject_name}). "
            f"Description: {topic.description or 'N/A'}. "
            f"Current Performance: {avg_str}. Recent Assessments: {scores_str}."
        )

    prompt = (
        "You are an AI Study Assistant inside an academic analytics platform.\n"
        f"Mode: {mode}\n"
        f"Student's identified weak topics: {', '.join(weak_names) if weak_names else 'None recorded yet'}.\n"
        f"{topic_context}\n"
        f"Student Request: {question or f'Provide {mode} help for the selected topic.'}\n"
        "Respond clearly with structured bullet points suitable for a student."
    )

    ai_response = call_gemini_text(prompt, timeout=15)
    used_gemini = ai_response is not None

    if not ai_response:
        ai_response = _fallback_assistant_response(
            question=question,
            mode=mode,
            topic=topic,
            topic_performance=analysis if topic else None,
            weak_names=weak_names,
        )

    return {
        "answer": ai_response,
        "used_gemini": used_gemini,
        "topic": topic,
        "mode": mode,
    }


def _fallback_assistant_response(
    question: str,
    mode: str,
    topic: Topic | None,
    topic_performance: dict | None,
    weak_names: list[str],
) -> str:
    """Deterministic Python-based academic assistant when Gemini API is not configured."""
    topic_label = topic.topic_name if topic else "your selected study area"
    subj_label = topic.subject.subject_name if topic else "your courses"
    desc = topic.description if topic and topic.description else "core principles and worked examples"

    perf_note = (
        f"Your current average in {topic_label} is {topic_performance['average_percentage']}% ({topic_performance['performance_status']})."
        if topic_performance and topic_performance["average_percentage"] is not None
        else f"No assessments are logged for {topic_label} yet."
    )

    if mode == "explain":
        return (
            f"Simplified Explanation — {topic_label} ({subj_label}):\n\n"
            f"• Core Idea: {topic_label} builds around {desc}.\n"
            f"• How to Approach It: Break problems into 3 steps — (1) identify given values/definitions, "
            "(2) select the matching rule or concept, and (3) verify the result with a quick sanity check.\n"
            f"• Your Status: {perf_note}"
        )

    if mode == "summarize":
        return (
            f"Topic Summary — {topic_label} ({subj_label}):\n\n"
            f"• Overview: {desc}\n"
            f"• Key Focus Areas: Definitions, standard problem patterns, and edge-case checks.\n"
            f"• Performance Context: {perf_note}"
        )

    if mode == "practice":
        return (
            f"Practice Questions for {topic_label}:\n\n"
            f"1. Conceptual Check: Explain the main purpose and core rule of {topic_label} in 3 sentences.\n"
            f"2. Applied Exercise: Create or pick a standard problem from {subj_label} covering {topic_label} and solve it step by step without notes.\n"
            f"3. Error Analysis: Look at your lowest-scoring assessment in {topic_label} and write down why the mistake happened and how to prevent it."
        )

    if mode == "strategy":
        weak_summary = ", ".join(weak_names[:4]) if weak_names else "none flagged yet"
        return (
            f"Recommended Revision Strategy ({topic_label}):\n\n"
            f"• Current Weak Areas: {weak_summary}\n"
            f"• Step 1 (20 min): Review foundational notes on {topic_label} and write a concise cheat-sheet.\n"
            "• Step 2 (25 min): Solve 5-8 graded exercises, starting from easy to medium.\n"
            "• Step 3 (10 min): Log a self-quiz in Assessments to track whether your average moves above 80%."
        )

    # Default Q&A mode
    weak_hint = (
        f"Based on your analytics, prioritize these weak topics first: {', '.join(weak_names[:3])}. "
        if weak_names
        else ""
    )
    return (
        f"Study Guidance for \"{question or topic_label}\":\n\n"
        f"• {perf_note}\n"
        f"• {weak_hint}"
        f"Focus on mastering the foundational concepts of {topic_label} ({desc}), "
        "reviewing past assessment errors, and completing a scheduled 30-45 minute practice block in the Smart Study Planner."
    )
