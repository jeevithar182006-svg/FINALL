"""Main Flask application for AI Study Weakness Analyser."""

import hashlib
import ipaddress
import os
import smtplib
import sqlite3
import time
from datetime import date, datetime, timedelta
from email.errors import HeaderParseError, InvalidHeaderDefect
from email.headerregistry import Address
from functools import wraps

import click
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from flask_migrate import Migrate, upgrade as flask_migrate_upgrade
from sqlalchemy import inspect
from sqlalchemy.engine import make_url
from config import Config
from services.email import (
    send_password_reset_email,
    send_verification_email,
)
from services.tokens import (
    generate_email_otp,
    generate_password_reset_token,
    password_token_matches_user,
    verify_email_otp,
    verify_password_reset_token,
    verify_verification_token,
)
from models import (
    ActivityLog,
    Analysis,
    Assessment,
    Notification,
    Recommendation,
    StudyPlan,
    StudyProgress,
    StudentEnrollment,
    Subject,
    Topic,
    User,
    db,
    utc_now,
)
from services.ai_assistant import answer_student_question
from services.analysis import build_analytics_summary, run_user_analysis
from services.recommendation import (
    get_ordered_recommendations,
    get_recommendation_study_guide,
    sync_recommendations_for_user,
)
from services.report_generator import generate_assessments_csv, generate_performance_pdf
from services.seed import seed_demo_data
from services.catalogue import seed_programme_options, seed_vtu_cse_term_options
from services.study_planner import generate_smart_plan, recalculate_study_progress
from services.curriculum import (
    get_active_enrollment,
    student_can_access_subject,
    student_subject_query,
)
from curriculum_routes import curriculum_bp

csrf = CSRFProtect()
migrate = Migrate()

ACADEMIC_PROGRAMS = [
    "B.Sc. Computer Science",
    "B.Tech / B.E. Computer Science",
    "B.Sc. Data Science",
    "B.C.A. (Bachelor of Computer Applications)",
    "M.C.A. (Master of Computer Applications)",
    "B.Sc. Information Technology",
    "B.Sc. Mathematics / Statistics",
    "B.Tech Electronics & Communication",
    "B.B.A. / B.Com",
    "M.Sc. Computer Science",
    "High School / Competitive Exam Prep",
    "Other",
]

SEMESTER_OPTIONS = [f"Sem {number}" for number in range(1, 9)]


def _is_valid_email(email: str) -> bool:
    """Validate an email address without limiting its provider or domain."""
    try:
        if len(email.encode("utf-8")) > 254:
            return False
        address = Address(addr_spec=email)
    except (HeaderParseError, InvalidHeaderDefect, UnicodeError, ValueError):
        return False

    if not address.username or len(address.username.encode("utf-8")) > 64:
        return False

    domain = address.domain
    if not domain:
        return False
    if domain.startswith("[") and domain.endswith("]"):
        address_literal = domain[1:-1]
        try:
            if address_literal.lower().startswith("ipv6:"):
                ipaddress.IPv6Address(address_literal[5:])
            else:
                ipaddress.ip_address(address_literal)
        except ValueError:
            return False
        return True

    try:
        ascii_domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        return False

    if len(ascii_domain) > 253:
        return False
    return all(
        label
        and len(label) <= 63
        and label[0].isalnum()
        and label[-1].isalnum()
        and all(character.isalnum() or character == "-" for character in label)
        for label in ascii_domain.split(".")
    )


def _resolve_academic_info(form_data) -> str:
    """Resolve academic program from dropdown selection or fallback text input."""
    selected = form_data.get("academic_program", "").strip()
    custom = form_data.get("academic_info_custom", "").strip()
    direct = form_data.get("academic_info", "").strip()
    if selected == "Other":
        return custom or "Other"
    if selected:
        return selected
    return direct


