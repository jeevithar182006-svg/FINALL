"""SQLAlchemy database models for AI Study Weakness Analyser."""

from datetime import date, datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Index, event, func, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import deferred
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    if dbapi_connection.__class__.__module__ == "sqlite3":
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def utc_now():
    """Return current UTC timestamp without tzinfo for consistent SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    """Application user supporting Admin and Student roles."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")
    contact_info = db.Column(db.String(120), nullable=True, default="")
    academic_info = db.Column(db.String(200), nullable=True, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    status = db.Column(db.String(20), nullable=False, default="active")
    email_verified = db.Column(db.Boolean, nullable=False, default=True)
    email_verification_code_hash = db.Column(db.String(64), nullable=True)
    email_verification_expires_at = db.Column(db.DateTime, nullable=True)
    email_verification_attempts = db.Column(db.Integer, nullable=False, default=0)
    email_verification_sent_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    subjects = db.relationship(
        "Subject", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    assessments = db.relationship(
        "Assessment", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    analyses = db.relationship(
        "Analysis", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    recommendations = db.relationship(
        "Recommendation", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    study_plans = db.relationship(
        "StudyPlan", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    study_progress = db.relationship(
        "StudyProgress", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    notifications = db.relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    activity_logs = db.relationship(
        "ActivityLog", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    enrollments = db.relationship(
        "StudentEnrollment",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy=True,
    )

    def set_password(self, password: str) -> None:
        """Hash and store a plaintext password securely."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Verify a plaintext password against the stored hash."""
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        """Return True if the user holds the admin role."""
        return self.role == "admin"

    @property
    def is_active(self) -> bool:
        """Return True if the account status is active."""
        return self.status == "active"

    def __repr__(self) -> str:
        return f"<User {self.email} ({self.role})>"


class Course(db.Model):
    """Top-level academic program, such as B.E. or B.Tech."""

    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    course_code = db.Column(db.String(40), nullable=False, unique=True, index=True)
    course_name = db.Column(db.String(120), nullable=False)
    course_category = db.Column(
        db.String(20), nullable=False, default="Other", server_default="Other"
    )
    description = db.Column(db.Text, nullable=True, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint(
            "course_category IN ('Undergraduate', 'Postgraduate', 'Diploma', 'Other')",
            name="ck_course_category",
        ),
        Index(
            "uq_course_name_normalized",
            func.lower(func.trim(course_name)),
            unique=True,
        ),
    )

    branches = db.relationship("Branch", back_populates="course", lazy=True)


class Branch(db.Model):
    """A branch offered under a course."""

    __tablename__ = "branches"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(
        db.Integer, db.ForeignKey("courses.id"), nullable=False, index=True
    )
    branch_code = db.Column(db.String(40), nullable=False)
    branch_name = db.Column(db.String(120), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.UniqueConstraint("course_id", "branch_code", name="uq_branch_course_code"),
        db.UniqueConstraint("id", "course_id", name="uq_branch_id_course"),
    )

    course = db.relationship("Course", back_populates="branches")
    semesters = db.relationship("Semester", back_populates="branch", lazy=True)


class University(db.Model):
    """University that publishes one or more syllabus schemes."""

    __tablename__ = "universities"

    id = db.Column(db.Integer, primary_key=True)
    university_code = db.Column(db.String(40), nullable=False, unique=True, index=True)
    university_name = db.Column(db.String(160), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        Index(
            "uq_university_name_normalized",
            func.lower(func.trim(university_name)),
            unique=True,
        ),
    )

    schemes = db.relationship("Scheme", back_populates="university", lazy=True)


class Scheme(db.Model):
    """A versioned syllabus scheme shared across compatible branches."""

    __tablename__ = "schemes"

    id = db.Column(db.Integer, primary_key=True)
    scheme_code = db.Column(db.String(40), nullable=False)
    scheme_name = db.Column(db.String(120), nullable=False)
    university_id = db.Column(
        db.Integer, db.ForeignKey("universities.id"), nullable=True, index=True
    )
    effective_from = db.Column(db.Date, nullable=True)
    effective_to = db.Column(db.Date, nullable=True)
    source_reference = db.Column(db.String(500), nullable=True)
    source_title = db.Column(db.String(250), nullable=True)
    academic_year = db.Column(db.String(20), nullable=True)
    curriculum_status = db.Column(
        db.String(24), nullable=False, default="not_available",
        server_default="not_available",
    )
    term_structure = db.Column(
        db.String(20), nullable=False, default="semester", server_default="semester"
    )
    terms_per_year = db.Column(
        db.Integer, nullable=False, default=2, server_default="2"
    )
    total_terms = db.Column(db.Integer, nullable=False, default=8, server_default="8")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="ck_scheme_effective_date_range",
        ),
        db.CheckConstraint(
            "term_structure IN ('semester', 'annual', 'custom')",
            name="ck_scheme_term_structure",
        ),
        db.CheckConstraint(
            "curriculum_status IN ('complete', 'partially_available', 'not_available')",
            name="ck_scheme_curriculum_status",
        ),
        db.CheckConstraint("terms_per_year > 0", name="ck_scheme_terms_per_year"),
        db.CheckConstraint("total_terms > 0", name="ck_scheme_total_terms"),
        Index(
            "uq_scheme_university_code",
            "university_id",
            "scheme_code",
            unique=True,
        ),
        db.UniqueConstraint("id", "university_id", name="uq_scheme_id_university"),
    )

    university = db.relationship("University", back_populates="schemes")
    semesters = db.relationship("Semester", back_populates="scheme", lazy=True)


class Semester(db.Model):
    """A semester in one branch and syllabus scheme."""

    __tablename__ = "semesters"

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id"), nullable=False, index=True
    )
    scheme_id = db.Column(
        db.Integer, db.ForeignKey("schemes.id"), nullable=False, index=True
    )
    semester_number = db.Column(db.Integer, nullable=False)
    term_name = db.Column(db.String(80), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint(
            "semester_number > 0", name="ck_semester_number_positive"
        ),
        db.UniqueConstraint(
            "branch_id",
            "scheme_id",
            "semester_number",
            name="uq_semester_branch_scheme_number",
        ),
        db.UniqueConstraint(
            "id", "branch_id", "scheme_id", name="uq_semester_id_branch_scheme"
        ),
    )

    branch = db.relationship("Branch", back_populates="semesters")
    scheme = db.relationship("Scheme", back_populates="semesters")
    subjects = db.relationship(
        "Subject", back_populates="curriculum_semester", lazy=True
    )
    enrollments = db.relationship(
        "StudentEnrollment",
        back_populates="semester",
        foreign_keys="StudentEnrollment.semester_id",
        lazy=True,
    )


class Subject(db.Model):
    """Academic subject, either legacy student-owned or shared in a curriculum."""

    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    subject_name = db.Column(db.String(120), nullable=False)
    subject_code = db.Column(db.String(30), nullable=False)
    description = db.Column(db.Text, nullable=True, default="")
    semester = db.Column(db.String(40), nullable=False)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=True, index=True
    )
    semester_id = deferred(
        db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=True, index=True)
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint(
            "user_id IS NOT NULL OR semester_id IS NOT NULL",
            name="ck_subject_owner_or_curriculum",
        ),
        db.UniqueConstraint("user_id", "subject_code", name="uq_user_subject_code"),
        Index(
            "uq_catalog_subject_code_per_semester",
            "semester_id",
            "subject_code",
            unique=True,
            sqlite_where=text("user_id IS NULL AND semester_id IS NOT NULL"),
            postgresql_where=text("user_id IS NULL AND semester_id IS NOT NULL"),
        ),
    )

    user = db.relationship("User", back_populates="subjects")
    curriculum_semester = db.relationship("Semester", back_populates="subjects")
    topics = db.relationship(
        "Topic",
        back_populates="subject",
        cascade="all, delete-orphan",
        lazy=True,
        overlaps="unit",
    )
    units = db.relationship(
        "Unit", back_populates="subject", cascade="all, delete-orphan", lazy=True
    )
    questions = db.relationship(
        "Question",
        back_populates="subject",
        foreign_keys="Question.subject_id",
        lazy=True,
    )
    assessments = db.relationship(
        "Assessment", back_populates="subject", cascade="all, delete-orphan", lazy=True
    )
    analyses = db.relationship(
        "Analysis", back_populates="subject", cascade="all, delete-orphan", lazy=True
    )

    def __repr__(self) -> str:
        return f"<Subject {self.subject_code}: {self.subject_name}>"


class Unit(db.Model):
    """A numbered unit within a shared or student-owned subject."""

    __tablename__ = "units"

    id = db.Column(db.Integer, primary_key=True)
    subject_id = db.Column(
        db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True
    )
    unit_number = db.Column(db.Integer, nullable=False)
    unit_name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint("unit_number > 0", name="ck_unit_number_positive"),
        db.UniqueConstraint(
            "subject_id", "unit_number", name="uq_unit_subject_number"
        ),
        db.UniqueConstraint("id", "subject_id", name="uq_unit_id_subject"),
    )

    subject = db.relationship("Subject", back_populates="units")
    topics = db.relationship(
        "Topic", back_populates="unit", lazy=True, overlaps="subject,topics"
    )


class StudentEnrollment(db.Model):
    """A student's enrollment in a specific semester of a syllabus scheme."""

    __tablename__ = "student_enrollments"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=False)
    scheme_id = db.Column(db.Integer, db.ForeignKey("schemes.id"), nullable=False)
    university_id = db.Column(
        db.Integer, db.ForeignKey("universities.id"), nullable=True, index=True
    )
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    enrollment_date = db.Column(db.Date, nullable=False, default=date.today)
    enrollment_status = db.Column(
        db.String(20), nullable=False, default="active", server_default="active"
    )

    __table_args__ = (
        db.CheckConstraint(
            "enrollment_status IN ('active', 'completed', 'withdrawn')",
            name="ck_enrollment_status",
        ),
        db.ForeignKeyConstraint(
            ["branch_id", "course_id"],
            ["branches.id", "branches.course_id"],
            name="fk_enrollment_branch_course",
        ),
        db.ForeignKeyConstraint(
            ["semester_id", "branch_id", "scheme_id"],
            ["semesters.id", "semesters.branch_id", "semesters.scheme_id"],
            name="fk_enrollment_semester_program",
        ),
        Index(
            "uq_student_active_enrollment",
            "user_id",
            unique=True,
            sqlite_where=text("enrollment_status = 'active'"),
            postgresql_where=text("enrollment_status = 'active'"),
        ),
        db.Index("ix_student_enrollments_course_id", "course_id"),
        db.Index("ix_student_enrollments_branch_id", "branch_id"),
        db.Index("ix_student_enrollments_scheme_id", "scheme_id"),
        db.Index("ix_student_enrollments_semester_id", "semester_id"),
        db.Index("ix_student_enrollments_user_id", "user_id"),
    )

    user = db.relationship("User", back_populates="enrollments")
    course = db.relationship("Course", foreign_keys=[course_id])
    branch = db.relationship("Branch", foreign_keys=[branch_id])
    scheme = db.relationship("Scheme", foreign_keys=[scheme_id])
    university = db.relationship("University", foreign_keys=[university_id])
    semester = db.relationship(
        "Semester", back_populates="enrollments", foreign_keys=[semester_id]
    )


def _validate_enrollment_university(_mapper, connection, enrollment):
    scheme_university_id = connection.execute(
        db.select(Scheme.university_id).where(Scheme.id == enrollment.scheme_id)
    ).scalar_one_or_none()
    if scheme_university_id != enrollment.university_id:
        raise ValueError("Enrollment university must match the selected scheme.")


event.listen(StudentEnrollment, "before_insert", _validate_enrollment_university)
event.listen(StudentEnrollment, "before_update", _validate_enrollment_university)


class Topic(db.Model):
    """Study topic under a specific subject."""

    __tablename__ = "topics"

    id = db.Column(db.Integer, primary_key=True)
    topic_name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True, default="")
    subject_id = db.Column(
        db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True
    )
    unit_id = db.Column(db.Integer, nullable=True, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.UniqueConstraint("id", "subject_id", name="uq_topic_id_subject"),
        db.UniqueConstraint(
            "subject_id", "topic_name", name="uq_topic_subject_name"
        ),
        db.ForeignKeyConstraint(
            ["unit_id", "subject_id"],
            ["units.id", "units.subject_id"],
            name="fk_topic_unit_subject",
        ),
    )

    subject = db.relationship(
        "Subject", back_populates="topics", overlaps="unit,topics"
    )
    unit = db.relationship("Unit", back_populates="topics", overlaps="subject,topics")
    subtopics = db.relationship(
        "Subtopic", back_populates="topic", cascade="all, delete-orphan", lazy=True
    )
    assessments = db.relationship(
        "Assessment",
        back_populates="topic",
        cascade="all, delete-orphan",
        lazy=True,
        foreign_keys="Assessment.topic_id",
    )
    analyses = db.relationship(
        "Analysis", back_populates="topic", cascade="all, delete-orphan", lazy=True
    )
    recommendations = db.relationship(
        "Recommendation", back_populates="topic", cascade="all, delete-orphan", lazy=True
    )
    study_plans = db.relationship(
        "StudyPlan", back_populates="topic", cascade="all, delete-orphan", lazy=True
    )
    study_progress = db.relationship(
        "StudyProgress", back_populates="topic", cascade="all, delete-orphan", lazy=True
    )
    questions = db.relationship(
        "Question",
        back_populates="topic",
        foreign_keys="Question.topic_id",
        lazy=True,
    )

    def __repr__(self) -> str:
        return f"<Topic {self.topic_name}>"


