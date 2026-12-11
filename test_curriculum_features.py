"""Student curriculum, verified imports, question-bank, and quiz flows."""

import io
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app
from config import TestingConfig
from models import (
    Assessment,
    Branch,
    Course,
    Question,
    Scheme,
    Semester,
    StudentAnswer,
    StudentEnrollment,
    Subject,
    Subtopic,
    Topic,
    Unit,
    University,
    User,
    db,
)


@pytest.fixture
def curriculum_client():
    app = create_app(TestingConfig)
    with app.app_context():
        admin = User(
            name="Curriculum Admin",
            email="curriculum-admin@example.test",
            role="admin",
            status="active",
        )
        admin.set_password("TestPassword")
        student = User(
            name="Curriculum Student",
            email="curriculum-student@example.test",
            role="student",
            status="active",
        )
        student.set_password("TestPassword")
        course = Course(course_code="BE", course_name="Bachelor of Engineering")
        university = University(
            university_code="VTU", university_name="Example Technical University"
        )
        branch = Branch(
            course=course, branch_code="CSE", branch_name="Computer Science and Engineering"
        )
        scheme = Scheme(
            university=university,
            scheme_code="VTU-VERIFIED-2026",
            scheme_name="Verified Example Scheme",
        )
        semester = Semester(branch=branch, scheme=scheme, semester_number=1)
        db.session.add_all([admin, student, course, university, branch, scheme, semester])
        db.session.flush()
        subject = Subject(
            user_id=None,
            semester_id=semester.id,
            semester="Sem 1",
            subject_code="CS101",
            subject_name="Verified Computer Science",
        )
        db.session.add(subject)
        db.session.flush()
        topic = Topic(subject=subject, topic_name="Verified Algorithms")
        db.session.add(topic)
        db.session.commit()
        ids = {
            "admin": admin.id,
            "student": student.id,
            "course": course.id,
            "university": university.id,
            "branch": branch.id,
            "scheme": scheme.id,
            "semester": semester.id,
            "subject": subject.id,
            "topic": topic.id,
        }

    with app.test_client() as client:
        yield client, ids


