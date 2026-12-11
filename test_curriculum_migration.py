"""Migration and integrity tests for the shared curriculum schema."""

import importlib.util
import sqlite3
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from flask_migrate import downgrade, upgrade
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app import create_app
from config import Config
from models import (
    Branch,
    Course,
    Scheme,
    Semester,
    StudentEnrollment,
    User,
    db,
)


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"
BASELINE = MIGRATIONS / "versions" / "0001_legacy_schema_baseline.py"


def _load_baseline():
    spec = importlib.util.spec_from_file_location("legacy_baseline", BASELINE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migration_config(database_path):
    class MigrationTestConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = False
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{database_path.as_posix()}"
        AUTO_CREATE_SCHEMA = False
        AUTO_SEED_DEMO_DATA = False

    return MigrationTestConfig


def _create_legacy_database(database_path, with_records=False):
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    baseline = _load_baseline()
    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            baseline.upgrade()
        connection.commit()

    if with_records:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users "
                    "(id, name, email, password_hash, role, created_at, status) "
                    "VALUES (1, 'Legacy Student', 'legacy@example.test', "
                    "'hash', 'student', '2026-01-01 00:00:00', 'active')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO subjects "
                    "(id, subject_name, subject_code, semester, user_id) "
                    "VALUES (41, 'Legacy Mathematics', 'MATH101', 'Sem 1', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO topics "
                    "(id, topic_name, subject_id) "
                    "VALUES (52, 'Algebra', 41)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO assessments "
                    "(id, assessment_name, subject_id, topic_id, user_id, "
                    "marks_obtained, total_marks, percentage, assessment_date) "
                    "VALUES (63, 'Legacy Quiz', 41, 52, 1, 8, 10, 80, '2026-01-02')"
                )
            )
    engine.dispose()


def _run_upgrade(database_path):
    app = create_app(_migration_config(database_path))
    with app.app_context():
        upgrade(directory=str(MIGRATIONS))
        db.session.remove()
        db.engine.dispose()


def _run_downgrade(database_path):
    app = create_app(_migration_config(database_path))
    with app.app_context():
        downgrade(revision="0001_legacy_baseline", directory=str(MIGRATIONS))
        db.session.remove()
        db.engine.dispose()


def test_upgrade_and_downgrade_preserve_legacy_record_ids(tmp_path):
    database_path = tmp_path / "legacy.db"
    _create_legacy_database(database_path, with_records=True)

    _run_upgrade(database_path)

    with sqlite3.connect(database_path) as connection:
        subject = connection.execute(
            "SELECT id, subject_name, user_id, semester_id FROM subjects WHERE id=41"
        ).fetchone()
        topic = connection.execute(
            "SELECT id, subject_id FROM topics WHERE id=52"
        ).fetchone()
        assessment = connection.execute(
            "SELECT id, subject_id, topic_id, user_id FROM assessments WHERE id=63"
        ).fetchone()
        subject_columns = {
            column[1]: column for column in connection.execute("PRAGMA table_info(subjects)")
        }
        fk_violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert subject == (41, "Legacy Mathematics", 1, None)
    assert topic == (52, 41)
    assert assessment == (63, 41, 52, 1)
    assert subject_columns["user_id"][3] == 0
    assert subject_columns["semester_id"][3] == 0
    assert fk_violations == []

    _run_downgrade(database_path)

    with sqlite3.connect(database_path) as connection:
        subject = connection.execute(
            "SELECT id, subject_name, user_id FROM subjects WHERE id=41"
        ).fetchone()
        topic = connection.execute(
            "SELECT id, subject_id FROM topics WHERE id=52"
        ).fetchone()
        assessment = connection.execute(
            "SELECT id, subject_id, topic_id, user_id FROM assessments WHERE id=63"
        ).fetchone()
        columns = {
            column[1] for column in connection.execute("PRAGMA table_info(subjects)")
        }
        fk_violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert subject == (41, "Legacy Mathematics", 1)
    assert topic == (52, 41)
    assert assessment == (63, 41, 52, 1)
    assert "semester_id" not in columns
    assert fk_violations == []


def test_production_app_startup_does_not_create_schema(tmp_path):
    database_path = tmp_path / "existing.db"
    _create_legacy_database(database_path)

    with sqlite3.connect(database_path) as connection:
        before_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }

    app = create_app(_migration_config(database_path))
    with app.app_context():
        db.session.remove()
        db.engine.dispose()

    with sqlite3.connect(database_path) as connection:
        after_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        subject_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(subjects)")
        }

    assert after_tables == before_tables
    assert "courses" not in after_tables
    assert "semester_id" not in subject_columns


