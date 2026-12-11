"""Automated tests for Subject, Topic, and Assessment CRUD & validation."""

import pytest
from app import create_app
from config import TestingConfig
from models import Assessment, Subject, Topic, User, db


@pytest.fixture
def auth_client():
    app = create_app(TestingConfig)
    with app.app_context():
        student = User(
            name="Tester", email="tester@test.local", role="student", status="active"
        )
        student.set_password("Test@123")
        db.session.add(student)
        db.session.flush()

        subj = Subject(
            subject_name="Mathematics",
            subject_code="MATH101",
            semester="Sem 1",
            user_id=student.id,
        )
        db.session.add(subj)
        db.session.flush()

        topic = Topic(topic_name="Calculus", subject_id=subj.id)
        db.session.add(topic)
        db.session.commit()
        ids = {"subject_id": subj.id, "topic_id": topic.id, "user_id": student.id}

    with app.test_client() as client:
        client.post("/login", data={"email": "tester@test.local", "password": "Test@123"})
        yield client, ids


def test_subject_semester_dropdown(auth_client):
    client, ids = auth_client

    add_page = client.get("/subjects/add")
    assert add_page.status_code == 200
    for semester in range(1, 9):
        assert f"Sem {semester}".encode() in add_page.data

    create_response = client.post(
        "/subjects/add",
        data={
            "subject_name": "Data Structures",
            "subject_code": "CS201",
            "semester": "Sem 3",
            "description": "Core data structures",
        },
        follow_redirects=True,
    )
    assert create_response.status_code == 200
    assert b"Data Structures" in create_response.data
    assert b"Sem 3" in create_response.data

    edit_page = client.get(f"/subjects/{ids['subject_id']}/edit")
    assert edit_page.status_code == 200
    assert b'<option value="Sem 1" selected>' in edit_page.data


def test_assessment_crud_and_percentage(auth_client):
    client, ids = auth_client
    # Create assessment
    resp = client.post(
        "/assessments/add",
        data={
            "assessment_name": "Quiz 1",
            "subject_id": ids["subject_id"],
            "topic_id": ids["topic_id"],
            "marks_obtained": "38",
            "total_marks": "50",
            "assessment_date": "2026-11-15",
            "remarks": "Good progress",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"76.0%" in resp.data

    with client.application.app_context():
        a = Assessment.query.filter_by(assessment_name="Quiz 1").first()
        assert a is not None
        assert a.percentage == 76.0
        a_id = a.id

    # Edit assessment
    edit_resp = client.post(
        f"/assessments/{a_id}/edit",
        data={
            "assessment_name": "Quiz 1 Revised",
            "subject_id": ids["subject_id"],
            "topic_id": ids["topic_id"],
            "marks_obtained": "20",
            "total_marks": "50",
            "assessment_date": "2026-11-15",
            "remarks": "Updated score",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert b"40.0%" in edit_resp.data

    # Delete assessment
    del_resp = client.post(f"/assessments/{a_id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    with client.application.app_context():
        assert db.session.get(Assessment, a_id) is None


def test_invalid_marks_rejected(auth_client):
    client, ids = auth_client
    # Marks > total marks
    resp = client.post(
        "/assessments/add",
        data={
            "assessment_name": "Invalid Quiz",
            "subject_id": ids["subject_id"],
            "topic_id": ids["topic_id"],
            "marks_obtained": "60",
            "total_marks": "50",
            "assessment_date": "2026-11-15",
        },
        follow_redirects=True,
    )
    assert b"Marks obtained cannot exceed maximum marks." in resp.data

    # Zero total marks
    resp_zero = client.post(
        "/assessments/add",
        data={
            "assessment_name": "Zero Max",
            "subject_id": ids["subject_id"],
            "topic_id": ids["topic_id"],
            "marks_obtained": "0",
            "total_marks": "0",
            "assessment_date": "2026-11-15",
        },
        follow_redirects=True,
    )
    assert b"Maximum marks must be greater than zero." in resp_zero.data


def test_csv_and_pdf_export(auth_client):
    client, ids = auth_client
    client.post(
        "/assessments/add",
        data={
            "assessment_name": "Export Quiz",
            "subject_id": ids["subject_id"],
            "topic_id": ids["topic_id"],
            "marks_obtained": "42",
            "total_marks": "50",
            "assessment_date": "2026-11-20",
        },
    )
    csv_resp = client.get("/reports/export/csv")
    assert csv_resp.status_code == 200
    assert b"Export Quiz" in csv_resp.data

    pdf_resp = client.get("/reports/export/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.data.startswith(b"%PDF")