class Subtopic(db.Model):
    """A focused learning item within a topic."""

    __tablename__ = "subtopics"

    id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    subtopic_name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True, default="")
    position = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint("position > 0", name="ck_subtopic_position_positive"),
        db.UniqueConstraint("topic_id", "subtopic_name", name="uq_subtopic_topic_name"),
    )

    topic = db.relationship("Topic", back_populates="subtopics")


class Assessment(db.Model):
    """Student assessment score linked to a subject and topic."""

    __tablename__ = "assessments"

    id = db.Column(db.Integer, primary_key=True)
    assessment_name = db.Column(db.String(150), nullable=False)
    subject_id = db.Column(
        db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True
    )
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    marks_obtained = db.Column(db.Float, nullable=False)
    total_marks = db.Column(db.Float, nullable=False)
    percentage = db.Column(db.Float, nullable=False)
    assessment_date = db.Column(db.Date, nullable=False)
    remarks = db.Column(db.Text, nullable=True, default="")
    assessment_type = db.Column(
        db.String(20), nullable=False, default="manual", server_default="manual"
    )
    attempt_status = db.Column(
        db.String(20), nullable=False, default="completed", server_default="completed"
    )
    started_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    duration_seconds = db.Column(db.Integer, nullable=True)
    question_count = db.Column(db.Integer, nullable=True)

    __table_args__ = (
        db.CheckConstraint("marks_obtained >= 0", name="ck_marks_non_negative"),
        db.CheckConstraint("total_marks > 0", name="ck_total_marks_positive"),
        db.CheckConstraint(
            "marks_obtained <= total_marks", name="ck_marks_le_total"
        ),
        db.CheckConstraint(
            "assessment_type IN ('manual', 'quiz')", name="ck_assessment_type"
        ),
        db.CheckConstraint(
            "attempt_status IN ('in_progress', 'completed')",
            name="ck_assessment_attempt_status",
        ),
        db.CheckConstraint(
            "duration_seconds IS NULL OR duration_seconds > 0",
            name="ck_assessment_duration_positive",
        ),
        db.CheckConstraint(
            "question_count IS NULL OR question_count > 0",
            name="ck_assessment_question_count_positive",
        ),
        db.ForeignKeyConstraint(
            ["topic_id", "subject_id"],
            ["topics.id", "topics.subject_id"],
            name="fk_assessment_topic_subject",
        ),
        Index(
            "ix_assessments_user_status_date",
            "user_id",
            "attempt_status",
            "assessment_date",
        ),
    )

    user = db.relationship("User", back_populates="assessments")
    subject = db.relationship("Subject", back_populates="assessments")
    topic = db.relationship(
        "Topic", back_populates="assessments", foreign_keys=[topic_id]
    )
    answers = db.relationship(
        "StudentAnswer",
        back_populates="assessment",
        cascade="all, delete-orphan",
        lazy=True,
    )

    @staticmethod
    def compute_percentage(marks_obtained: float, total_marks: float) -> float:
        """Calculate rounded percentage safely."""
        if total_marks <= 0:
            raise ValueError("Maximum marks must be greater than zero.")
        if marks_obtained < 0:
            raise ValueError("Marks obtained cannot be negative.")
        if marks_obtained > total_marks:
            raise ValueError("Marks obtained cannot exceed maximum marks.")
        return round((marks_obtained / total_marks) * 100.0, 2)

    def __repr__(self) -> str:
        return f"<Assessment {self.assessment_name}: {self.percentage}%>"