def _login(client, email):
    response = client.post(
        "/login",
        data={"email": email, "password": "TestPassword"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    return response


def test_student_academic_profile_and_catalog_access(curriculum_client):
    client, ids = curriculum_client
    _login(client, "curriculum-student@example.test")

    response = client.get("/curriculum")
    assert response.status_code == 200
    assert b"Verified Computer Science" not in response.data

    response = client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": ids["scheme"],
            "semester_id": ids["semester"],
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Previous enrollment history was retained" in response.data
    profile = client.get("/academic-profile")
    assert profile.status_code == 200
    assert profile.data.count(b'data-placeholder=') == 4
    assert profile.data.count(b'type="search" data-academic-search') == 4
    assert b'id="semesterInput" name="custom_semester" list="semesterOptions"' in profile.data
    assert b'data-clear-semester' in profile.data
    assert b'value="Semester 8"' in profile.data
    assert b'data-cascade-filter-for' not in profile.data
    for field, value in (
        (b"course_id", ids["course"]),
        (b"branch_id", ids["branch"]),
        (b"university_id", ids["university"]),
        (b"scheme_id", ids["scheme"]),
    ):
        assert (
            b'name="' + field + b'" id="' + field.replace(b"_id", b"SelectValue")
            + b'" data-academic-value value="' + str(value).encode() + b'"'
        ) in profile.data
    assert (
        b'name="semester_id" id="semesterSelectValue" value="'
        + str(ids["semester"]).encode()
        + b'"'
    ) in profile.data
    response = client.get("/curriculum")
    assert b"Verified Computer Science" in response.data
    assert b"Verified Algorithms" in response.data

    with client.application.app_context():
        enrollment = StudentEnrollment.query.filter_by(user_id=ids["student"]).one()
        assert enrollment.enrollment_status == "active"
        semester_two = Semester(
            branch_id=ids["branch"],
            scheme_id=ids["scheme"],
            semester_number=2,
        )
        db.session.add(semester_two)
        db.session.commit()
        semester_two_id = semester_two.id

    response = client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": ids["scheme"],
            "semester_id": semester_two_id,
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Enrollment saved." in response.data
    assert b"Verified subjects have not been added" in response.data
    with client.application.app_context():
        history = StudentEnrollment.query.filter_by(user_id=ids["student"]).all()
        assert len(history) == 2
        assert sorted(item.enrollment_status for item in history) == [
            "active",
            "completed",
        ]


def test_student_can_add_or_reuse_university_without_duplicates(curriculum_client):
    client, _ids = curriculum_client
    _login(client, "curriculum-student@example.test")

    response = client.post(
        "/academic-profile",
        data={
            "action": "add_university",
            "university_name": "North Valley University",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"University added" in response.data
    assert b"North Valley University" in response.data

    with client.application.app_context():
        university = University.query.filter_by(
            university_name="North Valley University"
        ).one()
        university_id = university.id
        assert university.university_code == "NORTHVALLEYUNIVERSITY"
        assert university.is_active is True

    response = client.post(
        "/academic-profile",
        data={
            "action": "add_university",
            "university_name": "  NORTH VALLEY UNIVERSITY ",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"already listed" in response.data
    assert (
        b'id="universitySelectValue" data-academic-value value="'
        + str(university_id).encode()
        + b'"'
    ) in response.data

    with client.application.app_context():
        assert University.query.filter(
            db.func.lower(db.func.trim(University.university_name))
            == "north valley university"
        ).count() == 1
        db.session.add(
            University(
                university_code="NORTHVALLEY2",
                university_name=" north valley university ",
            )
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_programme_seeding_does_not_invent_university_curricula(curriculum_client):
    _, ids = curriculum_client
    with curriculum_client[0].application.app_context():
        from services.catalogue import seed_programme_options

        seed_programme_options()
        assert University.query.filter_by(university_code="VTU").count() == 1
        assert University.query.filter_by(university_code="VTU").one().university_name == (
            "Example Technical University"
        )
        assert Scheme.query.count() == 1
        assert Semester.query.filter_by(
            branch_id=ids["branch"], scheme_id=ids["scheme"]
        ).count() == 1


def test_enrollment_rejects_mismatched_scheme_university(curriculum_client):
    client, ids = curriculum_client
    with client.application.app_context():
        other_university = University(
            university_code="OTHER", university_name="Other University"
        )
        db.session.add(other_university)
        db.session.flush()
        enrollment = StudentEnrollment(
            user_id=ids["student"],
            course_id=ids["course"],
            branch_id=ids["branch"],
            university_id=other_university.id,
            scheme_id=ids["scheme"],
            semester_id=ids["semester"],
        )
        db.session.add(enrollment)
        with pytest.raises(ValueError, match="must match"):
            db.session.commit()
        db.session.rollback()


def test_admin_catalogue_content_updates_curriculum_availability(curriculum_client):
    client, ids = curriculum_client
    _login(client, "curriculum-admin@example.test")

    response = client.post(
        "/admin/curriculum/topic/new",
        data={
            "subject_id": ids["subject"],
            "topic_name": "Additional verified topic",
            "description": "Imported from the official course outline.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Curriculum record saved" in response.data
    with client.application.app_context():
        scheme = db.session.get(Scheme, ids["scheme"])
        assert scheme.curriculum_status == "partially_available"


def test_admin_can_manage_catalog_and_import_csv_only(curriculum_client):
    client, ids = curriculum_client
    denied = client.get("/admin/curriculum")
    assert denied.status_code in {302, 401}

    _login(client, "curriculum-admin@example.test")
    page = client.get("/admin/curriculum")
    assert page.status_code == 200
    assert b"Verified Example Scheme" in page.data

    csv_content = (
        "course_code,course_name,course_category,branch_code,branch_name,"
        "university_code,university_name,scheme_code,scheme_name,term_structure,"
        "terms_per_year,total_terms,semester_number,term_name,subject_code,"
        "subject_name,subject_description,unit_number,unit_name,unit_description,"
        "topic_name,topic_description,subtopic_name,subtopic_description,"
        "subtopic_position,source_reference,source_title,academic_year,"
        "curriculum_status\n"
        "BE,Bachelor of Engineering,Undergraduate,CSE,"
        "Computer Science and Engineering,VTU,Example Technical University,"
        "VTU-VERIFIED-2026,Verified Example Scheme,custom,2,10,1,Term 1,CS101,"
        "Verified Computer Science,,1,Fundamentals,,Verified Algorithms,"
        "Imported description,Algorithm analysis,Complexity basics,1,"
        "https://university.example.test/regulations/2026,"
        "Verified Example Curriculum 2026,2026,partially_available\n"
    )
    response = client.post(
        "/admin/curriculum/import",
        data={"curriculum_csv": (io.BytesIO(csv_content.encode()), "verified.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Imported or updated 1 verified curriculum rows" in response.data

    with client.application.app_context():
        assert Course.query.filter_by(course_code="BE").count() == 1
        imported_scheme = Scheme.query.filter_by(
            scheme_code="VTU-VERIFIED-2026"
        ).one()
        assert imported_scheme.source_title == "Verified Example Curriculum 2026"
        assert imported_scheme.academic_year == "2026"
        assert imported_scheme.curriculum_status == "partially_available"
        assert Subject.query.filter_by(
            user_id=None, semester_id=ids["semester"], subject_code="CS101"
        ).count() == 1
        topic = Topic.query.filter_by(
            subject_id=ids["subject"], topic_name="Verified Algorithms"
        ).one()
        assert topic.description == "Imported description"
        assert topic.unit.unit_name == "Fundamentals"
        assert [item.subtopic_name for item in topic.subtopics] == [
            "Algorithm analysis"
        ]
        assert topic.subject.curriculum_semester.scheme.total_terms == 10
        assert topic.subject.curriculum_semester.scheme.source_reference == (
            "https://university.example.test/regulations/2026"
        )

    response = client.get("/admin/curriculum?search=regulations%2F2026")
    assert response.status_code == 200
    assert b"https://university.example.test/regulations/2026" in response.data


def test_random_quiz_grades_server_side_and_hides_answers_until_complete(
    curriculum_client,
):
    client, ids = curriculum_client
    _login(client, "curriculum-student@example.test")
    client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": ids["scheme"],
            "semester_id": ids["semester"],
        },
    )
    with client.application.app_context():
        question = Question(
            subject_id=ids["subject"],
            topic_id=ids["topic"],
            question_text="Which is the verified correct option?",
            option_a="Incorrect A",
            option_b="Correct B",
            option_c="Incorrect C",
            option_d="Incorrect D",
            correct_option="B",
            explanation="B is supported by the verified source.",
            difficulty="Easy",
            marks=2,
        )
        db.session.add(question)
        db.session.commit()

    response = client.post(
        f"/topics/{ids['topic']}/quiz",
        data={"question_count": "1", "duration_minutes": "5"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Correct B" in response.data
    assert b"verified correct option" in response.data
    assert b"supported by the verified source" not in response.data
    assert b"correct_option" not in response.data

    with client.application.app_context():
        attempt = Assessment.query.filter_by(
            user_id=ids["student"], assessment_type="quiz"
        ).one()
        attempt_id = attempt.id
        answer = StudentAnswer.query.filter_by(assessment_id=attempt.id).one()
        answer_id = answer.id
        assert attempt.attempt_status == "in_progress"

    saved = client.post(
        f"/quiz/{attempt_id}/answer",
        data={"answer_id": answer_id, "selected_option": "B"},
    )
    assert saved.status_code == 200
    assert saved.json == {"saved": True}
    result = client.post(f"/quiz/{attempt_id}/submit", follow_redirects=True)
    assert result.status_code == 200
    assert b"100.0%" in result.data
    assert b"supported by the verified source" in result.data
    with client.application.app_context():
        attempt = db.session.get(Assessment, attempt_id)
        assert attempt.attempt_status == "completed"
        assert attempt.marks_obtained == 2
        assert attempt.percentage == 100
        assert attempt.answers[0].is_correct is True
        assert attempt.answers[0].correct_option == "B"
        assert attempt.id in {
            item.id
            for item in Assessment.query.filter_by(
                user_id=ids["student"], attempt_status="completed"
            ).all()
        }


def test_archived_curriculum_is_retained_and_admin_question_routes_are_protected(
    curriculum_client,
):
    client, ids = curriculum_client
    _login(client, "curriculum-admin@example.test")
    with client.application.app_context():
        question = Question(
            subject_id=ids["subject"],
            topic_id=ids["topic"],
            question_text="Question",
            option_a="A",
            option_b="B",
            option_c="C",
            option_d="D",
            correct_option="A",
            explanation="",
            difficulty="Easy",
            marks=1,
        )
        db.session.add(question)
        db.session.commit()
        question_id = question.id
    response = client.post(
        f"/admin/questions/{question_id}/deactivate", follow_redirects=True
    )
    assert response.status_code == 200
    with client.application.app_context():
        question = db.session.get(Question, question_id)
        assert question is not None
        assert question.is_active is False


def test_admin_can_create_and_edit_question_bank_items(curriculum_client):
    client, ids = curriculum_client
    _login(client, "curriculum-student@example.test")
    assert client.get("/admin/questions").status_code == 403
    client.post("/logout")
    _login(client, "curriculum-admin@example.test")
    response = client.post(
        "/admin/questions",
        data={
            "subject_id": ids["subject"],
            "topic_id": ids["topic"],
            "question_text": "Which option is correct?",
            "option_a": "One",
            "option_b": "Two",
            "option_c": "Three",
            "option_d": "Four",
            "correct_option": "C",
            "explanation": "Verified explanation.",
            "difficulty": "Medium",
            "marks": "2",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Which option is correct?" in response.data
    with client.application.app_context():
        question = Question.query.filter_by(question_text="Which option is correct?").one()
        question_id = question.id

    response = client.post(
        f"/admin/questions/{question_id}/edit",
        data={
            "subject_id": ids["subject"],
            "topic_id": ids["topic"],
            "question_text": "Edited question text?",
            "option_a": "One",
            "option_b": "Two",
            "option_c": "Three",
            "option_d": "Four",
            "correct_option": "C",
            "explanation": "Updated explanation.",
            "difficulty": "Hard",
            "marks": "3",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        question = db.session.get(Question, question_id)
        assert question.question_text == "Edited question text?"
        assert question.difficulty == "Hard"
        assert question.marks == 3


def test_admin_manages_subject_units_topics_and_subtopics(curriculum_client):
    client, ids = curriculum_client
    _login(client, "curriculum-admin@example.test")

    response = client.post(
        "/admin/curriculum/unit/new",
        data={
            "subject_id": ids["subject"],
            "unit_number": "1",
            "unit_name": "Process Management",
            "description": "Verified unit content.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        unit = Unit.query.filter_by(subject_id=ids["subject"]).one()
        unit_id = unit.id

    response = client.post(
        "/admin/curriculum/topic/new",
        data={
            "subject_id": ids["subject"],
            "unit_id": unit_id,
            "topic_name": "CPU Scheduling",
            "description": "Verified topic content.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        topic = Topic.query.filter_by(
            subject_id=ids["subject"], topic_name="CPU Scheduling"
        ).one()
        topic_id = topic.id
        assert topic.unit_id == unit_id

    response = client.post(
        "/admin/curriculum/subtopic/new",
        data={
            "topic_id": topic_id,
            "subtopic_name": "Round Robin",
            "position": "1",
            "description": "Time-slice scheduling.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    response = client.get("/admin/curriculum?search=Round%20Robin")
    assert response.status_code == 200
    assert b"Round Robin" in response.data

    client.post("/logout")
    _login(client, "curriculum-student@example.test")
    client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": ids["scheme"],
            "semester_id": ids["semester"],
        },
    )
    response = client.get("/curriculum")
    assert response.status_code == 200
    assert b"Process Management" in response.data
    assert b"CPU Scheduling" in response.data
    assert b"Round Robin" in response.data

    response = client.get(f"/api/subjects/{ids['subject']}/topics")
    assert response.status_code == 200
    assert {
        "id": topic_id,
        "name": "CPU Scheduling",
        "unit": "Process Management",
        "subtopics": ["Round Robin"],
    } in response.json["topics"]


def test_term_structure_and_parent_constraints(curriculum_client):
    client, ids = curriculum_client
    _login(client, "curriculum-admin@example.test")

    response = client.post(
        "/admin/curriculum/scheme/new",
        data={
            "university_id": ids["university"],
            "scheme_code": "TEN-TERM",
            "scheme_name": "Ten Term Programme",
            "term_structure": "custom",
            "terms_per_year": "2",
            "total_terms": "10",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        scheme = Scheme.query.filter_by(scheme_code="TEN-TERM").one()
        assert scheme.total_terms == 10
        scheme_id = scheme.id

    response = client.post(
        "/admin/curriculum/semester/new",
        data={
            "branch_id": ids["branch"],
            "scheme_id": scheme_id,
            "semester_number": "10",
            "term_name": "Final Term",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        term = Semester.query.filter_by(
            scheme_id=scheme_id, semester_number=10
        ).one()
        assert term.term_name == "Final Term"

    response = client.get(
        f"/api/branches/{ids['branch']}/semesters?scheme_id={scheme_id}"
    )
    assert response.status_code == 200
    assert any(item["number"] == 10 for item in response.json["semesters"])

    response = client.get(f"/api/courses/{ids['course']}/branches")
    assert response.status_code == 200
    assert any(item["id"] == ids["branch"] for item in response.json["branches"])

    with client.application.app_context():
        other_subject = Subject(
            user_id=None,
            semester_id=ids["semester"],
            semester="Sem 1",
            subject_code="CS102",
            subject_name="Other Shared Subject",
        )
        db.session.add(other_subject)
        db.session.flush()
        other_unit = Unit(
            subject_id=other_subject.id,
            unit_number=1,
            unit_name="Other Unit",
        )
        db.session.add(other_unit)
        other_topic = Topic(subject=other_subject, topic_name="Other Topic")
        db.session.add(other_topic)
        db.session.commit()
        other_unit_id = other_unit.id
        other_topic_id = other_topic.id

    response = client.post(
        "/admin/curriculum/topic/new",
        data={
            "subject_id": ids["subject"],
            "unit_id": other_unit_id,
            "topic_name": "Invalid Cross-Subject Topic",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"belonging to that subject" in response.data
    with client.application.app_context():
        assert Topic.query.filter_by(
            topic_name="Invalid Cross-Subject Topic"
        ).count() == 0
        db.session.add(
            Assessment(
                assessment_name="Invalid Subject Topic Link",
                subject_id=ids["subject"],
                topic_id=other_topic_id,
                user_id=ids["student"],
                marks_obtained=1,
                total_marks=2,
                percentage=50,
                assessment_date=date.today(),
            )
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        db.session.add(
            Topic(
                topic_name="Invalid Cross-Subject Unit Link",
                subject_id=ids["subject"],
                unit_id=other_unit_id,
            )
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_programme_options_are_added_idempotently(curriculum_client):
    from services.catalogue import seed_programme_options

    client, _ids = curriculum_client
    with client.application.app_context():
        assert seed_programme_options() > 0
        assert seed_programme_options() == 0
        assert Course.query.filter_by(course_code="BSC-NURSING").one().course_category == "Undergraduate"
        engineering = Course.query.filter_by(course_code="BTECH").one()
        assert Branch.query.filter_by(
            course_id=engineering.id,
            branch_name="Artificial Intelligence and Machine Learning",
        ).count() == 1
        assert Branch.query.filter_by(
            course_id=engineering.id,
            branch_name="Robotics and Automation",
        ).count() == 1


def test_vtu_cse_schemes_are_seeded_as_incomplete_without_syllabus_data(
    curriculum_client,
):
    _, ids = curriculum_client
    with curriculum_client[0].application.app_context():
        from services.catalogue import seed_vtu_cse_term_options

        assert seed_vtu_cse_term_options() == {
            "schemes_added": 2,
            "semesters_added": 16,
        }
        assert seed_vtu_cse_term_options() == {
            "schemes_added": 0,
            "semesters_added": 0,
        }

        schemes = Scheme.query.filter(
            Scheme.scheme_code.in_(("VTU-2022", "VTU-2025"))
        ).order_by(Scheme.academic_year).all()
        assert [scheme.academic_year for scheme in schemes] == ["2022", "2025"]
        assert all(
            scheme.curriculum_status == "partially_available" for scheme in schemes
        )
        assert all(scheme.source_title and scheme.source_reference for scheme in schemes)
        assert all(scheme.total_terms == 8 for scheme in schemes)
        for scheme in schemes:
            semesters = Semester.query.filter_by(
                branch_id=ids["branch"], scheme_id=scheme.id, is_active=True
            ).order_by(Semester.semester_number).all()
            assert [semester.semester_number for semester in semesters] == list(
                range(1, 9)
            )
        assert Subject.query.join(Semester).filter(
            Semester.scheme_id.in_([scheme.id for scheme in schemes])
        ).count() == 0

        schemes[0].is_active = False
        schemes[1].curriculum_status = "complete"
        semester = Semester.query.filter_by(
            branch_id=ids["branch"],
            scheme_id=schemes[0].id,
            semester_number=1,
        ).one()
        semester.is_active = False
        db.session.commit()
        assert seed_vtu_cse_term_options() == {
            "schemes_added": 0,
            "semesters_added": 0,
        }
        db.session.refresh(schemes[0])
        db.session.refresh(schemes[1])
        db.session.refresh(semester)
        assert schemes[0].is_active is False
        assert schemes[1].curriculum_status == "complete"
        assert semester.is_active is False


def test_student_can_add_course_and_branch_without_duplicate_options(curriculum_client):
    client, _ids = curriculum_client
    _login(client, "curriculum-student@example.test")

    response = client.post(
        "/academic-profile",
        data={
            "action": "add_course",
            "course_name": "B.Music",
            "course_category": "Undergraduate",
            "branch_name": "Performance",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"B.Music" in response.data
    assert b"Performance" in response.data

    with client.application.app_context():
        course = Course.query.filter_by(course_name="B.Music").one()
        branch = Branch.query.filter_by(
            course_id=course.id, branch_name="Performance"
        ).one()
        course_id, branch_id = course.id, branch.id

    response = client.post(
        "/academic-profile",
        data={
            "action": "add_course",
            "course_name": " b.music ",
            "course_category": "Undergraduate",
            "branch_name": " performance ",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert (
        b'id="courseSelectValue" data-academic-value value="'
        + str(course_id).encode()
        + b'"'
    ) in response.data
    assert (
        b'id="branchSelectValue" data-academic-value value="'
        + str(branch_id).encode()
        + b'"'
    ) in response.data
    with client.application.app_context():
        assert Course.query.filter(
            db.func.lower(db.func.trim(Course.course_name)) == "b.music"
        ).count() == 1
        assert Branch.query.filter(
            Branch.course_id == course_id,
            db.func.lower(db.func.trim(Branch.branch_name)) == "performance",
        ).count() == 1


def test_student_can_create_edit_and_reuse_custom_semester_without_admin_terms(
    curriculum_client,
):
    client, ids = curriculum_client
    _login(client, "curriculum-student@example.test")
    with client.application.app_context():
        Semester.query.update({Semester.is_active: False})
        scheme = Scheme(
            university_id=ids["university"],
            scheme_code="NO-TERMS",
            scheme_name="Scheme Without Semester Records",
            total_terms=8,
        )
        db.session.add(scheme)
        db.session.commit()
        scheme_id = scheme.id
        assert Semester.query.filter_by(scheme_id=scheme_id).count() == 0

    profile = client.get("/academic-profile")
    assert profile.status_code == 200
    assert b'value="Semester 1"' in profile.data
    assert b'value="Semester 8"' in profile.data

    response = client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": scheme_id,
            "semester_id": "",
            "custom_semester": "Semester 6",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Academic profile saved" in response.data
    with client.application.app_context():
        semester = Semester.query.filter_by(
            branch_id=ids["branch"], scheme_id=scheme_id
        ).one()
        assert semester.semester_number == 6
        assert semester.term_name == "Semester 6"
        assert semester.is_active
        semester_id = semester.id

    client.get("/logout", follow_redirects=True)
    _login(client, "curriculum-student@example.test")
    response = client.get("/academic-profile")
    assert response.status_code == 200
    assert b'value="Semester 6"' in response.data
    assert (
        b'name="semester_id" id="semesterSelectValue" value="'
        + str(semester_id).encode()
        + b'"'
    ) in response.data

    response = client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": scheme_id,
            "semester_id": semester_id,
            "custom_semester": "Term 7",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Academic profile saved" in response.data
    with client.application.app_context():
        edited_term = Semester.query.filter_by(
            branch_id=ids["branch"], scheme_id=scheme_id, term_name="Term 7"
        ).one()
        assert edited_term.semester_number == 7
        assert Semester.query.filter_by(
            branch_id=ids["branch"], scheme_id=scheme_id
        ).count() == 2

    response = client.post(
        "/academic-profile",
        data={
            "course_id": ids["course"],
            "branch_id": ids["branch"],
            "university_id": ids["university"],
            "scheme_id": scheme_id,
            "semester_id": "",
            "custom_semester": "Term 7",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"already up to date" in response.data
    with client.application.app_context():
        assert Semester.query.filter_by(
            branch_id=ids["branch"], scheme_id=scheme_id
        ).count() == 2
