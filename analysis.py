"""AI-based weakness detection and academic performance analysis service."""

from collections import defaultdict
from models import (
    Analysis,
    Assessment,
    Notification,
    Subject,
    Topic,
    db,
    utc_now,
)
from services.curriculum import student_performance_subject_query


def classify_performance(average_percentage: float) -> tuple[str, str]:
    """Classify average percentage into (performance_status, weakness_level).

    Rules:
    - 80-100%: Strong (Weakness: Low)
    - 60-79.99%: Average (Weakness: Moderate)
    - Below 60%: Weak (Weakness: Critical if <35%, else High)
    """
    if average_percentage >= 80.0:
        return "Strong", "Low"
    if average_percentage >= 60.0:
        return "Average", "Moderate"
    if average_percentage < 35.0:
        return "Weak", "Critical"
    return "Weak", "High"


def detect_trend(percentages: list[float]) -> tuple[str, float]:
    """Compare latest score against previous score to detect trend.

    Returns (trend_label, delta_percentage).
    """
    if len(percentages) < 2:
        return "Baseline", 0.0
    latest = percentages[-1]
    previous = percentages[-2]
    delta = round(latest - previous, 2)
    if delta >= 5.0:
        return "Improving", delta
    if delta <= -5.0:
        return "Declining", delta
    return "Stable", delta


def is_repeatedly_low(percentages: list[float]) -> bool:
    """Return True when a topic shows repeated scores below 60%."""
    if len(percentages) < 2:
        return False
    # Two consecutive scores below 60% or at least two of the last three below 60%.
    recent = percentages[-3:]
    low_count = sum(1 for p in recent if p < 60.0)
    consecutive_low = percentages[-1] < 60.0 and percentages[-2] < 60.0
    return consecutive_low or low_count >= 2


def _create_notification_if_new(
    user_id: int, title: str, message: str, notification_type: str
) -> None:
    """Create a notification only if an identical unread notification does not exist."""
    existing = Notification.query.filter_by(
        user_id=user_id,
        title=title,
        notification_type=notification_type,
        is_read=False,
    ).first()
    if not existing:
        db.session.add(
            Notification(
                user_id=user_id,
                title=title,
                message=message,
                notification_type=notification_type,
                is_read=False,
            )
        )


def run_user_analysis(user_id: int, notify: bool = True) -> dict:
    """Recalculate and persist deduplicated Analysis records for a student.

    Handles empty datasets gracefully and avoids duplicate Analysis rows.
    """
    assessments = (
        Assessment.query.filter_by(user_id=user_id, attempt_status="completed")
        .order_by(Assessment.assessment_date.asc(), Assessment.id.asc())
        .all()
    )

    topic_map: dict[int, list[Assessment]] = defaultdict(list)
    for item in assessments:
        topic_map[item.topic_id].append(item)

    existing_analyses = {
        a.topic_id: a for a in Analysis.query.filter_by(user_id=user_id).all()
    }

    # Remove stale analysis records whose topics no longer have assessments
    for topic_id, analysis_row in list(existing_analyses.items()):
        if topic_id not in topic_map:
            db.session.delete(analysis_row)
            del existing_analyses[topic_id]

    topic_details = []
    for topic_id, topic_assessments in topic_map.items():
        topic = db.session.get(Topic, topic_id)
        if not topic:
            continue
        percentages = [a.percentage for a in topic_assessments]
        avg_pct = round(sum(percentages) / len(percentages), 2)
        status, weakness = classify_performance(avg_pct)
        trend_label, trend_delta = detect_trend(percentages)
        repeated_low = is_repeatedly_low(percentages)
        if repeated_low and status == "Weak":
            weakness = "Critical"

        analysis_row = existing_analyses.get(topic_id)
        if analysis_row:
            analysis_row.subject_id = topic.subject_id
            analysis_row.average_percentage = avg_pct
            analysis_row.performance_status = status
            analysis_row.weakness_level = weakness
            analysis_row.analysed_at = utc_now()
        else:
            analysis_row = Analysis(
                user_id=user_id,
                subject_id=topic.subject_id,
                topic_id=topic_id,
                average_percentage=avg_pct,
                performance_status=status,
                weakness_level=weakness,
                analysed_at=utc_now(),
            )
            db.session.add(analysis_row)

        if notify:
            if status == "Weak":
                _create_notification_if_new(
                    user_id=user_id,
                    title=f"Weak Topic Detected: {topic.topic_name}",
                    message=(
                        f"Your average in {topic.topic_name} is {avg_pct}%. "
                        "Prioritize targeted revision and practice."
                    ),
                    notification_type="weakness_alert",
                )
            if trend_label == "Declining":
                _create_notification_if_new(
                    user_id=user_id,
                    title=f"Performance Drop in {topic.topic_name}",
                    message=(
                        f"Your latest score dropped by {abs(trend_delta)}% compared to "
                        "your previous assessment. Review this topic soon."
                    ),
                    notification_type="performance_drop",
                )

        topic_details.append(
            {
                "topic": topic,
                "subject": topic.subject,
                "average_percentage": avg_pct,
                "latest_percentage": percentages[-1],
                "assessment_count": len(percentages),
                "performance_status": status,
                "weakness_level": weakness,
                "trend": trend_label,
                "trend_delta": trend_delta,
                "repeated_low": repeated_low,
            }
        )

    db.session.commit()
    return build_analytics_summary(user_id)