class Question(db.Model):
    """Four-option multiple-choice question attached to one topic."""

    __tablename__ = "questions"

    id = db.Column(db.Integer, primary_key=True)
    subject_id = db.Column(
        db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True
    )
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    question_text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.Text, nullable=False)
    option_b = db.Column(db.Text, nullable=False)
    option_c = db.Column(db.Text, nullable=False)
    option_d = db.Column(db.Text, nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)
    explanation = db.Column(db.Text, nullable=False, default="")
    difficulty = db.Column(db.String(10), nullable=False, default="Medium")
    marks = db.Column(db.Float, nullable=False, default=1.0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    __table_args__ = (
        db.CheckConstraint(
            "correct_option IN ('A', 'B', 'C', 'D')",
            name="ck_question_correct_option",
        ),
        db.CheckConstraint(
            "difficulty IN ('Easy', 'Medium', 'Hard')",
            name="ck_question_difficulty",
        ),
        db.CheckConstraint("marks > 0", name="ck_question_marks_positive"),
        Index(
            "ix_questions_topic_active_difficulty",
            "topic_id",
            "is_active",
            "difficulty",
        ),
        db.ForeignKeyConstraint(
            ["topic_id", "subject_id"],
            ["topics.id", "topics.subject_id"],
            name="fk_question_topic_subject",
        ),
    )

    subject = db.relationship(
        "Subject", back_populates="questions", foreign_keys=[subject_id]
    )
    topic = db.relationship("Topic", back_populates="questions", foreign_keys=[topic_id])
    answers = db.relationship("StudentAnswer", back_populates="question", lazy=True)


class StudentAnswer(db.Model):
    """Immutable question snapshot and selected answer for one quiz attempt."""

    __tablename__ = "student_answers"

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(
        db.Integer, db.ForeignKey("assessments.id"), nullable=False, index=True
    )
    question_id = db.Column(
        db.Integer, db.ForeignKey("questions.id"), nullable=False, index=True
    )
    question_text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.Text, nullable=False)
    option_b = db.Column(db.Text, nullable=False)
    option_c = db.Column(db.Text, nullable=False)
    option_d = db.Column(db.Text, nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)
    explanation = db.Column(db.Text, nullable=False, default="")
    selected_option = db.Column(db.String(1), nullable=True)
    is_correct = db.Column(db.Boolean, nullable=True)
    marks_awarded = db.Column(db.Float, nullable=False, default=0.0)
    marks_possible = db.Column(db.Float, nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            "assessment_id", "question_id", name="uq_student_answer_attempt_question"
        ),
        db.CheckConstraint(
            "correct_option IN ('A', 'B', 'C', 'D')",
            name="ck_student_answer_correct_option",
        ),
        db.CheckConstraint(
            "selected_option IS NULL OR selected_option IN ('A', 'B', 'C', 'D')",
            name="ck_student_answer_selected_option",
        ),
        db.CheckConstraint(
            "marks_possible > 0 AND marks_awarded >= 0 AND marks_awarded <= marks_possible",
            name="ck_student_answer_marks_range",
        ),
    )

    assessment = db.relationship("Assessment", back_populates="answers")
    question = db.relationship("Question", back_populates="answers")