def test_safe_upgrade_backs_up_before_applying_migrations(tmp_path):
    database_path = tmp_path / "to_upgrade.db"
    _create_legacy_database(database_path, with_records=True)
    app = create_app(_migration_config(database_path))

    result = app.test_cli_runner().invoke(args=["db-safe-upgrade"])

    assert result.exit_code == 0, result.output
    backups = list((tmp_path / "backups").glob("database_pre_migration_*.db"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as backup:
        assert backup.execute(
            "SELECT id, subject_id, topic_id FROM assessments WHERE id=63"
        ).fetchone() == (63, 41, 52)
        assert backup.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='courses'"
        ).fetchone() is None
    with sqlite3.connect(database_path) as migrated:
        assert migrated.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='courses'"
        ).fetchone() == ("courses",)
        assert migrated.execute(
            "SELECT university_name FROM universities WHERE university_code='VTU'"
        ).fetchone() == ("Visvesvaraya Technological University",)
        assert migrated.execute(
            "SELECT COUNT(*) FROM schemes WHERE scheme_code IN ('VTU-2022', 'VTU-2025')"
        ).fetchone()[0] == 2
        assert migrated.execute(
            "SELECT COUNT(*) FROM semesters sem "
            "JOIN branches b ON b.id = sem.branch_id "
            "JOIN courses c ON c.id = b.course_id "
            "WHERE c.course_code='BE' AND b.branch_code='CSE' "
            "AND sem.is_active=1"
        ).fetchone()[0] == 16
        assert migrated.execute(
            "SELECT COUNT(*) FROM subjects WHERE user_id IS NULL"
        ).fetchone()[0] == 0
        assert migrated.execute(
            "SELECT COUNT(*) FROM topics t JOIN subjects s ON s.id=t.subject_id "
            "WHERE s.user_id IS NULL"
        ).fetchone()[0] == 0
        university_indexes = {
            row[1] for row in migrated.execute("PRAGMA index_list(universities)")
        }
        assert "uq_university_name_normalized" in university_indexes
        assert migrated.execute("PRAGMA foreign_key_check").fetchall() == []


def test_latest_migration_adds_expandable_catalogue_without_seeding_syllabi(tmp_path):
    database_path = tmp_path / "catalogue.db"
    _create_legacy_database(database_path, with_records=True)

    _run_upgrade(database_path)

    with sqlite3.connect(database_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        course_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(courses)")
        }
        scheme_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(schemes)")
        }
        semester_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(semesters)")
        }
        assessment_fks = connection.execute(
            "PRAGMA foreign_key_list(assessments)"
        ).fetchall()
        assert connection.execute(
            "SELECT id, subject_id, topic_id FROM assessments WHERE id=63"
        ).fetchone() == (63, 41, 52)
        assert connection.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    assert {"units", "subtopics"} <= tables
    assert "course_category" in course_columns
    assert {
        "term_structure",
        "terms_per_year",
        "total_terms",
        "source_reference",
    } <= scheme_columns
    assert {"term_name"} <= semester_columns
    assert any(fk[2] == "topics" and fk[3] == "topic_id" for fk in assessment_fks)


def test_enrollment_constraints_and_downgrade_data_guard(tmp_path):
    database_path = tmp_path / "fresh.db"
    app = create_app(_migration_config(database_path))
    with app.app_context():
        upgrade(directory=str(MIGRATIONS))
        user = User(
            name="Student",
            email="student@example.test",
            role="student",
            status="active",
        )
        user.set_password("TestPassword")
        course = Course(course_code="BE", course_name="Bachelor of Engineering")
        branch = Branch(
            course=course, branch_code="CSE", branch_name="Computer Science"
        )
        scheme = Scheme(scheme_code="VTU-2022", scheme_name="VTU 2022 Scheme")
        semester = Semester(
            branch=branch,
            scheme=scheme,
            semester_number=1,
        )
        db.session.add_all([user, course, branch, scheme, semester])
        db.session.flush()
        future_scheme = Scheme(
            scheme_code="VTU-2028", scheme_name="VTU 2028 Scheme"
        )
        future_semester = Semester(
            branch=branch,
            scheme=future_scheme,
            semester_number=1,
        )
        db.session.add(future_semester)
        db.session.commit()
        assert Semester.query.filter_by(branch_id=branch.id, semester_number=1).count() == 2

        enrollment = StudentEnrollment(
            user_id=user.id,
            course_id=course.id,
            branch_id=branch.id,
            scheme_id=scheme.id,
            semester_id=semester.id,
        )
        db.session.add(enrollment)
        db.session.commit()

        duplicate_active = StudentEnrollment(
            user_id=user.id,
            course_id=course.id,
            branch_id=branch.id,
            scheme_id=scheme.id,
            semester_id=semester.id,
        )
        db.session.add(duplicate_active)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        other_course = Course(
            course_code="BTECH", course_name="Bachelor of Technology"
        )
        db.session.add(other_course)
        db.session.commit()
        mismatched_enrollment = StudentEnrollment(
            user_id=user.id,
            course_id=other_course.id,
            branch_id=branch.id,
            scheme_id=scheme.id,
            semester_id=semester.id,
            enrollment_status="completed",
        )
        db.session.add(mismatched_enrollment)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        with pytest.raises(SystemExit):
            downgrade(revision="0001_legacy_baseline", directory=str(MIGRATIONS))

        assert StudentEnrollment.query.filter_by(
            user_id=user.id, enrollment_status="active"
        ).count() == 1
        db.session.remove()
        db.engine.dispose()