def build_analytics_summary(user_id: int) -> dict:
    """Build complete analytics payload (overall, subject-wise, topic-wise, trends)."""
    subjects = (
        student_performance_subject_query(user_id)
        .order_by(Subject.subject_name.asc())
        .all()
    )
    all_topics = (
        Topic.query.join(Subject)
        .filter(Subject.id.in_([subject.id for subject in subjects]))
        .order_by(Topic.topic_name.asc())
        .all()
    )
    assessments = (
        Assessment.query.filter_by(user_id=user_id, attempt_status="completed")
        .order_by(Assessment.assessment_date.asc(), Assessment.id.asc())
        .all()
    )
    assessments_by_topic: dict[int, list[Assessment]] = defaultdict(list)
    assessments_by_subject: dict[int, list[Assessment]] = defaultdict(list)
    for a in assessments:
        assessments_by_topic[a.topic_id].append(a)
        assessments_by_subject[a.subject_id].append(a)

    topic_insights = []
    strong_count = 0
    average_count = 0
    weak_count = 0
    unassessed_count = 0

    for topic in all_topics:
        topic_assessments = assessments_by_topic.get(topic.id, [])
        percentages = [a.percentage for a in topic_assessments]
        if percentages:
            avg_pct = round(sum(percentages) / len(percentages), 2)
            status, weakness = classify_performance(avg_pct)
            trend_label, trend_delta = detect_trend(percentages)
            repeated_low = is_repeatedly_low(percentages)
            if status == "Strong":
                strong_count += 1
            elif status == "Average":
                average_count += 1
            else:
                weak_count += 1
        else:
            avg_pct = None
            status = "Not Assessed"
            weakness = "None"
            trend_label = "No Data"
            trend_delta = 0.0
            repeated_low = False
            unassessed_count += 1

        topic_insights.append(
            {
                "topic": topic,
                "subject": topic.subject,
                "average_percentage": avg_pct,
                "latest_percentage": percentages[-1] if percentages else None,
                "assessment_count": len(percentages),
                "performance_status": status,
                "weakness_level": weakness,
                "trend": trend_label,
                "trend_delta": trend_delta,
                "repeated_low": repeated_low,
            }
        )

    subject_insights = []
    for subj in subjects:
        subj_assessments = assessments_by_subject.get(subj.id, [])
        subj_topics = [t for t in topic_insights if t["subject"].id == subj.id]
        weak_topics = [t for t in subj_topics if t["performance_status"] == "Weak"]
        if subj_assessments:
            subj_avg = round(
                sum(a.percentage for a in subj_assessments) / len(subj_assessments), 2
            )
            subj_status, subj_weakness = classify_performance(subj_avg)
            needs_attention = subj_status == "Weak" or len(weak_topics) > 0
        else:
            subj_avg = None
            subj_status = "Not Assessed"
            subj_weakness = "None"
            needs_attention = False

        subject_insights.append(
            {
                "subject": subj,
                "average_percentage": subj_avg,
                "assessment_count": len(subj_assessments),
                "topic_count": len(subj_topics),
                "weak_topic_count": len(weak_topics),
                "performance_status": subj_status,
                "weakness_level": subj_weakness,
                "needs_attention": needs_attention,
            }
        )

    overall_average = (
        round(sum(a.percentage for a in assessments) / len(assessments), 2)
        if assessments
        else 0.0
    )
    overall_status, _ = (
        classify_performance(overall_average) if assessments else ("Not Assessed", "None")
    )

    # Monthly summary
    monthly_buckets: dict[str, list[float]] = defaultdict(list)
    for a in assessments:
        key = a.assessment_date.strftime("%Y-%m")
        monthly_buckets[key].append(a.percentage)

    monthly_summary = []
    previous_month_avg = None
    for month_key in sorted(monthly_buckets.keys()):
        scores = monthly_buckets[month_key]
        m_avg = round(sum(scores) / len(scores), 2)
        change = (
            round(m_avg - previous_month_avg, 2)
            if previous_month_avg is not None
            else 0.0
        )
        monthly_summary.append(
            {
                "month": month_key,
                "assessment_count": len(scores),
                "average_percentage": m_avg,
                "change": change,
            }
        )
        previous_month_avg = m_avg

    weak_topics_list = sorted(
        [t for t in topic_insights if t["performance_status"] == "Weak"],
        key=lambda x: x["average_percentage"] if x["average_percentage"] is not None else 999,
    )
    declining_topics = [t for t in topic_insights if t["trend"] == "Declining"]
    improving_topics = [t for t in topic_insights if t["trend"] == "Improving"]
    repeated_low_topics = [t for t in topic_insights if t["repeated_low"]]

    return {
        "total_subjects": len(subjects),
        "total_topics": len(all_topics),
        "total_assessments": len(assessments),
        "overall_average": overall_average,
        "overall_status": overall_status,
        "strong_count": strong_count,
        "average_count": average_count,
        "weak_count": weak_count,
        "unassessed_count": unassessed_count,
        "topic_insights": topic_insights,
        "subject_insights": subject_insights,
        "weak_topics": weak_topics_list,
        "declining_topics": declining_topics,
        "improving_topics": improving_topics,
        "repeated_low_topics": repeated_low_topics,
        "monthly_summary": monthly_summary,
        "assessments": assessments,
    }