class Analysis(db.Model):
    """Aggregated topic performance and weakness classification per student."""

    __tablename__ = "analysis"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    subject_id = db.Column(
        db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True
    )
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    average_percentage = db.Column(db.Float, nullable=False)
    performance_status = db.Column(db.String(20), nullable=False)
    weakness_level = db.Column(db.String(20), nullable=False)
    analysed_at = db.Column(
        db.DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        db.UniqueConstraint("user_id", "topic_id", name="uq_analysis_user_topic"),
    )

    user = db.relationship("User", back_populates="analyses")
    subject = db.relationship("Subject", back_populates="analyses")
    topic = db.relationship("Topic", back_populates="analyses")

    def __repr__(self) -> str:
        return (
            f"<Analysis topic={self.topic_id} avg={self.average_percentage}% "
            f"status={self.performance_status}>"
        )


class Recommendation(db.Model):
    """Personalized study recommendation targeting a topic."""

    __tablename__ = "recommendations"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    recommendation_text = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), nullable=False, default="Medium")
    status = db.Column(db.String(20), nullable=False, default="Pending")
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="recommendations")
    topic = db.relationship("Topic", back_populates="recommendations")

    def __repr__(self) -> str:
        return f"<Recommendation {self.priority} ({self.status})>"


class StudyPlan(db.Model):
    """Scheduled study session for a topic."""

    __tablename__ = "study_plans"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    study_date = db.Column(db.Date, nullable=False)
    duration = db.Column(db.Integer, nullable=False)  # minutes
    task_description = db.Column(db.Text, nullable=False)
    completion_status = db.Column(db.String(20), nullable=False, default="Pending")

    __table_args__ = (
        db.CheckConstraint("duration > 0", name="ck_study_duration_positive"),
    )

    user = db.relationship("User", back_populates="study_plans")
    topic = db.relationship("Topic", back_populates="study_plans")

    def __repr__(self) -> str:
        return f"<StudyPlan {self.study_date} ({self.completion_status})>"


