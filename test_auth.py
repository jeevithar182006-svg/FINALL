"""Automated tests for authentication, email verification, password reset, and isolation."""

import importlib.util
import sqlite3
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine
import app as app_module
from app import create_app
from config import TestingConfig
from models import Subject, User, db, utc_now
from services.email import (
    send_password_reset_email,
    send_verification_email,
)
from services.tokens import (
    generate_password_reset_token,
    generate_verification_token,
)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module, "send_verification_email", lambda *args: None)
    app = create_app(TestingConfig)
    with app.test_client() as test_client:
        yield test_client


def _register_and_login(client, name, email, password="Password123"):
    client.post(
        "/register",
        data={
            "name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
            "academic_program": "B.Sc. Computer Science",
        },
        follow_redirects=True,
    )
    with client.application.app_context():
        user = User.query.filter_by(email=email.lower()).first()
        token = generate_verification_token(
            client.application.config["SECRET_KEY"], user.id, user.email
        )
    client.get(f"/verify-email/{token}", follow_redirects=True)
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def test_student_registration_verification_and_login(client, monkeypatch):
    sent_codes = []

    def fake_send(config, name, recipient, verification_code, expiration_seconds):
        sent_codes.append((name, recipient, verification_code))

    monkeypatch.setattr(app_module, "send_verification_email", fake_send)
    resp = client.post(
        "/register",
        data={
            "name": "Test Student",
            "email": "student1@gmail.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Computer Science",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert len(sent_codes) == 1
    assert sent_codes[0][0] == "Test Student"
    assert sent_codes[0][1] == "student1@gmail.com"
    assert len(sent_codes[0][2]) == 6 and sent_codes[0][2].isdigit()

    # Unverified user cannot log in before entering the emailed code
    blocked = client.post(
        "/login",
        data={"email": "student1@gmail.com", "password": "Password123"},
        follow_redirects=True,
    )
    assert b"Please verify your email address before signing in." in blocked.data
    assert b"Resend verification code" in blocked.data

    verify_resp = client.post(
        "/verify-email",
        data={"email": "student1@gmail.com", "code": sent_codes[0][2]},
        follow_redirects=True,
    )
    assert verify_resp.status_code == 200
    assert b"Your email has been verified! You can now sign in." in verify_resp.data
    with client.application.app_context():
        verified_user = User.query.filter_by(email="student1@gmail.com").first()
        assert verified_user is not None
        assert verified_user.email_verification_code_hash is None

    login_resp = client.post(
        "/login",
        data={"email": "student1@gmail.com", "password": "Password123"},
        follow_redirects=True,
    )
    assert login_resp.status_code == 200
    assert b"Welcome back, Test Student!" in login_resp.data
    assert b"Student Dashboard" in login_resp.data
    assert b"B.Sc. Computer Science" in login_resp.data


def test_expired_email_code_is_rejected(client, monkeypatch):
    sent_codes = []

    def fake_send(config, name, recipient, verification_code, expiration_seconds):
        sent_codes.append(verification_code)

    monkeypatch.setattr(app_module, "send_verification_email", fake_send)
    client.post(
        "/register",
        data={
            "name": "Expired Code",
            "email": "expiredcode@gmail.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Computer Science",
        },
    )
    with client.application.app_context():
        user = User.query.filter_by(email="expiredcode@gmail.com").first()
        assert user is not None
        user.email_verification_expires_at = utc_now() - timedelta(seconds=1)
        db.session.commit()

    response = client.post(
        "/verify-email",
        data={"email": "expiredcode@gmail.com", "code": sent_codes[0]},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"verification code has expired" in response.data
    with client.application.app_context():
        user = User.query.filter_by(email="expiredcode@gmail.com").first()
        assert user is not None
        assert user.email_verified is False
        assert user.email_verification_code_hash is None


def test_email_code_is_invalidated_after_maximum_attempts(client, monkeypatch):
    sent_codes = []

    def fake_send(config, name, recipient, verification_code, expiration_seconds):
        sent_codes.append(verification_code)

    monkeypatch.setattr(app_module, "send_verification_email", fake_send)
    client.post(
        "/register",
        data={
            "name": "Attempt Limit",
            "email": "attemptlimit@gmail.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Computer Science",
        },
    )
    wrong_code = "000000" if sent_codes[0] != "000000" else "000001"

    for _ in range(client.application.config["EMAIL_OTP_MAX_ATTEMPTS"]):
        response = client.post(
            "/verify-email",
            data={"email": "attemptlimit@gmail.com", "code": wrong_code},
            follow_redirects=True,
        )
    assert b"attempt limit" in response.data

    with client.application.app_context():
        user = User.query.filter_by(email="attemptlimit@gmail.com").first()
        assert user is not None
        assert user.email_verified is False
        assert user.email_verification_code_hash is None


def test_registration_sends_verification_email_and_shows_confirmation(client, monkeypatch):
    sent = []

    def fake_send(config, name, recipient, verification_code, expiration_seconds):
        sent.append((name, recipient, verification_code))

    monkeypatch.setattr(app_module, "send_verification_email", fake_send)
    response = client.post(
        "/register",
        data={
            "name": "Email Student",
            "email": "emailstudent@gmail.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Computer Science",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert len(sent) == 1
    assert sent[0][:2] == ("Email Student", "emailstudent@gmail.com")
    assert len(sent[0][2]) == 6 and sent[0][2].isdigit()
    assert b"A verification code was sent to your email address." in response.data


def test_registration_email_failure_is_reported_on_login_page(client, monkeypatch):
    def fail_to_send(config, name, recipient, verification_code, expiration_seconds):
        raise RuntimeError("Email delivery is not configured.")

    monkeypatch.setattr(app_module, "send_verification_email", fail_to_send)
    response = client.post(
        "/register",
        data={
            "name": "Email Student",
            "email": "emailstudent@gmail.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Computer Science",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"verification email could not be sent" in response.data
    assert b"Verify Your Email" in response.data
    with client.application.app_context():
        user = User.query.filter_by(email="emailstudent@gmail.com").first()
        assert user is not None
        assert user.email_verified is False
        assert user.email_verification_code_hash is None


def test_verify_email_invalid_and_already_verified_tokens(client):
    invalid_resp = client.get("/verify-email/not-a-valid-token", follow_redirects=True)
    assert invalid_resp.status_code == 200
    assert b"verification link is invalid or has expired" in invalid_resp.data

    with client.application.app_context():
        user = User(
            name="Already Verified",
            email="verified@gmail.com",
            role="student",
            status="active",
            email_verified=True,
        )
        user.set_password("Password123")
        db.session.add(user)
        db.session.commit()
        token = generate_verification_token(
            client.application.config["SECRET_KEY"], user.id, user.email
        )

    repeat_resp = client.get(f"/verify-email/{token}", follow_redirects=True)
    assert repeat_resp.status_code == 200
    assert b"Your email is already verified." in repeat_resp.data


def test_resend_verification_email_flow(client, monkeypatch):
    sent = []

    def fake_send(config, name, recipient, verification_code, expiration_seconds):
        sent.append((name, recipient, verification_code))

    monkeypatch.setattr(app_module, "send_verification_email", fake_send)

    with client.application.app_context():
        user = User(
            name="Pending User",
            email="pending@gmail.com",
            role="student",
            status="active",
            email_verified=False,
        )
        user.set_password("Password123")
        db.session.add(user)
        db.session.commit()

    resp = client.post(
        "/resend-verification",
        data={"email": "pending@gmail.com"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert len(sent) == 1
    assert sent[0][1] == "pending@gmail.com"
    assert len(sent[0][2]) == 6 and sent[0][2].isdigit()
    assert b"If an unverified account exists for that email" in resp.data

    cooldown_resp = client.post(
        "/resend-verification",
        data={"email": "pending@gmail.com"},
        follow_redirects=True,
    )
    assert cooldown_resp.status_code == 200
    assert b"recently sent" in cooldown_resp.data
    assert len(sent) == 1

    # Unknown email returns same neutral message without sending email
    resp_unknown = client.post(
        "/resend-verification",
        data={"email": "missing@gmail.com"},
        follow_redirects=True,
    )
    assert resp_unknown.status_code == 200
    assert len(sent) == 1
    assert b"If an unverified account exists for that email" in resp_unknown.data


def test_forgot_and_reset_password_flow(client, monkeypatch):
    login_page = client.get("/login")
    assert b"Forgot password?" in login_page.data

    sent_resets = []

    def fake_send_reset(config, name, recipient, reset_url):
        sent_resets.append((name, recipient, reset_url))

    monkeypatch.setattr(app_module, "send_password_reset_email", fake_send_reset)

    with client.application.app_context():
        user = User(
            name="Reset Student",
            email="resetme@gmail.com",
            role="student",
            status="active",
            email_verified=False,
        )
        user.set_password("OldPass123")
        db.session.add(user)
        db.session.commit()

    forgot_resp = client.post(
        "/forgot-password",
        data={"email": "resetme@gmail.com"},
        follow_redirects=True,
    )
    assert forgot_resp.status_code == 200
    assert len(sent_resets) == 1
    assert sent_resets[0][:2] == ("Reset Student", "resetme@gmail.com")
    assert b"a password reset link has been sent" in forgot_resp.data

    reset_path = "/" + sent_resets[0][2].split("/", 3)[3]

    # Mismatched passwords rejected
    mismatch_resp = client.post(
        reset_path,
        data={"password": "NewPass123", "confirm_password": "OtherPass123"},
        follow_redirects=True,
    )
    assert b"Passwords do not match." in mismatch_resp.data

    # Successful password reset
    reset_resp = client.post(
        reset_path,
        data={"password": "NewPass123", "confirm_password": "NewPass123"},
        follow_redirects=True,
    )
    assert reset_resp.status_code == 200
    assert b"Your password has been reset successfully." in reset_resp.data

    # Token is single-use: replaying it after password change fails
    replay_resp = client.get(reset_path, follow_redirects=True)
    assert b"password reset link is invalid or has expired" in replay_resp.data

    # Old password fails, new password succeeds (and email is verified)
    old_login = client.post(
        "/login",
        data={"email": "resetme@gmail.com", "password": "OldPass123"},
        follow_redirects=True,
    )
    assert b"Invalid email or password." in old_login.data

    new_login = client.post(
        "/login",
        data={"email": "resetme@gmail.com", "password": "NewPass123"},
        follow_redirects=True,
    )
    assert new_login.status_code == 200
    assert b"Welcome back, Reset Student!" in new_login.data


def test_forgot_password_ignores_unknown_and_inactive_accounts(client, monkeypatch):
    sent_resets = []

    def fake_send_reset(config, name, recipient, reset_url):
        sent_resets.append((name, recipient, reset_url))

    monkeypatch.setattr(app_module, "send_password_reset_email", fake_send_reset)

    with client.application.app_context():
        inactive = User(
            name="Inactive User",
            email="inactive@gmail.com",
            role="student",
            status="inactive",
            email_verified=True,
        )
        inactive.set_password("Secret123")
        db.session.add(inactive)
        db.session.commit()

    resp1 = client.post(
        "/forgot-password",
        data={"email": "unknown@gmail.com"},
        follow_redirects=True,
    )
    resp2 = client.post(
        "/forgot-password",
        data={"email": "inactive@gmail.com"},
        follow_redirects=True,
    )
    assert resp1.status_code == 200
    assert resp2.status_code == 200
    assert sent_resets == []


def test_forgot_password_smtp_failure_reports_warning(client, monkeypatch):
    def fail_reset(config, name, recipient, reset_url):
        raise RuntimeError("SMTP unavailable")

    monkeypatch.setattr(app_module, "send_password_reset_email", fail_reset)

    with client.application.app_context():
        user = User(
            name="SMTP Fail",
            email="smtpfail@gmail.com",
            role="student",
            status="active",
            email_verified=True,
        )
        user.set_password("Secret123")
        db.session.add(user)
        db.session.commit()

    resp = client.post(
        "/forgot-password",
        data={"email": "smtpfail@gmail.com"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"password reset email could not be sent" in resp.data


def test_reset_password_rejects_expired_token(client):
    with client.application.app_context():
        user = User(
            name="Expired Token User",
            email="expired@gmail.com",
            role="student",
            status="active",
            email_verified=True,
        )
        user.set_password("Secret123")
        db.session.add(user)
        db.session.commit()
        token = generate_password_reset_token(
            client.application.config["SECRET_KEY"], user.id, user.password_hash
        )

    client.application.config["PASSWORD_RESET_EXPIRATION"] = -1
    resp = client.get(f"/reset-password/{token}", follow_redirects=True)
    assert resp.status_code == 200
    assert b"password reset link is invalid or has expired" in resp.data


def test_send_verification_and_reset_emails_via_smtp(monkeypatch):
    smtp = MagicMock()
    smtp_context = MagicMock()
    smtp_context.__enter__.return_value = smtp
    smtp_context.__exit__.return_value = False
    smtp_factory = MagicMock(return_value=smtp_context)
    monkeypatch.setattr("services.email.smtplib.SMTP", smtp_factory)

    ssl_smtp = MagicMock()
    ssl_context = MagicMock()
    ssl_context.__enter__.return_value = ssl_smtp
    ssl_context.__exit__.return_value = False
    ssl_factory = MagicMock(return_value=ssl_context)
    monkeypatch.setattr("services.email.smtplib.SMTP_SSL", ssl_factory)

    tls_config = {
        "MAIL_SERVER": "smtp.gmail.com",
        "MAIL_PORT": "587",
        "MAIL_USERNAME": "sender@gmail.com",
        "MAIL_PASSWORD": "app-password",
        "MAIL_DEFAULT_SENDER": "noreply@studyai.local",
    }
    send_verification_email(
        tls_config,
        "Alice",
        "alice@gmail.com",
        "123456",
    )
    smtp_factory.assert_called_once_with("smtp.gmail.com", 587, timeout=10)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("sender@gmail.com", "app-password")
    verify_msg = smtp.send_message.call_args.args[0]
    assert verify_msg["To"] == "alice@gmail.com"
    assert verify_msg["From"] == "noreply@studyai.local"
    assert "verification code" in verify_msg["Subject"].lower()
    assert "123456" in verify_msg.get_body(
        preferencelist=("plain",)
    ).get_content()

    ssl_config = {
        "MAIL_SERVER": "smtp.gmail.com",
        "MAIL_PORT": "465",
        "MAIL_USERNAME": "sender@gmail.com",
        "MAIL_PASSWORD": "app-password",
        "MAIL_DEFAULT_SENDER": "",
    }
    send_password_reset_email(
        ssl_config,
        "Alice",
        "alice@gmail.com",
        "http://127.0.0.1:5000/reset-password/xyz789",
    )
    assert ssl_factory.call_count == 1
    assert ssl_factory.call_args.args[:2] == ("smtp.gmail.com", 465)
    ssl_smtp.login.assert_called_once_with("sender@gmail.com", "app-password")
    reset_msg = ssl_smtp.send_message.call_args.args[0]
    assert reset_msg["To"] == "alice@gmail.com"
    assert "Reset" in reset_msg["Subject"]
    assert "http://127.0.0.1:5000/reset-password/xyz789" in reset_msg.get_body(
        preferencelist=("plain",)
    ).get_content()


def test_sqlite_migration_adds_email_verified_column(tmp_path):
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            name VARCHAR(120) NOT NULL,
            email VARCHAR(150) NOT NULL UNIQUE,
            password_hash VARCHAR(256) NOT NULL,
            role VARCHAR(20) NOT NULL,
            contact_info VARCHAR(120),
            academic_info VARCHAR(200),
            created_at DATETIME NOT NULL,
            status VARCHAR(20) NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO users (id, name, email, password_hash, role, contact_info, academic_info, created_at, status)
        VALUES (1, 'Legacy User', 'legacy@gmail.com', 'hash', 'student', '', '', '2026-01-01 00:00:00', 'active')
        """
    )
    conn.commit()
    conn.close()

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "0002_shared_curriculum.py"
    )
    spec = importlib.util.spec_from_file_location(
        "shared_curriculum_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration._upgrade_legacy_user_columns()
    engine.dispose()

    with sqlite3.connect(db_file) as conn:
        user = conn.execute(
            "SELECT email_verified, email_verification_code_hash, "
            "email_verification_attempts FROM users WHERE id=1"
        ).fetchone()
    assert user == (1, None, 0)


def test_non_gmail_registration_verification_and_login(client, monkeypatch):
    sent_codes = []

    def fake_send(config, name, recipient, verification_code, expiration_seconds):
        sent_codes.append((recipient, verification_code))

    monkeypatch.setattr(app_module, "send_verification_email", fake_send)
    resp = client.post(
        "/register",
        data={
            "name": "College User",
            "email": "student@college.edu",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Data Science",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert len(sent_codes) == 1
    assert sent_codes[0][0] == "student@college.edu"
    assert b"verification code was sent to your email address" in resp.data

    blocked = client.post(
        "/login",
        data={"email": "student@college.edu", "password": "Password123"},
        follow_redirects=True,
    )
    assert b"Please verify your email address before signing in." in blocked.data

    verified = client.post(
        "/verify-email",
        data={"email": "student@college.edu", "code": sent_codes[0][1]},
        follow_redirects=True,
    )
    assert b"Your email has been verified! You can now sign in." in verified.data

    login_response = client.post(
        "/login",
        data={"email": "student@college.edu", "password": "Password123"},
        follow_redirects=True,
    )
    assert b"Welcome back, College User!" in login_response.data

    profile_response = client.post(
        "/profile",
        data={
            "name": "College User",
            "email": "student@university.ac.in",
            "academic_program": "B.Sc. Data Science",
        },
        follow_redirects=True,
    )
    assert (
        b"Your email address was updated. Verify it before signing in."
        in profile_response.data
    )
    assert len(sent_codes) == 2
    assert sent_codes[1][0] == "student@university.ac.in"
    blocked_after_change = client.post(
        "/login",
        data={"email": "student@university.ac.in", "password": "Password123"},
        follow_redirects=True,
    )
    assert (
        b"Please verify your email address before signing in."
        in blocked_after_change.data
    )

    profile_verified = client.post(
        "/verify-email",
        data={"email": "student@university.ac.in", "code": sent_codes[1][1]},
        follow_redirects=True,
    )
    assert b"Your email has been verified! You can now sign in." in profile_verified.data

    updated_login = client.post(
        "/login",
        data={"email": "student@university.ac.in", "password": "Password123"},
        follow_redirects=True,
    )
    assert b"Welcome back, College User!" in updated_login.data
    with client.application.app_context():
        user = User.query.filter_by(email="student@university.ac.in").first()
        assert user is not None
        assert user.email_verified is True


@pytest.mark.parametrize(
    "email",
    ["not-an-email", "student@@college.edu", "student@-college.edu", "student@college..edu"],
)
def test_registration_rejects_invalid_email_format(client, email):
    response = client.post(
        "/register",
        data={
            "name": "Invalid Email",
            "email": email,
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Data Science",
        },
        follow_redirects=True,
    )

    assert b"Please enter a valid email address." in response.data
    with client.application.app_context():
        assert User.query.filter_by(email=email.lower()).first() is None


def test_duplicate_email_rejected(client):
    _register_and_login(client, "User One", "dup@gmail.com")
    client.get("/logout", follow_redirects=True)
    resp = client.post(
        "/register",
        data={
            "name": "User Two",
            "email": "DUP@gmail.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "academic_program": "B.Sc. Computer Science",
        },
        follow_redirects=True,
    )
    assert b"An account with this email already exists." in resp.data


def test_role_based_access_control(client):
    _register_and_login(client, "Regular Student", "rbac@gmail.com")
    admin_resp = client.get("/admin/dashboard")
    assert admin_resp.status_code == 403


def test_student_record_isolation(client):
    with client.application.app_context():
        s1 = User(name="S1", email="s1@gmail.com", role="student", status="active")
        s1.set_password("Secret123")
        s2 = User(name="S2", email="s2@gmail.com", role="student", status="active")
        s2.set_password("Secret123")
        db.session.add_all([s1, s2])
        db.session.flush()
        subj = Subject(
            subject_name="Physics",
            subject_code="PHY101",
            semester="Sem 1",
            user_id=s1.id,
        )
        db.session.add(subj)
        db.session.commit()
        s1_subj_id = subj.id

    # Login as Student 2 and try to view Student 1's subject
    client.post("/login", data={"email": "s2@gmail.com", "password": "Secret123"})
    resp = client.get(f"/subjects/{s1_subj_id}")
    assert resp.status_code == 403


def test_admin_can_toggle_student_status(client):
    with client.application.app_context():
        admin = User(name="Admin", email="adm@test.local", role="admin", status="active")
        admin.set_password("Admin123")
        student = User(name="Stud", email="stud@gmail.com", role="student", status="active")
        student.set_password("Stud123")
        db.session.add_all([admin, student])
        db.session.commit()
        stud_id = student.id

    client.post("/login", data={"email": "adm@test.local", "password": "Admin123"})
    resp = client.post(f"/admin/students/{stud_id}/toggle-status", follow_redirects=True)
    assert resp.status_code == 200
    assert b"inactive" in resp.data

    client.get("/logout")
    login_resp = client.post(
        "/login",
        data={"email": "stud@gmail.com", "password": "Stud123"},
        follow_redirects=True,
    )
    assert b"Your account is currently inactive" in login_resp.data
