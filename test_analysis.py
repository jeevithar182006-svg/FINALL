"""Automated tests for AI weakness detection, thresholds, trends, and planner."""

from datetime import date, timedelta
import pytest
from app import create_app
from config import TestingConfig
from models import Analysis, Assessment, Subject, Topic, User, db
from services.analysis import (
    classify_performance,
    detect_trend,
    is_repeatedly_low,
    run_user_analysis,
)
from services.recommendation import sync_recommendations_for_user
from services.study_planner import generate_smart_plan


@pytest.fixture
def app_ctx():
    app = create_app(TestingConfig)
    with app.app_context():
        yield app


def test_classification_thresholds():
    assert classify_performance(80.0) == ("Strong", "Low")
    assert classify_performance(92.5) == ("Strong", "Low")
    assert classify_performance(79.99) == ("Average", "Moderate")
    assert classify_performance(60.0) == ("Average", "Moderate")
    assert classify_performance(59.99) == ("Weak", "High")
    assert classify_performance(30.0) == ("Weak", "Critical")


def test_trend_and_repeated_low_detection():
    assert detect_trend([60.0]) == ("Baseline", 0.0)
    assert detect_trend([50.0, 65.0]) == ("Improving", 15.0)
    assert detect_trend([80.0, 62.0]) == ("Declining", -18.0)
    assert detect_trend([70.0, 72.0]) == ("Stable", 2.0)

    assert is_repeatedly_low([40.0, 45.0]) is True
    assert is_repeatedly_low([80.0, 42.0]) is False
    assert is_repeatedly_low([40.0, 70.0, 45.0]) is True


def test_empty_assessment_data_handled_gracefully(app_ctx):
    user = User(name="Empty", email="empty@test.local", role="student", status="active")
    user.set_password("Pass123")
    db.session.add(user)
    db.session.commit()

    summary = run_user_analysis(user.id, notify=True)
    assert summary["total_assessments"] == 0
    assert summary["overall_average"] == 0.0
    assert summary["overall_status"] == "Not Assessed"


def test_analysis_deduplication_recommendations_and_planner(app_ctx):
    user = User(name="Analyst", email="analyst@test.local", role="student", status="active")
    user.set_password("Pass123")
    db.session.add(user)
    db.session.flush()

    subj = Subject(subject_name="OS", subject_code="CS301", semester="Sem 3", user_id=user.id)
    db.session.add(subj)
    db.session.flush()

    weak_topic = Topic(topic_name="Deadlocks", subject_id=subj.id)
    strong_topic = Topic(topic_name="Processes", subject_id=subj.id)
    db.session.add_all([weak_topic, strong_topic])
    db.session.flush()

    today = date.today()
    db.session.add_all(
        [
            Assessment(
                assessment_name="OS Quiz 1",
                subject_id=subj.id,
                topic_id=weak_topic.id,
                user_id=user.id,
                marks_obtained=15,
                total_marks=50,
                percentage=30.0,
                assessment_date=today - timedelta(days=5),
            ),
            Assessment(
                assessment_name="OS Quiz 2",
                subject_id=subj.id,
                topic_id=weak_topic.id,
                user_id=user.id,
                marks_obtained=20,
                total_marks=50,
                percentage=40.0,
                assessment_date=today - timedelta(days=1),
            ),
            Assessment(
                assessment_name="Proc Quiz",
                subject_id=subj.id,
                topic_id=strong_topic.id,
                user_id=user.id,
                marks_obtained=45,
                total_marks=50,
                percentage=90.0,
                assessment_date=today - timedelta(days=2),
            ),
        ]
    )
    db.session.commit()

    # Run analysis twice to verify no duplicate Analysis rows are created
    run_user_analysis(user.id, notify=True)
    summary = run_user_analysis(user.id, notify=True)
    assert Analysis.query.filter_by(user_id=user.id).count() == 2
    assert summary["weak_count"] == 1
    assert summary["strong_count"] == 1
    assert len(summary["repeated_low_topics"]) == 1

    recs = sync_recommendations_for_user(user.id)
    assert len(recs) == 2
    assert recs[0].priority == "High"
    assert recs[0].topic_id == weak_topic.id

    plans = generate_smart_plan(user.id, start_date=today, days=3, daily_minutes=90)
    assert len(plans) > 0
    assert plans[0].topic_id == weak_topic.id