class StudyProgress(db.Model):
    """Tracks study completion progress per student and topic."""

    __tablename__ = "study_progress"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    topic_id = db.Column(
        db.Integer, db.ForeignKey("topics.id"), nullable=False, index=True
    )
    progress_percentage = db.Column(db.Float, nullable=False, default=0.0)
    last_updated = db.Column(
        db.DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        db.UniqueConstraint("user_id", "topic_id", name="uq_progress_user_topic"),
    )

    user = db.relationship("User", back_populates="study_progress")
    topic = db.relationship("Topic", back_populates="study_progress")

    def __repr__(self) -> str:
        return f"<StudyProgress topic={self.topic_id} {self.progress_percentage}%>"


class Notification(db.Model):
    """In-app notifications and reminders for students and admins."""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(40), nullable=False, default="system")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="notifications")

    def __repr__(self) -> str:
        return f"<Notification {self.title} read={self.is_read}>"


class ActivityLog(db.Model):
    """Audit trail of important user and system actions."""

    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    activity = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="activity_logs")

    def __repr__(self) -> str:
        return f"<ActivityLog user={self.user_id}: {self.activity}>"


class KaggleStudentPerformance(db.Model):
    """External Kaggle 'Students Performance in Exams' benchmark record."""

    __tablename__ = "kaggle_student_performance"

    id = db.Column(db.Integer, primary_key=True)
    gender = db.Column(db.String(20), nullable=False, index=True)
    race_ethnicity = db.Column(db.String(30), nullable=False, index=True)
    parental_level_of_education = db.Column(db.String(60), nullable=False, index=True)
    lunch = db.Column(db.String(30), nullable=False, index=True)
    test_preparation_course = db.Column(db.String(30), nullable=False, index=True)
    math_score = db.Column(db.Integer, nullable=False)
    reading_score = db.Column(db.Integer, nullable=False)
    writing_score = db.Column(db.Integer, nullable=False)
    average_score = db.Column(db.Float, nullable=False)
    performance_status = db.Column(db.String(20), nullable=False, index=True)
    weakest_subject = db.Column(db.String(20), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    __table_args__ = (
        db.CheckConstraint("math_score >= 0 AND math_score <= 100", name="ck_kaggle_math_range"),
        db.CheckConstraint("reading_score >= 0 AND reading_score <= 100", name="ck_kaggle_reading_range"),
        db.CheckConstraint("writing_score >= 0 AND writing_score <= 100", name="ck_kaggle_writing_range"),
    )

    @staticmethod
    def compute_weakest_subject(math_score: int, reading_score: int, writing_score: int) -> str:
        """Return the subject with the lowest score for the student record."""
        scores = {
            "Math": math_score,
            "Reading": reading_score,
            "Writing": writing_score,
        }
        return min(scores, key=scores.get)

    def __repr__(self) -> str:
        return (
            f"<KaggleStudentPerformance id={self.id} "
            f"avg={self.average_score}% ({self.performance_status})>"
        )