def create_app(config_class=Config) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Ensure instance directory exists for SQLite database
    if not app.config.get("TESTING"):
        instance_dir = app.config["INSTANCE_DIR"]
        if not instance_dir.exists():
            instance_dir.mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    migrate.init_app(app, db, compare_type=True, render_as_batch=True)
    app.register_blueprint(curriculum_bp)

    @app.cli.command("db-safe-upgrade")
    def db_safe_upgrade():
        """Back up the configured SQLite database, then apply Alembic upgrades."""
        database_url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
        if database_url.get_backend_name() != "sqlite":
            raise click.ClickException(
                "db-safe-upgrade only supports the configured SQLite database."
            )
        database_name = database_url.database
        if not database_name or database_name == ":memory:":
            raise click.ClickException(
                "A file-backed SQLite database is required for a recoverable backup."
            )

        database_path = os.path.abspath(database_name)
        backup_path = None
        if os.path.exists(database_path):
            backup_dir = os.path.join(os.path.dirname(database_path), "backups")
            os.makedirs(backup_dir, exist_ok=True)
            backup_name = (
                "database_pre_migration_"
                + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                + ".db"
            )
            backup_path = os.path.join(backup_dir, backup_name)
            source_uri = (
                "file:" + database_path.replace("\\", "/") + "?mode=ro"
            )
            with sqlite3.connect(source_uri, uri=True) as source:
                with sqlite3.connect(backup_path) as destination:
                    source.backup(destination)

            with sqlite3.connect(
                "file:"
                + backup_path.replace("\\", "/")
                + "?mode=ro",
                uri=True,
            ) as backup:
                integrity = backup.execute("PRAGMA integrity_check").fetchone()[0]
                foreign_key_violations = backup.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall()
            if integrity != "ok":
                raise click.ClickException(
                    f"Database backup failed its integrity check: {backup_path}"
                )
            if foreign_key_violations:
                raise click.ClickException(
                    "Database backup contains foreign-key violations; "
                    f"refusing to migrate: {foreign_key_violations[:10]}"
                )
            click.echo(f"SQLite backup created and verified: {backup_path}")
        else:
            click.echo("No existing database file; no backup was necessary.")

        flask_migrate_upgrade(
            directory=os.path.join(os.path.dirname(__file__), "migrations")
        )
        added_options = seed_programme_options()
        vtu_terms = seed_vtu_cse_term_options()
        click.echo("Database migrations applied.")
        click.echo(f"Added {added_options} missing programme and branch options.")
        click.echo(
            "VTU B.E. CSE options: "
            f"{vtu_terms['schemes_added']} schemes, "
            f"{vtu_terms['semesters_added']} semesters added."
        )

    @app.cli.command("catalogue-seed-programmes")
    def catalogue_seed_programmes():
        """Add missing built-in programme and branch choices."""
        existing_tables = set(inspect(db.engine).get_table_names())
        if not {"courses", "branches"} <= existing_tables:
            raise click.ClickException(
                "Run db-safe-upgrade before seeding programme options."
            )
        added_options = seed_programme_options()
        click.echo(f"Added {added_options} missing programme and branch options.")

    def get_current_user() -> User | None:
        uid = session.get("user_id")
        if not uid:
            return None
        user = db.session.get(User, uid)
        if not user or not user.is_active:
            session.clear()
            return None
        return user

    def log_activity(user_id: int, text: str) -> None:
        db.session.add(ActivityLog(user_id=user_id, activity=text[:255]))
        db.session.commit()

    def clear_email_otp(user: User, clear_sent_at: bool = True) -> None:
        user.email_verification_code_hash = None
        user.email_verification_expires_at = None
        user.email_verification_attempts = 0
        if clear_sent_at:
            user.email_verification_sent_at = None

    def send_email_otp(user: User) -> None:
        code, code_hash = generate_email_otp(
            app.config["SECRET_KEY"], user.id, user.email
        )
        sent_at = utc_now()
        expiration_seconds = max(1, int(app.config["EMAIL_OTP_EXPIRATION"]))
        user.email_verification_code_hash = code_hash
        user.email_verification_expires_at = sent_at + timedelta(
            seconds=expiration_seconds
        )
        user.email_verification_attempts = 0
        user.email_verification_sent_at = sent_at
        db.session.commit()

        try:
            send_verification_email(
                app.config, user.name, user.email, code, expiration_seconds
            )
        except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
            clear_email_otp(user)
            db.session.commit()
            raise

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not user:
                flash("Please log in to access this page.", "warning")
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    def role_required(*roles):
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                user = get_current_user()
                if not user:
                    flash("Please log in to continue.", "warning")
                    return redirect(url_for("login"))
                if user.role not in roles:
                    abort(403)
                return view(*args, **kwargs)

            return wrapped

        return decorator

    @app.context_processor
    def inject_globals():
        user = get_current_user()
        unread_count = 0
        recent_notifs = []
        if user:
            unread_count = Notification.query.filter_by(
                user_id=user.id, is_read=False
            ).count()
            recent_notifs = (
                Notification.query.filter_by(user_id=user.id)
                .order_by(Notification.created_at.desc())
                .limit(5)
                .all()
            )
        return {
            "current_user": user,
            "unread_notifications_count": unread_count,
            "recent_notifications": recent_notifs,
            "gemini_enabled": bool(app.config.get("GEMINI_API_KEY")),
            "academic_programs": ACADEMIC_PROGRAMS,
            "semester_options": SEMESTER_OPTIONS,
            "email_otp_expiration_minutes": max(
                1, (int(app.config["EMAIL_OTP_EXPIRATION"]) + 59) // 60
            ),
        }

    # -------------------------------------------------------------------------
    # Error Handlers
    # -------------------------------------------------------------------------
    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/404.html"), 404

    # -------------------------------------------------------------------------
    # 1. Public & Authentication Routes
    # -------------------------------------------------------------------------
    @app.route("/")
    def index():
        user = get_current_user()
        if user:
            if user.is_admin:
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("student_dashboard"))
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if get_current_user():
            return redirect(url_for("index"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            if not email or not password:
                flash("Email and password are required.", "danger")
                return render_template("login.html", email=email)
            if not _is_valid_email(email):
                flash("Please enter a valid email address.", "danger")
                return render_template("login.html", email=email)

            user = User.query.filter_by(email=email).first()
            if not user or not user.check_password(password):
                flash("Invalid email or password.", "danger")
                return render_template("login.html", email=email)

            if not user.is_active:
                flash("Your account is currently inactive. Contact an administrator.", "danger")
                return render_template("login.html", email=email)

            if not user.email_verified:
                flash(
                    "Please verify your email address before signing in. "
                    "Check your inbox or request a new verification code.",
                    "warning",
                )
                return render_template(
                    "login.html", email=email, show_resend_verification=True
                )

            session.clear()
            session["user_id"] = user.id
            session["user_role"] = user.role
            log_activity(user.id, "Logged in to the platform.")
            flash(f"Welcome back, {user.name}!", "success")

            next_url = request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(
                url_for("admin_dashboard" if user.is_admin else "student_dashboard")
            )

        return render_template(
            "login.html",
            email=request.args.get("email", "").strip().lower(),
            show_resend_verification=bool(request.args.get("resend")),
        )

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if get_current_user():
            return redirect(url_for("index"))

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")
            academic_info = _resolve_academic_info(request.form)
            contact_info = request.form.get("contact_info", "").strip()

            errors = []
            if len(name) < 2:
                errors.append("Full name must be at least 2 characters.")
            if not _is_valid_email(email):
                errors.append("Please enter a valid email address.")
            if len(password) < 6:
                errors.append("Password must be at least 6 characters.")
            if password != confirm_password:
                errors.append("Passwords do not match.")
            if User.query.filter_by(email=email).first():
                errors.append("An account with this email already exists.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template(
                    "register.html",
                    name=name,
                    email=email,
                    academic_info=academic_info,
                    contact_info=contact_info,
                )

            student = User(
                name=name,
                email=email,
                role="student",
                academic_info=academic_info,
                contact_info=contact_info,
                status="active",
                email_verified=False,
            )
            student.set_password(password)
            db.session.add(student)
            db.session.commit()

            db.session.add(
                Notification(
                    user_id=student.id,
                    title="Welcome to AI Study Weakness Analyser",
                    message="Start by adding your subjects, topics, and assessment scores to unlock personalized insights.",
                    notification_type="system",
                )
            )
            db.session.commit()
            log_activity(student.id, "Registered a new student account.")

            try:
                send_email_otp(student)
            except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
                app.logger.exception("Could not send verification email.")
                flash(
                    "Your account was created, but the verification email could not be sent. "
                    "Please check the email settings or request another code.",
                    "warning",
                )
                return redirect(url_for("verify_email", email=student.email))
            else:
                flash(
                    "Registration successful! A verification code was sent to your email address. "
                    "Please verify your email before logging in.",
                    "success",
                )
            return redirect(url_for("verify_email", email=student.email))

        return render_template("register.html")

    @app.route("/verify-email", methods=["GET", "POST"])
    @app.route("/verify-email/<token>")
    def verify_email(token: str | None = None):
        if token:
            payload = verify_verification_token(
                app.config["SECRET_KEY"],
                token,
                max_age=app.config.get("EMAIL_VERIFICATION_EXPIRATION", 86400),
            )
            user = db.session.get(User, payload["user_id"]) if payload else None
            if not payload or not user or user.email != payload["email"]:
                flash(
                    "The verification link is invalid or has expired. "
                    "Please request a new code.",
                    "danger",
                )
                return redirect(url_for("resend_verification"))
            if not user.is_active:
                flash("Your account is currently inactive. Contact an administrator.", "danger")
                return redirect(url_for("login"))
            if user.email_verified:
                flash("Your email is already verified. You can sign in.", "info")
                return redirect(url_for("login", email=user.email))

            user.email_verified = True
            clear_email_otp(user)
            db.session.commit()
            log_activity(user.id, "Verified email address.")
            flash("Your email has been verified! You can now sign in.", "success")
            return redirect(url_for("login", email=user.email))

        email = request.form.get("email", "").strip().lower() if request.method == "POST" else (
            request.args.get("email", "").strip().lower()
        )
        if request.method == "POST":
            code = request.form.get("code", "").strip()
            user = User.query.filter_by(email=email).first()
            if not user or not user.is_active:
                flash("The verification code is invalid or has expired.", "danger")
                return render_template("verify_email.html", email=email)
            if user.email_verified:
                flash("Your email is already verified. You can sign in.", "info")
                return redirect(url_for("login", email=user.email))

            now = utc_now()
            if (
                not user.email_verification_code_hash
                or not user.email_verification_expires_at
                or user.email_verification_expires_at <= now
            ):
                clear_email_otp(user, clear_sent_at=False)
                db.session.commit()
                flash(
                    "Your verification code has expired. Request a new code and try again.",
                    "warning",
                )
                return render_template("verify_email.html", email=email)

            max_attempts = max(1, int(app.config["EMAIL_OTP_MAX_ATTEMPTS"]))
            if user.email_verification_attempts >= max_attempts:
                flash(
                    "Too many incorrect attempts. Request a new verification code.",
                    "danger",
                )
                return render_template("verify_email.html", email=email)

            user.email_verification_attempts += 1
            valid_code = (
                len(code) == 6
                and code.isascii()
                and code.isdigit()
                and verify_email_otp(
                    app.config["SECRET_KEY"],
                    user.id,
                    user.email,
                    code,
                    user.email_verification_code_hash,
                )
            )
            if not valid_code:
                if user.email_verification_attempts >= max_attempts:
                    user.email_verification_code_hash = None
                    user.email_verification_expires_at = None
                db.session.commit()
                flash(
                    "The verification code is incorrect. "
                    "Request a new code if you have reached the attempt limit.",
                    "danger",
                )
                return render_template("verify_email.html", email=email)

            user.email_verified = True
            clear_email_otp(user)
            db.session.commit()
            log_activity(user.id, "Verified email address.")
            flash("Your email has been verified! You can now sign in.", "success")
            return redirect(url_for("login", email=user.email))

        return render_template("verify_email.html", email=email)

    @app.route("/resend-verification", methods=["GET", "POST"])
    def resend_verification():
        if get_current_user():
            return redirect(url_for("index"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            if not _is_valid_email(email):
                flash("Please enter a valid email address.", "danger")
                return render_template("resend_verification.html", email=email)

            user = User.query.filter_by(email=email).first()
            if user and user.is_active and not user.email_verified:
                now = utc_now()
                cooldown = max(0, int(app.config["EMAIL_OTP_RESEND_COOLDOWN"]))
                if (
                    user.email_verification_sent_at
                    and now
                    < user.email_verification_sent_at + timedelta(seconds=cooldown)
                ):
                    flash(
                        "A verification code was recently sent. Please check your inbox "
                        "before requesting another.",
                        "info",
                    )
                    return redirect(url_for("verify_email", email=email))
                try:
                    send_email_otp(user)
                except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
                    app.logger.exception("Could not resend verification email.")
                    flash(
                        "The verification code could not be sent right now. "
                        "Please check the email settings or try again later.",
                        "warning",
                    )
                    return redirect(url_for("verify_email", email=email))
                log_activity(user.id, "Requested a verification email resend.")

            flash(
                "If an unverified account exists for that email, a verification code has been sent.",
                "success",
            )
            return redirect(url_for("verify_email", email=email))

        prefill_email = request.args.get("email", "").strip().lower()
        return render_template("resend_verification.html", email=prefill_email)

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if get_current_user():
            return redirect(url_for("index"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            if not _is_valid_email(email):
                flash("Please enter a valid email address.", "danger")
                return render_template("forgot_password.html", email=email)

            user = User.query.filter_by(email=email).first()
            if user and user.is_active:
                token = generate_password_reset_token(
                    app.config["SECRET_KEY"], user.id, user.password_hash
                )
                reset_url = url_for("reset_password", token=token, _external=True)
                try:
                    send_password_reset_email(
                        app.config, user.name, user.email, reset_url
                    )
                except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
                    app.logger.exception("Could not send password reset email.")
                    flash(
                        "The password reset email could not be sent right now. "
                        "Please check the email settings or try again later.",
                        "warning",
                    )
                    return render_template("forgot_password.html", email=email)
                log_activity(user.id, "Requested a password reset email.")

            flash(
                "If an active account exists for that email, a password reset link has been sent. "
                "Please check your inbox.",
                "success",
            )
            return redirect(url_for("login", email=email))

        prefill_email = request.args.get("email", "").strip().lower()
        return render_template("forgot_password.html", email=prefill_email)

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password(token: str):
        if get_current_user():
            return redirect(url_for("index"))

        payload = verify_password_reset_token(
            app.config["SECRET_KEY"],
            token,
            max_age=app.config.get("PASSWORD_RESET_EXPIRATION", 1800),
        )
        user = db.session.get(User, payload["user_id"]) if payload else None
        if (
            not payload
            or not user
            or not user.is_active
            or not password_token_matches_user(payload, user.password_hash)
        ):
            flash(
                "This password reset link is invalid or has expired. Please request a new one.",
                "danger",
            )
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_pw = request.form.get("password", "")
            confirm_pw = request.form.get("confirm_password", "")

            errors = []
            if len(new_pw) < 6:
                errors.append("New password must be at least 6 characters.")
            if new_pw != confirm_pw:
                errors.append("Passwords do not match.")
            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template("reset_password.html", token=token)

            user.set_password(new_pw)
            if not user.email_verified:
                user.email_verified = True
            db.session.commit()
            log_activity(user.id, "Reset account password via email link.")
            flash(
                "Your password has been reset successfully. Please sign in with your new password.",
                "success",
            )
            return redirect(url_for("login", email=user.email))

        return render_template("reset_password.html", token=token)

    @app.route("/logout", methods=["POST", "GET"])
    def logout():
        user = get_current_user()
        if user:
            log_activity(user.id, "Logged out of the platform.")
        session.clear()
        flash("You have been logged out securely.", "info")
        return redirect(url_for("login"))

    # -------------------------------------------------------------------------
    # 2. Student Dashboard
    # -------------------------------------------------------------------------
    @app.route("/student/dashboard")
    @role_required("student")
    def student_dashboard():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        current_subjects = student_subject_query(user.id).all()
        dashboard_summary = dict(summary)
        dashboard_summary["total_subjects"] = len(current_subjects)
        dashboard_summary["total_topics"] = sum(
            1 for subject in current_subjects for topic in subject.topics if topic.is_active
        )
        recent_assessments = (
            Assessment.query.filter_by(user_id=user.id, attempt_status="completed")
            .order_by(Assessment.assessment_date.desc(), Assessment.id.desc())
            .limit(6)
            .all()
        )
        recommendations = get_ordered_recommendations(user.id)[:4]
        pending_tasks = (
            StudyPlan.query.filter(
                StudyPlan.user_id == user.id,
                StudyPlan.completion_status != "Completed",
            )
            .order_by(StudyPlan.study_date.asc())
            .limit(5)
            .all()
        )
        return render_template(
            "student_dashboard.html",
            summary=dashboard_summary,
            recent_assessments=recent_assessments,
            recommendations=recommendations,
            pending_tasks=pending_tasks,
            enrollment=get_active_enrollment(user.id),
        )

    # -------------------------------------------------------------------------
    # 3. Subject Management
    # -------------------------------------------------------------------------
    @app.route("/subjects")
    @login_required
    def subjects_list():
        user = get_current_user()
        search = request.args.get("search", "").strip()
        semester = request.args.get("semester", "").strip()

        query = Subject.query if user.is_admin else student_subject_query(user.id)

        if search:
            like = f"%{search}%"
            query = query.filter(
                db.or_(
                    Subject.subject_name.ilike(like),
                    Subject.subject_code.ilike(like),
                )
            )
        if semester:
            query = query.filter(Subject.semester == semester)

        subjects = query.order_by(Subject.subject_name.asc()).all()
        semesters = sorted({s.semester for s in query.all() if s.semester})

        return render_template(
            "subjects/list.html",
            subjects=subjects,
            search=search,
            selected_semester=semester,
            semesters=semesters,
        )

    @app.route("/subjects/add", methods=["GET", "POST"])
    @login_required
    def subjects_add():
        user = get_current_user()
        students = User.query.filter_by(role="student").order_by(User.name.asc()).all() if user.is_admin else []

        if request.method == "POST":
            subject_name = request.form.get("subject_name", "").strip()
            subject_code = request.form.get("subject_code", "").strip().upper()
            semester = request.form.get("semester", "").strip()
            description = request.form.get("description", "").strip()
            owner_id = user.id
            if user.is_admin and request.form.get("user_id"):
                owner_id = int(request.form.get("user_id"))

            if not subject_name or not subject_code or not semester:
                flash("Subject name, subject code, and semester are required.", "danger")
                return render_template("subjects/add.html", students=students)

            duplicate = Subject.query.filter_by(
                user_id=owner_id, subject_code=subject_code
            ).first()
            if duplicate:
                flash(f"Subject code '{subject_code}' already exists for this student.", "danger")
                return render_template("subjects/add.html", students=students)

            subj = Subject(
                subject_name=subject_name,
                subject_code=subject_code,
                semester=semester,
                description=description,
                user_id=owner_id,
            )
            db.session.add(subj)
            db.session.commit()
            log_activity(user.id, f"Added subject {subject_code} ({subject_name}).")
            flash("Subject added successfully.", "success")
            return redirect(url_for("subjects_list"))

        return render_template("subjects/add.html", students=students)

    @app.route("/subjects/<int:subject_id>")
    @login_required
    def subjects_view(subject_id: int):
        user = get_current_user()
        subject = db.session.get(Subject, subject_id)
        if not subject:
            abort(404)
        if not user.is_admin and not student_can_access_subject(user.id, subject):
            abort(403)

        topics = (
            Topic.query.filter_by(subject_id=subject.id, is_active=True)
            .order_by(Topic.topic_name.asc())
            .all()
        )
        analysis_user_id = (
            user.id if user.role == "student" else subject.user_id
        )
        analyses = {
            a.topic_id: a
            for a in Analysis.query.filter_by(
                user_id=analysis_user_id, subject_id=subject.id
            ).all()
        } if analysis_user_id is not None else {}
        assessments = (
            Assessment.query.filter_by(
                subject_id=subject.id,
                user_id=analysis_user_id,
                attempt_status="completed",
            )
            .order_by(Assessment.assessment_date.desc())
            .all()
        ) if analysis_user_id is not None else []
        subj_avg = (
            round(sum(a.percentage for a in assessments) / len(assessments), 2)
            if assessments
            else None
        )
        return render_template(
            "subjects/view.html",
            subject=subject,
            topics=topics,
            analyses=analyses,
            assessments=assessments,
            subj_avg=subj_avg,
        )

    @app.route("/subjects/<int:subject_id>/edit", methods=["GET", "POST"])
    @login_required
    def subjects_edit(subject_id: int):
        user = get_current_user()
        subject = db.session.get(Subject, subject_id)
        if not subject:
            abort(404)
        if subject.user_id is None and subject.semester_id is not None:
            abort(403)
        if not user.is_admin and subject.user_id != user.id:
            abort(403)

        if request.method == "POST":
            subject_name = request.form.get("subject_name", "").strip()
            subject_code = request.form.get("subject_code", "").strip().upper()
            semester = request.form.get("semester", "").strip()
            description = request.form.get("description", "").strip()

            if not subject_name or not subject_code or not semester:
                flash("Subject name, subject code, and semester are required.", "danger")
                return render_template("subjects/edit.html", subject=subject)

            conflict = Subject.query.filter(
                Subject.user_id == subject.user_id,
                Subject.subject_code == subject_code,
                Subject.id != subject.id,
            ).first()
            if conflict:
                flash(f"Another subject already uses code '{subject_code}'.", "danger")
                return render_template("subjects/edit.html", subject=subject)

            subject.subject_name = subject_name
            subject.subject_code = subject_code
            subject.semester = semester
            subject.description = description
            db.session.commit()
            log_activity(user.id, f"Updated subject {subject.subject_code}.")
            flash("Subject updated successfully.", "success")
            return redirect(url_for("subjects_view", subject_id=subject.id))

        return render_template("subjects/edit.html", subject=subject)

    @app.route("/subjects/<int:subject_id>/delete", methods=["POST"])
    @login_required
    def subjects_delete(subject_id: int):
        user = get_current_user()
        subject = db.session.get(Subject, subject_id)
        if not subject:
            abort(404)
        if subject.user_id is None and subject.semester_id is not None:
            abort(403)
        if not user.is_admin and subject.user_id != user.id:
            abort(403)

        owner_id = subject.user_id
        code = subject.subject_code
        db.session.delete(subject)
        db.session.commit()
        run_user_analysis(owner_id, notify=False)
        sync_recommendations_for_user(owner_id)
        recalculate_study_progress(owner_id)
        log_activity(user.id, f"Deleted subject {code}.")
        flash("Subject and its related records were deleted.", "info")
        return redirect(url_for("subjects_list"))

    # -------------------------------------------------------------------------
    # 4. Topic Management
    # -------------------------------------------------------------------------
    @app.route("/topics")
    @login_required
    def topics_list():
        user = get_current_user()
        subject_filter = request.args.get("subject_id", type=int)
        status_filter = request.args.get("status", "").strip()

        subj_query = (
            Subject.query
            if user.is_admin
            else student_subject_query(user.id)
        )
        subjects = subj_query.order_by(Subject.subject_name.asc()).all()

        topic_query = Topic.query.join(Subject)
        if not user.is_admin:
            topic_query = topic_query.filter(Subject.id.in_([s.id for s in subjects]))
        topic_query = topic_query.filter(Topic.is_active.is_(True))
        if subject_filter:
            topic_query = topic_query.filter(Topic.subject_id == subject_filter)

        topics = topic_query.order_by(Topic.topic_name.asc()).all()

        analysis_map = {}
        if user.role == "student":
            summary_by_topic = {
                item["topic"].id: item
                for item in build_analytics_summary(user.id)["topic_insights"]
            }
            analysis_map = {
                topic.id: summary_by_topic.get(topic.id) for topic in topics
            }
        else:
            for topic in topics:
                row = (
                    Analysis.query.filter_by(
                        user_id=topic.subject.user_id, topic_id=topic.id
                    ).first()
                    if topic.subject.user_id is not None
                    else None
                )
                analysis_map[topic.id] = (
                    {
                        "average_percentage": row.average_percentage,
                        "performance_status": row.performance_status,
                    }
                    if row
                    else None
                )

        if status_filter:
            if status_filter == "Not Assessed":
                topics = [
                    t
                    for t in topics
                    if not analysis_map.get(t.id)
                    or analysis_map[t.id]["performance_status"] == "Not Assessed"
                ]
            else:
                topics = [
                    t
                    for t in topics
                    if analysis_map.get(t.id)
                    and analysis_map[t.id]["performance_status"] == status_filter
                ]

        return render_template(
            "topics/list.html",
            topics=topics,
            subjects=subjects,
            analysis_map=analysis_map,
            selected_subject=subject_filter,
            selected_status=status_filter,
        )

    @app.route("/topics/add", methods=["GET", "POST"])
    @login_required
    def topics_add():
        user = get_current_user()
        subj_query = (
            Subject.query
            if user.is_admin
            else Subject.query.filter_by(user_id=user.id)
        )
        subjects = subj_query.order_by(Subject.subject_name.asc()).all()
        preselect_subject = request.args.get("subject_id", type=int)

        if request.method == "POST":
            subject_id = request.form.get("subject_id", type=int)
            topic_name = request.form.get("topic_name", "").strip()
            description = request.form.get("description", "").strip()

            subject = db.session.get(Subject, subject_id) if subject_id else None
            if not subject or (not user.is_admin and subject.user_id != user.id):
                flash("Please select a valid subject.", "danger")
                return render_template("topics/add.html", subjects=subjects, preselect_subject=preselect_subject)

            if not topic_name:
                flash("Topic name is required.", "danger")
                return render_template("topics/add.html", subjects=subjects, preselect_subject=subject_id)

            topic = Topic(
                topic_name=topic_name,
                description=description,
                subject_id=subject.id,
            )
            db.session.add(topic)
            db.session.commit()
            log_activity(user.id, f"Added topic '{topic_name}' under {subject.subject_code}.")
            flash("Topic added successfully.", "success")
            return redirect(url_for("topics_list"))

        return render_template(
            "topics/add.html", subjects=subjects, preselect_subject=preselect_subject
        )

    @app.route("/topics/<int:topic_id>/edit", methods=["GET", "POST"])
    @login_required
    def topics_edit(topic_id: int):
        user = get_current_user()
        topic = db.session.get(Topic, topic_id)
        if not topic:
            abort(404)
        if topic.subject.user_id is None and topic.subject.semester_id is not None:
            abort(403)
        if not user.is_admin and topic.subject.user_id != user.id:
            abort(403)

        subj_query = (
            Subject.query
            if user.is_admin
            else Subject.query.filter_by(user_id=user.id)
        )
        subjects = subj_query.order_by(Subject.subject_name.asc()).all()

        topic_assessments = (
            Assessment.query.filter_by(topic_id=topic.id, user_id=topic.subject.user_id)
            .order_by(Assessment.assessment_date.desc())
            .all()
        )
        topic_analysis = Analysis.query.filter_by(
            topic_id=topic.id, user_id=topic.subject.user_id
        ).first()

        if request.method == "POST":
            topic_name = request.form.get("topic_name", "").strip()
            description = request.form.get("description", "").strip()
            new_subject_id = request.form.get("subject_id", type=int)

            new_subj = db.session.get(Subject, new_subject_id) if new_subject_id else None
            if not new_subj or (not user.is_admin and new_subj.user_id != user.id):
                flash("Invalid subject selected.", "danger")
                return render_template(
                    "topics/edit.html",
                    topic=topic,
                    subjects=subjects,
                    topic_assessments=topic_assessments,
                    topic_analysis=topic_analysis,
                )

            if not topic_name:
                flash("Topic name is required.", "danger")
                return render_template(
                    "topics/edit.html",
                    topic=topic,
                    subjects=subjects,
                    topic_assessments=topic_assessments,
                    topic_analysis=topic_analysis,
                )

            if new_subj.id != topic.subject_id and (
                topic.assessments
                or topic.analyses
                or topic.recommendations
                or topic.study_plans
                or topic.study_progress
                or topic.questions
            ):
                flash(
                    "A topic with assessment or study history cannot be moved to another subject.",
                    "danger",
                )
                return render_template(
                    "topics/edit.html",
                    topic=topic,
                    subjects=subjects,
                    topic_assessments=topic_assessments,
                    topic_analysis=topic_analysis,
                )

            topic.topic_name = topic_name
            topic.description = description
            topic.subject_id = new_subj.id
            db.session.commit()
            run_user_analysis(new_subj.user_id or user.id, notify=False)
            log_activity(user.id, f"Updated topic '{topic.topic_name}'.")
            flash("Topic updated successfully.", "success")
            return redirect(url_for("topics_list"))

        return render_template(
            "topics/edit.html",
            topic=topic,
            subjects=subjects,
            topic_assessments=topic_assessments,
            topic_analysis=topic_analysis,
        )

    @app.route("/topics/<int:topic_id>/delete", methods=["POST"])
    @login_required
    def topics_delete(topic_id: int):
        user = get_current_user()
        topic = db.session.get(Topic, topic_id)
        if not topic:
            abort(404)
        if topic.subject.user_id is None and topic.subject.semester_id is not None:
            abort(403)
        if not user.is_admin and topic.subject.user_id != user.id:
            abort(403)

        owner_id = topic.subject.user_id
        name = topic.topic_name
        db.session.delete(topic)
        db.session.commit()
        run_user_analysis(owner_id, notify=False)
        sync_recommendations_for_user(owner_id)
        recalculate_study_progress(owner_id)
        log_activity(user.id, f"Deleted topic '{name}'.")
        flash("Topic deleted successfully.", "info")
        return redirect(url_for("topics_list"))

    @app.route("/api/subjects/<int:subject_id>/topics")
    @login_required
    def api_topics_by_subject(subject_id: int):
        user = get_current_user()
        subject = db.session.get(Subject, subject_id)
        if not subject:
            return jsonify({"topics": []}), 404
        if not user.is_admin and not student_can_access_subject(user.id, subject):
            return jsonify({"error": "Forbidden"}), 403
        topics = (
            Topic.query.filter_by(subject_id=subject.id, is_active=True)
            .order_by(Topic.topic_name.asc())
            .all()
        )
        return jsonify(
            {
                "topics": [
                    {
                        "id": topic.id,
                        "name": topic.topic_name,
                        "unit": topic.unit.unit_name if topic.unit else "",
                        "subtopics": [
                            subtopic.subtopic_name
                            for subtopic in topic.subtopics
                            if subtopic.is_active
                        ],
                    }
                    for topic in topics
                ]
            }
        )

    # -------------------------------------------------------------------------
    # 5. Assessment Management
    # -------------------------------------------------------------------------
    def _validate_assessment_form(form_data, user: User):
        assessment_name = form_data.get("assessment_name", "").strip()
        subject_id = form_data.get("subject_id", type=int)
        topic_id = form_data.get("topic_id", type=int)
        marks_raw = form_data.get("marks_obtained", "").strip()
        total_raw = form_data.get("total_marks", "").strip()
        date_raw = form_data.get("assessment_date", "").strip()
        remarks = form_data.get("remarks", "").strip()

        errors = []
        if not assessment_name:
            errors.append("Assessment name is required.")

        subject = db.session.get(Subject, subject_id) if subject_id else None
        topic = db.session.get(Topic, topic_id) if topic_id else None

        if not subject or (
            not subject.is_active
            or (
            not user.is_admin and not student_can_access_subject(user.id, subject)
            )
        ):
            errors.append("Please select a valid subject.")
        if (
            not topic
            or not topic.is_active
            or not subject
            or topic.subject_id != subject.id
        ):
            errors.append("Please select a valid topic belonging to the chosen subject.")

        marks_val = None
        total_val = None
        try:
            marks_val = float(marks_raw)
            total_val = float(total_raw)
            if total_val <= 0:
                errors.append("Maximum marks must be greater than zero.")
            elif marks_val < 0:
                errors.append("Marks obtained cannot be negative.")
            elif marks_val > total_val:
                errors.append("Marks obtained cannot exceed maximum marks.")
        except ValueError:
            errors.append("Marks obtained and maximum marks must be valid numbers.")

        parsed_date = None
        try:
            parsed_date = datetime.strptime(date_raw, "%Y-%m-%d").date()
        except ValueError:
            errors.append("Please provide a valid assessment date (YYYY-MM-DD).")

        return {
            "errors": errors,
            "assessment_name": assessment_name,
            "subject": subject,
            "topic": topic,
            "marks_obtained": marks_val,
            "total_marks": total_val,
            "assessment_date": parsed_date,
            "remarks": remarks,
        }

    @app.route("/assessments")
    @login_required
    def assessments_list():
        user = get_current_user()
        subject_filter = request.args.get("subject_id", type=int)
        search = request.args.get("search", "").strip()

        subj_query = (
            Subject.query.filter(Subject.user_id.isnot(None))
            if user.is_admin
            else student_subject_query(user.id)
        )
        subjects = subj_query.order_by(Subject.subject_name.asc()).all()

        query = Assessment.query.filter_by(attempt_status="completed")
        if not user.is_admin:
            query = query.filter_by(user_id=user.id)
        if subject_filter:
            query = query.filter_by(subject_id=subject_filter)
        if search:
            query = query.filter(Assessment.assessment_name.ilike(f"%{search}%"))

        assessments = query.order_by(
            Assessment.assessment_date.desc(), Assessment.id.desc()
        ).all()
        if not user.is_admin:
            assessments = [
                item
                for item in assessments
                if student_can_access_subject(user.id, item.subject)
            ]
        return render_template(
            "assessments/list.html",
            assessments=assessments,
            subjects=subjects,
            selected_subject=subject_filter,
            search=search,
        )

    @app.route("/assessments/add", methods=["GET", "POST"])
    @login_required
    def assessments_add():
        user = get_current_user()
        subj_query = (
            Subject.query.filter(Subject.user_id.isnot(None))
            if user.is_admin
            else student_subject_query(user.id)
        )
        subjects = subj_query.order_by(Subject.subject_name.asc()).all()
        topics_query = Topic.query.join(Subject)
        if not user.is_admin:
            topics_query = topics_query.filter(
                Subject.id.in_([subject.id for subject in subjects])
            )
        else:
            topics_query = topics_query.filter(Subject.user_id.isnot(None))
        topics_query = topics_query.filter(Topic.is_active.is_(True))
        topics = topics_query.order_by(Topic.topic_name.asc()).all()

        if request.method == "POST":
            parsed = _validate_assessment_form(request.form, user)
            if parsed["errors"]:
                for err in parsed["errors"]:
                    flash(err, "danger")
                return render_template(
                    "assessments/add.html",
                    subjects=subjects,
                    topics=topics,
                    today=date.today().isoformat(),
                )

            pct = Assessment.compute_percentage(
                parsed["marks_obtained"], parsed["total_marks"]
            )
            owner_id = parsed["subject"].user_id or user.id
            assessment = Assessment(
                assessment_name=parsed["assessment_name"],
                subject_id=parsed["subject"].id,
                topic_id=parsed["topic"].id,
                user_id=owner_id,
                marks_obtained=parsed["marks_obtained"],
                total_marks=parsed["total_marks"],
                percentage=pct,
                assessment_date=parsed["assessment_date"],
                remarks=parsed["remarks"],
            )
            db.session.add(assessment)
            db.session.commit()

            run_user_analysis(owner_id, notify=True)
            sync_recommendations_for_user(owner_id)
            log_activity(
                user.id,
                f"Recorded assessment '{assessment.assessment_name}' ({pct}%).",
            )
            flash(
                f"Assessment saved ({pct}%). Weakness analysis updated automatically.",
                "success",
            )
            return redirect(url_for("assessments_list"))

        return render_template(
            "assessments/add.html",
            subjects=subjects,
            topics=topics,
            today=date.today().isoformat(),
        )

    @app.route("/assessments/<int:assessment_id>/edit", methods=["GET", "POST"])
    @login_required
    def assessments_edit(assessment_id: int):
        user = get_current_user()
        assessment = db.session.get(Assessment, assessment_id)
        if not assessment:
            abort(404)
        if assessment.assessment_type != "manual":
            abort(403)
        if not user.is_admin and assessment.user_id != user.id:
            abort(403)

        subjects_query = Subject.query.filter(
            db.or_(
                Subject.user_id == assessment.user_id,
                db.and_(
                    Subject.user_id.is_(None),
                    Subject.semester_id.in_(
                        db.session.query(StudentEnrollment.semester_id).filter_by(
                            user_id=assessment.user_id,
                            enrollment_status="active",
                        )
                    ),
                ),
            )
        )
        subjects = subjects_query.order_by(Subject.subject_name.asc()).all()
        topics = (
            Topic.query.join(Subject)
            .filter(Subject.id.in_([subject.id for subject in subjects]))
            .filter(Topic.is_active.is_(True))
            .order_by(Topic.topic_name.asc())
            .all()
        )

        if request.method == "POST":
            parsed = _validate_assessment_form(request.form, user)
            if parsed["errors"]:
                for err in parsed["errors"]:
                    flash(err, "danger")
                return render_template(
                    "assessments/edit.html",
                    assessment=assessment,
                    subjects=subjects,
                    topics=topics,
                )

            pct = Assessment.compute_percentage(
                parsed["marks_obtained"], parsed["total_marks"]
            )
            assessment.assessment_name = parsed["assessment_name"]
            assessment.subject_id = parsed["subject"].id
            assessment.topic_id = parsed["topic"].id
            assessment.marks_obtained = parsed["marks_obtained"]
            assessment.total_marks = parsed["total_marks"]
            assessment.percentage = pct
            assessment.assessment_date = parsed["assessment_date"]
            assessment.remarks = parsed["remarks"]
            db.session.commit()

            run_user_analysis(assessment.user_id, notify=True)
            sync_recommendations_for_user(assessment.user_id)
            log_activity(
                user.id,
                f"Updated assessment '{assessment.assessment_name}' ({pct}%).",
            )
            flash("Assessment updated and performance analysis refreshed.", "success")
            return redirect(url_for("assessments_list"))

        return render_template(
            "assessments/edit.html",
            assessment=assessment,
            subjects=subjects,
            topics=topics,
        )

    @app.route("/assessments/<int:assessment_id>/delete", methods=["POST"])
    @login_required
    def assessments_delete(assessment_id: int):
        user = get_current_user()
        assessment = db.session.get(Assessment, assessment_id)
        if not assessment:
            abort(404)
        if assessment.assessment_type != "manual":
            abort(403)
        if not user.is_admin and assessment.user_id != user.id:
            abort(403)

        owner_id = assessment.user_id
        name = assessment.assessment_name
        db.session.delete(assessment)
        db.session.commit()
        run_user_analysis(owner_id, notify=False)
        sync_recommendations_for_user(owner_id)
        log_activity(user.id, f"Deleted assessment '{name}'.")
        flash("Assessment deleted and analysis recalculated.", "info")
        return redirect(url_for("assessments_list"))

    @app.route("/assessments/history")
    @login_required
    def assessments_history():
        user = get_current_user()
        query = Assessment.query.filter_by(attempt_status="completed")
        if not user.is_admin:
            query = query.filter_by(user_id=user.id)
        assessments = query.order_by(
            Assessment.assessment_date.desc(), Assessment.id.desc()
        ).all()
        if not user.is_admin:
            assessments = [
                item
                for item in assessments
                if student_can_access_subject(user.id, item.subject)
            ]
        return render_template("assessments/history.html", assessments=assessments)

    # -------------------------------------------------------------------------
    # 6 & 8. AI Weakness Detection & Performance Analytics
    # -------------------------------------------------------------------------
    @app.route("/analysis")
    @role_required("student")
    def analysis_overview():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        return render_template("analysis/overview.html", summary=summary)

    @app.route("/analysis/run", methods=["POST"])
    @role_required("student")
    def analysis_run():
        user = get_current_user()
        run_user_analysis(user.id, notify=True)
        sync_recommendations_for_user(user.id)
        log_activity(user.id, "Ran AI weakness detection analysis.")
        flash("AI weakness analysis and recommendations updated.", "success")
        return redirect(url_for("analysis_overview"))

    @app.route("/analysis/subjects")
    @role_required("student")
    def analysis_subjects():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        return render_template("analysis/subject_analysis.html", summary=summary)

    @app.route("/analysis/topics")
    @role_required("student")
    def analysis_topics():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        return render_template("analysis/topic_analysis.html", summary=summary)

    @app.route("/analysis/weakness-report")
    @role_required("student")
    def analysis_weakness_report():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        recommendations = get_ordered_recommendations(user.id)
        return render_template(
            "analysis/weakness_report.html",
            summary=summary,
            recommendations=recommendations,
        )

    # -------------------------------------------------------------------------
    # 7. AI Study Recommendations
    # -------------------------------------------------------------------------
    @app.route("/recommendations")
    @role_required("student")
    def recommendations_list():
        user = get_current_user()
        recommendations = get_ordered_recommendations(user.id)
        return render_template(
            "recommendations/list.html", recommendations=recommendations
        )

    @app.route("/recommendations/<int:rec_id>")
    @role_required("student")
    def recommendations_view(rec_id: int):
        user = get_current_user()
        rec = db.session.get(Recommendation, rec_id)
        if not rec:
            abort(404)
        if rec.user_id != user.id:
            abort(403)
        guide = get_recommendation_study_guide(rec)
        return render_template(
            "recommendations/view.html", recommendation=rec, guide=guide
        )

    @app.route("/recommendations/<int:rec_id>/status", methods=["POST"])
    @role_required("student")
    def recommendations_update_status(rec_id: int):
        user = get_current_user()
        rec = db.session.get(Recommendation, rec_id)
        if not rec:
            abort(404)
        if rec.user_id != user.id:
            abort(403)

        new_status = request.form.get("status", "").strip()
        if new_status in {"Pending", "In Progress", "Completed"}:
            rec.status = new_status
            db.session.commit()
            log_activity(user.id, f"Marked recommendation #{rec.id} as {new_status}.")
            flash(f"Recommendation marked as {new_status}.", "success")
        return redirect(request.referrer or url_for("recommendations_list"))

    # -------------------------------------------------------------------------
    # 9 & 11. Smart Study Planner & Progress Tracking
    # -------------------------------------------------------------------------
    @app.route("/study-planner")
    @role_required("student")
    def study_planner():
        user = get_current_user()
        status_filter = request.args.get("status", "").strip()
        query = StudyPlan.query.filter_by(user_id=user.id)
        if status_filter:
            query = query.filter_by(completion_status=status_filter)
        plans = query.order_by(StudyPlan.study_date.asc(), StudyPlan.id.asc()).all()

        progress_items = (
            StudyProgress.query.filter_by(user_id=user.id)
            .order_by(StudyProgress.progress_percentage.desc())
            .all()
        )
        total_plans = StudyPlan.query.filter_by(user_id=user.id).count()
        completed_plans = StudyPlan.query.filter_by(
            user_id=user.id, completion_status="Completed"
        ).count()

        return render_template(
            "study_planner/planner.html",
            plans=plans,
            progress_items=progress_items,
            total_plans=total_plans,
            completed_plans=completed_plans,
            selected_status=status_filter,
        )

    @app.route("/study-planner/add", methods=["GET", "POST"])
    @role_required("student")
    def study_planner_add():
        user = get_current_user()
        topics = (
            Topic.query.join(Subject)
            .filter(
                Subject.id.in_(
                    [subject.id for subject in student_subject_query(user.id).all()]
                ),
                Topic.is_active.is_(True),
            )
            .order_by(Topic.topic_name.asc())
            .all()
        )
        if request.method == "POST":
            topic_id = request.form.get("topic_id", type=int)
            date_raw = request.form.get("study_date", "").strip()
            duration = request.form.get("duration", type=int)
            task_description = request.form.get("task_description", "").strip()

            topic = db.session.get(Topic, topic_id) if topic_id else None
            if (
                topic
                and (
                    not topic.is_active
                    or not student_can_access_subject(user.id, topic.subject)
                )
            ):
                topic = None
            errors = []
            if not topic:
                errors.append("Please select a valid topic.")
            try:
                parsed_date = datetime.strptime(date_raw, "%Y-%m-%d").date()
            except ValueError:
                parsed_date = None
                errors.append("Please provide a valid study date.")
            if not duration or duration <= 0:
                errors.append("Duration must be greater than zero minutes.")
            if not task_description:
                errors.append("Task description is required.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template(
                    "study_planner/add_task.html",
                    topics=topics,
                    today=date.today().isoformat(),
                )

            plan = StudyPlan(
                user_id=user.id,
                topic_id=topic.id,
                study_date=parsed_date,
                duration=duration,
                task_description=task_description,
                completion_status="Pending",
            )
            db.session.add(plan)
            db.session.commit()
            recalculate_study_progress(user.id, topic.id)
            log_activity(user.id, f"Scheduled study task for '{topic.topic_name}'.")
            flash("Study task added to your planner.", "success")
            return redirect(url_for("study_planner"))

        return render_template(
            "study_planner/add_task.html",
            topics=topics,
            today=date.today().isoformat(),
        )

    @app.route("/study-planner/generate", methods=["POST"])
    @role_required("student")
    def study_planner_generate():
        user = get_current_user()
        days = request.form.get("days", 7, type=int)
        daily_minutes = request.form.get("daily_minutes", 90, type=int)
        created = generate_smart_plan(
            user.id, start_date=date.today(), days=days, daily_minutes=daily_minutes
        )
        if created:
            log_activity(user.id, f"Generated {len(created)} smart study sessions.")
            flash(
                f"Generated {len(created)} personalized study sessions prioritizing weak topics!",
                "success",
            )
        else:
            flash(
                "No new sessions generated. Add topics or clear overlapping dates first.",
                "info",
            )
        return redirect(url_for("study_planner"))

    @app.route("/study-planner/<int:plan_id>/status", methods=["POST"])
    @role_required("student")
    def study_planner_status(plan_id: int):
        user = get_current_user()
        plan = db.session.get(StudyPlan, plan_id)
        if not plan:
            abort(404)
        if plan.user_id != user.id:
            abort(403)

        new_status = request.form.get("completion_status", "").strip()
        if new_status in {"Pending", "In Progress", "Completed"}:
            plan.completion_status = new_status
            db.session.commit()
            recalculate_study_progress(user.id, plan.topic_id)
            log_activity(user.id, f"Updated study task #{plan.id} to {new_status}.")
            flash(f"Study task updated to {new_status}.", "success")
        return redirect(url_for("study_planner"))

    @app.route("/study-planner/<int:plan_id>/delete", methods=["POST"])
    @role_required("student")
    def study_planner_delete(plan_id: int):
        user = get_current_user()
        plan = db.session.get(StudyPlan, plan_id)
        if not plan:
            abort(404)
        if plan.user_id != user.id:
            abort(403)
        tid = plan.topic_id
        db.session.delete(plan)
        db.session.commit()
        recalculate_study_progress(user.id, tid)
        flash("Study task removed.", "info")
        return redirect(url_for("study_planner"))

    @app.route("/study-planner/progress")
    @role_required("student")
    def study_progress():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        progress_items = (
            StudyProgress.query.filter_by(user_id=user.id)
            .order_by(StudyProgress.last_updated.desc())
            .all()
        )
        return render_template(
            "study_planner/progress.html",
            summary=summary,
            progress_items=progress_items,
        )

    # -------------------------------------------------------------------------
    # 10. AI Study Assistant
    # -------------------------------------------------------------------------
    @app.route("/assistant", methods=["GET", "POST"])
    @role_required("student")
    def ai_assistant():
        user = get_current_user()
        subjects = student_subject_query(user.id).all()
        topics = (
            Topic.query.filter(
                Topic.subject_id.in_([subject.id for subject in subjects]),
                Topic.is_active.is_(True),
            )
            .order_by(Topic.topic_name.asc())
            .all()
        )
        weak_analyses = [
            {
                "topic_id": item["topic"].id,
                "topic": item["topic"],
                "average_percentage": item["average_percentage"],
            }
            for item in build_analytics_summary(user.id)["weak_topics"]
        ]

        result = None
        selected_topic_id = request.args.get("topic_id", type=int)
        question = ""
        mode = "qa"

        if request.method == "POST":
            question = request.form.get("question", "").strip()
            mode = request.form.get("mode", "qa").strip()
            selected_topic_id = request.form.get("topic_id", type=int)
            result = answer_student_question(
                user_id=user.id,
                question=question,
                mode=mode,
                topic_id=selected_topic_id,
            )
            log_activity(user.id, f"Consulted AI Study Assistant ({mode}).")

        return render_template(
            "assistant/chat.html",
            topics=topics,
            weak_analyses=weak_analyses,
            result=result,
            selected_topic_id=selected_topic_id,
            question=question,
            mode=mode,
        )

    # -------------------------------------------------------------------------
    # 12. Reports & Exports
    # -------------------------------------------------------------------------
    @app.route("/reports")
    @role_required("student")
    def reports_index():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        return render_template("reports/index.html", summary=summary)

    @app.route("/reports/performance")
    @role_required("student")
    def reports_performance():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        recommendations = get_ordered_recommendations(user.id)
        return render_template(
            "reports/performance_report.html",
            summary=summary,
            recommendations=recommendations,
            generated_on=datetime.now().strftime("%Y-%m-%d %H:%M"),
        )

    @app.route("/reports/export/pdf")
    @role_required("student")
    def reports_export_pdf():
        user = get_current_user()
        summary = build_analytics_summary(user.id)
        recommendations = get_ordered_recommendations(user.id)
        pdf_buffer = generate_performance_pdf(user, summary, recommendations)
        log_activity(user.id, "Exported academic performance report as PDF.")
        return send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"study_weakness_report_{user.id}.pdf",
        )

    @app.route("/reports/export/csv")
    @role_required("student")
    def reports_export_csv():
        user = get_current_user()
        assessments = (
            Assessment.query.filter_by(user_id=user.id)
            .order_by(Assessment.assessment_date.desc())
            .all()
        )
        csv_data = generate_assessments_csv(assessments)
        log_activity(user.id, "Exported assessment history as CSV.")
        return Response(
            csv_data,
            mimetype="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=assessments_{user.id}.csv"
            },
        )

    # -------------------------------------------------------------------------
    # 13. Notifications & Reminders
    # -------------------------------------------------------------------------
    @app.route("/notifications")
    @login_required
    def notifications_list():
        user = get_current_user()
        notifications = (
            Notification.query.filter_by(user_id=user.id)
            .order_by(Notification.created_at.desc())
            .all()
        )
        return render_template(
            "notifications/list.html", notifications=notifications
        )

    @app.route("/notifications/<int:notif_id>/read", methods=["POST"])
    @login_required
    def notifications_mark_read(notif_id: int):
        user = get_current_user()
        notif = db.session.get(Notification, notif_id)
        if not notif:
            abort(404)
        if notif.user_id != user.id:
            abort(403)
        notif.is_read = True
        db.session.commit()
        return redirect(url_for("notifications_list"))

    @app.route("/notifications/read-all", methods=["POST"])
    @login_required
    def notifications_read_all():
        user = get_current_user()
        Notification.query.filter_by(user_id=user.id, is_read=False).update(
            {"is_read": True}
        )
        db.session.commit()
        flash("All notifications marked as read.", "success")
        return redirect(url_for("notifications_list"))

    # -------------------------------------------------------------------------
    # 14. Admin Management
    # -------------------------------------------------------------------------
    @app.route("/admin/dashboard")
    @role_required("admin")
    def admin_dashboard():
        search = request.args.get("search", "").strip()
        status_filter = request.args.get("status", "").strip()

        student_query = User.query.filter_by(role="student")
        if search:
            like = f"%{search}%"
            student_query = student_query.filter(
                db.or_(User.name.ilike(like), User.email.ilike(like))
            )
        if status_filter:
            student_query = student_query.filter_by(status=status_filter)

        students = student_query.order_by(User.created_at.desc()).all()

        student_summaries = []
        for s in students:
            student_summary = build_analytics_summary(s.id)
            avg_pct = (
                student_summary["overall_average"]
                if student_summary["total_assessments"]
                else None
            )
            student_summaries.append(
                {
                    "user": s,
                    "subject_count": student_summary["total_subjects"],
                    "assessment_count": student_summary["total_assessments"],
                    "average_percentage": avg_pct,
                    "weak_count": student_summary["weak_count"],
                }
            )

        stats = {
            "total_students": User.query.filter_by(role="student").count(),
            "active_students": User.query.filter_by(
                role="student", status="active"
            ).count(),
            "total_subjects": Subject.query.count(),
            "total_topics": Topic.query.count(),
            "total_assessments": Assessment.query.filter_by(
                attempt_status="completed"
            ).count(),
            "weak_topics_system": Analysis.query.filter_by(
                performance_status="Weak"
            ).count(),
        }
        recent_logs = (
            ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(12).all()
        )
        return render_template(
            "admin_dashboard.html",
            stats=stats,
            student_summaries=student_summaries,
            recent_logs=recent_logs,
            search=search,
            selected_status=status_filter,
        )

    @app.route("/admin/students/<int:user_id>/toggle-status", methods=["POST"])
    @role_required("admin")
    def admin_toggle_student_status(user_id: int):
        admin_user = get_current_user()
        student = db.session.get(User, user_id)
        if not student or student.role != "student":
            abort(404)
        student.status = "inactive" if student.status == "active" else "active"
        db.session.commit()
        log_activity(
            admin_user.id,
            f"Changed status of {student.email} to {student.status}.",
        )
        flash(f"{student.name}'s account is now {student.status}.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/students/<int:user_id>/summary")
    @role_required("admin")
    def admin_student_summary(user_id: int):
        student = db.session.get(User, user_id)
        if not student or student.role != "student":
            abort(404)
        summary = build_analytics_summary(student.id)
        return render_template(
            "analysis/weakness_report.html",
            summary=summary,
            recommendations=get_ordered_recommendations(student.id),
            inspected_student=student,
        )

    # -------------------------------------------------------------------------
    # 15. Profile Settings
    # -------------------------------------------------------------------------
    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        user = get_current_user()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            contact_info = request.form.get("contact_info", "").strip()
            academic_info = _resolve_academic_info(request.form)

            if len(name) < 2:
                flash("Please provide a valid name.", "danger")
                return render_template("profile/profile.html")

            if not _is_valid_email(email):
                flash("Please enter a valid email address.", "danger")
                return render_template("profile/profile.html")

            conflict = User.query.filter(
                User.email == email, User.id != user.id
            ).first()
            if conflict:
                flash("Another user already uses that email address.", "danger")
                return render_template("profile/profile.html")

            email_changed = email != user.email
            user.name = name
            user.email = email
            user.contact_info = contact_info
            user.academic_info = academic_info
            if email_changed:
                user.email_verified = False
                clear_email_otp(user)
            db.session.commit()
            log_activity(user.id, "Updated profile details.")
            if email_changed:
                session.clear()
                try:
                    send_email_otp(user)
                except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
                    app.logger.exception(
                        "Could not send verification email after profile update."
                    )
                    flash(
                        "Your email address was updated, but the verification code could not be sent. "
                        "Please request another code before signing in.",
                        "warning",
                    )
                else:
                    flash(
                        "Your email address was updated. Verify it before signing in.",
                        "success",
                    )
                return redirect(url_for("verify_email", email=user.email))
            flash("Profile settings updated successfully.", "success")
            return redirect(url_for("profile"))

        return render_template("profile/profile.html")

    @app.route("/profile/change-password", methods=["GET", "POST"])
    @login_required
    def change_password():
        user = get_current_user()
        if request.method == "POST":
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")

            if not user.check_password(current_pw):
                flash("Current password is incorrect.", "danger")
                return render_template("profile/change_password.html")
            if len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
                return render_template("profile/change_password.html")
            if new_pw != confirm_pw:
                flash("New passwords do not match.", "danger")
                return render_template("profile/change_password.html")

            user.set_password(new_pw)
            db.session.commit()
            log_activity(user.id, "Changed account password.")
            flash("Password updated successfully.", "success")
            return redirect(url_for("profile"))

        return render_template("profile/change_password.html")

    # Schema changes are applied explicitly through Flask-Migrate.
    with app.app_context():
        if app.config.get("TESTING") and app.config.get("AUTO_CREATE_SCHEMA"):
            db.create_all()
        existing_tables = set(inspect(db.engine).get_table_names())
        if (
            not app.config.get("TESTING")
            and app.config.get("AUTO_SEED_DEMO_DATA")
            and "users" in existing_tables
        ):
            seed_demo_data()

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5000, debug=True)
