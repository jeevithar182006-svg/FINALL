"""Smart study planner and progress tracking service."""

from datetime import date, timedelta
from models import Notification, StudyPlan, StudyProgress, Topic, db, utc_now
from services.analysis import build_analytics_summary


def recalculate_study_progress(user_id: int, topic_id: int | None = None) -> None:
    """Recalculate StudyProgress percentages from StudyPlan items."""
    query = StudyPlan.query.filter_by(user_id=user_id)
    if topic_id is not None:
        query = query.filter_by(topic_id=topic_id)
    plans = query.all()

    by_topic: dict[int, list[StudyPlan]] = {}
    for plan in plans:
        by_topic.setdefault(plan.topic_id, []).append(plan)

    target_topics = [topic_id] if topic_id is not None else list(by_topic.keys())

    for tid in target_topics:
        items = by_topic.get(tid, [])
        progress_row = StudyProgress.query.filter_by(
            user_id=user_id, topic_id=tid
        ).first()
        if not items:
            if progress_row:
                db.session.delete(progress_row)
            continue

        score_map = {"Completed": 100.0, "In Progress": 50.0, "Pending": 0.0}
        pct = round(
            sum(score_map.get(p.completion_status, 0.0) for p in items) / len(items), 2
        )
        if progress_row:
            previous_pct = progress_row.progress_percentage
            progress_row.progress_percentage = pct
            progress_row.last_updated = utc_now()
        else:
            previous_pct = 0.0
            progress_row = StudyProgress(
                user_id=user_id,
                topic_id=tid,
                progress_percentage=pct,
                last_updated=utc_now(),
            )
            db.session.add(progress_row)

        if pct == 100.0 and previous_pct < 100.0:
            topic = db.session.get(Topic, tid)
            if topic:
                db.session.add(
                    Notification(
                        user_id=user_id,
                        title=f"Study Goal Completed: {topic.topic_name}",
                        message=(
                            f"Great work! You completed 100% of your planned study sessions "
                            f"for {topic.topic_name}."
                        ),
                        notification_type="goal_completed",
                        is_read=False,
                    )
                )

    db.session.commit()


def generate_smart_plan(
    user_id: int, start_date: date | None = None, days: int = 7, daily_minutes: int = 90
) -> list[StudyPlan]:
    """Automatically schedule study sessions prioritizing weak topics first."""
    if start_date is None:
        start_date = date.today()
    days = max(1, min(days, 30))
    daily_minutes = max(30, min(daily_minutes, 480))

    summary = build_analytics_summary(user_id)
    status_order = {"Weak": 0, "Average": 1, "Not Assessed": 2, "Strong": 3}
    topic_insights = sorted(
        summary["topic_insights"],
        key=lambda item: (
            status_order.get(item["performance_status"], 4),
            item["average_percentage"]
            if item["average_percentage"] is not None
            else 101,
        ),
    )
    ordered_topics = [
        (
            item["topic"],
            item["performance_status"],
            item["average_percentage"],
        )
        for item in topic_insights
    ]

    if not ordered_topics:
        from services.curriculum import student_subject_query

        subjects = student_subject_query(user_id).all()
        topics = (
            Topic.query.filter(
                Topic.subject_id.in_([subject.id for subject in subjects]),
                Topic.is_active.is_(True),
            )
            .order_by(Topic.topic_name.asc())
            .all()
        )
        ordered_topics = [(topic, "Not Assessed", None) for topic in topics]

    # Weight weak topics more heavily in the rotation
    weighted_queue: list[tuple[Topic, str, int, str]] = []
    for topic, status, avg in ordered_topics:
        if status == "Weak":
            weighted_queue.append(
                (
                    topic,
                    status,
                    min(60, daily_minutes),
                    f"Intensive weak-topic review ({avg}%): revise core concepts and solve practice problems.",
                )
            )
            weighted_queue.append(
                (
                    topic,
                    status,
                    min(45, daily_minutes),
                    f"Targeted drill for {topic.topic_name}: re-attempt missed questions.",
                )
            )
        elif status == "Average":
            weighted_queue.append(
                (
                    topic,
                    status,
                    min(40, daily_minutes),
                    f"Consolidation session ({avg}%): practice medium-difficulty problems.",
                )
            )
        else:
            label = f"{avg}%" if avg is not None else "New topic"
            weighted_queue.append(
                (
                    topic,
                    status,
                    min(30, daily_minutes),
                    f"Spaced repetition & quick recap ({label}).",
                )
            )

    created_plans: list[StudyPlan] = []
    queue_idx = 0
    for day_offset in range(days):
        current_date = start_date + timedelta(days=day_offset)
        remaining_minutes = daily_minutes
        attempts = 0
        while remaining_minutes >= 20 and attempts < len(weighted_queue):
            topic, status, ideal_duration, desc = weighted_queue[queue_idx % len(weighted_queue)]
            queue_idx += 1
            attempts += 1
            duration = min(ideal_duration, remaining_minutes)

            # Avoid duplicate task on exact same date and topic
            duplicate = StudyPlan.query.filter_by(
                user_id=user_id, topic_id=topic.id, study_date=current_date
            ).first()
            if duplicate:
                continue

            plan = StudyPlan(
                user_id=user_id,
                topic_id=topic.id,
                study_date=current_date,
                duration=duration,
                task_description=desc,
                completion_status="Pending",
            )
            db.session.add(plan)
            created_plans.append(plan)
            remaining_minutes -= duration

    db.session.commit()
    recalculate_study_progress(user_id)
    return created_plans
