"""Student curriculum access and administrator curriculum/question management."""

import csv
import io
import re
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import (
    ActivityLog,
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
    utc_now,
)
from services.analysis import build_analytics_summary, run_user_analysis
from services.curriculum import (
    get_active_enrollment,
    student_can_access_subject,
    student_subject_query,
)
from services.recommendation import sync_recommendations_for_user


curriculum_bp = Blueprint("curriculum", __name__)


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if not user or not user.is_active:
        session.clear()
        return None
    return user


def _require_role(role):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = _current_user()
            if not user:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("login", next=request.path))
            if user.role != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorate


def _log_activity(user_id, message):
    db.session.add(ActivityLog(user_id=user_id, activity=message[:255]))


def _active_entity(model, record_id):
    if not record_id:
        return None
    record = db.session.get(model, record_id)
    return record if record and record.is_active else None


def _catalog_choices():
    return {
        "courses": Course.query.order_by(Course.course_name).all(),
        "branches": Branch.query.order_by(Branch.branch_name).all(),
        "universities": University.query.order_by(University.university_name).all(),
        "schemes": Scheme.query.order_by(Scheme.scheme_name).all(),
        "semesters": Semester.query.filter_by(is_active=True).order_by(
            Semester.semester_number, Semester.id
        ).all(),
        "subjects": Subject.query.filter(
            Subject.user_id.is_(None), Subject.semester_id.isnot(None)
        )
        .order_by(Subject.subject_name)
        .all(),
        "units": Unit.query.join(Subject)
        .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
        .order_by(Subject.subject_name, Unit.unit_number)
        .all(),
        "topics": Topic.query.join(Subject)
        .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
        .order_by(Subject.subject_name, Topic.topic_name)
        .all(),
    }


def _parse_required_int(form, field, label):
    value = form.get(field, type=int)
    if not value:
        raise ValueError(f"{label} is required.")
    return value


def _term_label(semester):
    if semester.term_name:
        return semester.term_name
    if semester.scheme.term_structure == "annual":
        return f"Year {semester.semester_number}"
    if semester.scheme.term_structure == "custom":
        return f"Term {semester.semester_number}"
    return f"Semester {semester.semester_number}"


def _student_semester_for_label(branch, scheme, value):
    label = " ".join(value.split())
    if not label:
        raise ValueError("Enter or select a semester.")
    if len(label) > 80:
        raise ValueError("Semester must be 80 characters or fewer.")

    normalized_label = label.casefold()
    existing_terms = Semester.query.filter_by(
        branch_id=branch.id, scheme_id=scheme.id
    ).order_by(Semester.semester_number).all()
    for existing in existing_terms:
        if " ".join(_term_label(existing).split()).casefold() == normalized_label:
            existing.is_active = True
            return existing

    used_numbers = {term.semester_number for term in existing_terms}
    number_match = re.fullmatch(
        r"(?:semester|sem|term|year)\s+(\d+)", label, re.IGNORECASE
    )
    requested_number = int(number_match.group(1)) if number_match else None
    if requested_number == 0:
        raise ValueError("Semester number must be positive.")
    if requested_number is not None and requested_number > 10000:
        raise ValueError("Semester number must be 10,000 or fewer.")
    if requested_number is not None and requested_number > 0:
        number = (
            requested_number
            if requested_number not in used_numbers
            else max(used_numbers, default=0) + 1
        )
    else:
        number = max(used_numbers, default=0) + 1

    semester = Semester(
        branch_id=branch.id,
        scheme_id=scheme.id,
        semester_number=number,
        term_name=label,
        is_active=True,
    )
    db.session.add(semester)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        existing_terms = Semester.query.filter_by(
            branch_id=branch.id, scheme_id=scheme.id
        ).all()
        existing = next(
            (
                term
                for term in existing_terms
                if " ".join(_term_label(term).split()).casefold()
                == normalized_label
            ),
            None,
        )
        if not existing:
            raise
        existing.is_active = True
        return existing
    return semester


def _required_text(form, field, label, maximum=255):
    value = form.get(field, "").strip()
    if not value:
        raise ValueError(f"{label} is required.")
    if len(value) > maximum:
        raise ValueError(f"{label} must be {maximum} characters or fewer.")
    return value


def _find_university_duplicate(name, code=None, exclude_id=None):
    conditions = [
        func.lower(func.trim(University.university_name)) == name.strip().lower()
    ]
    if code:
        conditions.append(func.upper(University.university_code) == code.strip().upper())
    query = University.query.filter(db.or_(*conditions))
    if exclude_id is not None:
        query = query.filter(University.id != exclude_id)
    return query.first()


def _find_course_duplicate(name, exclude_id=None):
    query = Course.query.filter(
        func.lower(func.trim(Course.course_name)) == name.strip().lower()
    )
    if exclude_id is not None:
        query = query.filter(Course.id != exclude_id)
    return query.first()


def _generated_university_code(name):
    base = re.sub(r"[^A-Z0-9]", "", name.upper())[:35] or "UNIVERSITY"
    code = base
    suffix = 2
    while University.query.filter(
        func.upper(University.university_code) == code
    ).first():
        code = f"{base[:35 - len(str(suffix))]}{suffix}"
        suffix += 1
    return code


def _generated_course_code(name):
    base = "CUSTOM-" + re.sub(r"[^A-Z0-9]", "", name.upper())[:25]
    base = base[:35] or "CUSTOM-COURSE"
    code = base
    suffix = 2
    while Course.query.filter(func.upper(Course.course_code) == code).first():
        code = f"{base[:35 - len(str(suffix))]}{suffix}"
        suffix += 1
    return code


def _generated_branch_code(name, course_id):
    base = re.sub(r"[^A-Z0-9]", "", name.upper())[:35] or "BRANCH"
    code = base
    suffix = 2
    while Branch.query.filter(
        Branch.course_id == course_id,
        func.upper(Branch.branch_code) == code,
    ).first():
        code = f"{base[:35 - len(str(suffix))]}{suffix}"
        suffix += 1
    return code


def _save_curriculum_entity(entity, form, record=None):
    if entity == "course":
        code = _required_text(form, "course_code", "Course code", 40).upper()
        name = _required_text(form, "course_name", "Course name", 120)
        duplicate = _find_course_duplicate(
            name, exclude_id=record.id if record else None
        )
        if duplicate:
            raise ValueError(f"A course named '{duplicate.course_name}' already exists.")
        category = form.get("course_category", "Other")
        if category not in {"Undergraduate", "Postgraduate", "Diploma", "Other"}:
            raise ValueError("Select a valid course category.")
        record = record or Course(course_code=code, course_name=name)
        record.course_code, record.course_name = code, name
        record.course_category = category
        record.description = form.get("description", "").strip()
    elif entity == "university":
        code = _required_text(form, "university_code", "University code", 40).upper()
        name = _required_text(form, "university_name", "University name", 160)
        duplicate = _find_university_duplicate(
            name, code, exclude_id=record.id if record else None
        )
        if duplicate:
            raise ValueError(
                f"A university named or coded '{duplicate.university_name}' already exists."
            )
        record = record or University(university_code=code, university_name=name)
        record.university_code, record.university_name = code, name
    elif entity == "branch":
        course = _active_entity(
            Course, _parse_required_int(form, "course_id", "Course")
        )
        if not course:
            raise ValueError("Select an active course.")
        if record and record.course_id != course.id and record.semesters:
            raise ValueError(
                "A branch with semesters cannot be moved to another course; "
                "create a new branch record instead."
            )
        code = _required_text(form, "branch_code", "Branch code", 40).upper()
        name = _required_text(form, "branch_name", "Branch name", 120)
        record = record or Branch(course=course, branch_code=code, branch_name=name)
        record.course = course
        record.branch_code, record.branch_name = code, name
    elif entity == "scheme":
        university = _active_entity(
            University, _parse_required_int(form, "university_id", "University")
        )
        if not university:
            raise ValueError("Select an active university.")
        if (
            record
            and record.university_id != university.id
            and record.semesters
        ):
            raise ValueError(
                "A scheme with semesters cannot be reassigned to another university; "
                "create a new scheme version instead."
            )
        code = _required_text(form, "scheme_code", "Scheme code", 40).upper()
        name = _required_text(form, "scheme_name", "Scheme name", 120)
        record = record or Scheme(scheme_code=code, scheme_name=name)
        record.university = university
        record.scheme_code, record.scheme_name = code, name
        term_structure = form.get("term_structure", "")
        if term_structure not in {"semester", "annual", "custom"}:
            raise ValueError("Select a valid academic term structure.")
        terms_per_year = form.get("terms_per_year", type=int)
        total_terms = form.get("total_terms", type=int)
        if not terms_per_year or terms_per_year < 1:
            raise ValueError("Terms per academic year must be a positive number.")
        if not total_terms or total_terms < 1:
            raise ValueError("Total terms must be a positive number.")
        if record and record.id is not None and Semester.query.filter(
            Semester.scheme_id == record.id,
            Semester.semester_number > total_terms,
        ).first():
            raise ValueError(
                "Total terms cannot be lower than an existing curriculum term."
            )
        record.term_structure = term_structure
        record.terms_per_year = terms_per_year
        record.total_terms = total_terms
        source_reference = form.get("source_reference", "").strip()
        if len(source_reference) > 500:
            raise ValueError("Source reference must be 500 characters or fewer.")
        record.source_reference = source_reference or None
        source_title = form.get("source_title", "").strip()
        academic_year = form.get("academic_year", "").strip()
        if len(source_title) > 250:
            raise ValueError("Source title must be 250 characters or fewer.")
        if len(academic_year) > 20:
            raise ValueError("Academic year must be 20 characters or fewer.")
        record.source_title = source_title or None
        record.academic_year = academic_year or None
        curriculum_status = form.get("curriculum_status", "not_available")
        if curriculum_status not in {
            "complete",
            "partially_available",
            "not_available",
        }:
            raise ValueError("Select a valid curriculum availability status.")
        record.curriculum_status = curriculum_status
        for field in ("effective_from", "effective_to"):
            raw = form.get(field, "").strip()
            try:
                setattr(
                    record,
                    field,
                    datetime.strptime(raw, "%Y-%m-%d").date() if raw else None,
                )
            except ValueError as exc:
                raise ValueError(f"{field.replace('_', ' ').title()} must be a date.") from exc
        if (
            record.effective_from
            and record.effective_to
            and record.effective_to < record.effective_from
        ):
            raise ValueError("Scheme end date cannot be before its start date.")
    elif entity == "semester":
        branch = _active_entity(
            Branch, _parse_required_int(form, "branch_id", "Branch")
        )
        scheme = _active_entity(
            Scheme, _parse_required_int(form, "scheme_id", "Syllabus scheme")
        )
        number = form.get("semester_number", type=int)
        if not branch or not scheme:
            raise ValueError("Select an active branch and syllabus scheme.")
        if number is None or number < 1 or number > scheme.total_terms:
            raise ValueError(
                f"Term number must be between 1 and {scheme.total_terms}."
            )
        if record and (
            record.branch_id != branch.id or record.scheme_id != scheme.id
        ) and (record.subjects or record.enrollments):
            raise ValueError(
                "A semester with subjects or enrollments cannot be reassigned; "
                "create a new semester record instead."
            )
        record = record or Semester(
            branch=branch, scheme=scheme, semester_number=number
        )
        record.branch, record.scheme, record.semester_number = branch, scheme, number
        record.term_name = form.get("term_name", "").strip() or None
    elif entity == "subject":
        semester = _active_entity(
            Semester, _parse_required_int(form, "semester_id", "Semester")
        )
        if not semester:
            raise ValueError("Select an active semester.")
        code = _required_text(form, "subject_code", "Subject code", 30).upper()
        name = _required_text(form, "subject_name", "Subject name", 120)
        if (
            record
            and record.semester_id != semester.id
            and (record.topics or record.assessments or record.questions)
        ):
            raise ValueError(
                "A subject with topics or assessment history cannot be moved to a "
                "different semester. Add a new subject for the new scheme."
            )
        record = record or Subject(
            user_id=None,
            semester_id=semester.id,
            semester=f"Sem {semester.semester_number}",
            subject_code=code,
            subject_name=name,
        )
        if record.user_id is not None:
            raise ValueError("Only shared curriculum subjects can be edited here.")
        record.curriculum_semester = semester
        record.semester = f"Sem {semester.semester_number}"
        record.subject_code, record.subject_name = code, name
        record.description = form.get("description", "").strip()
    elif entity == "topic":
        subject = db.session.get(
            Subject, _parse_required_int(form, "subject_id", "Subject")
        )
        if (
            not subject
            or subject.user_id is not None
            or subject.semester_id is None
            or not subject.is_active
        ):
            raise ValueError("Select an active shared curriculum subject.")
        name = _required_text(form, "topic_name", "Topic name", 150)
        duplicate = Topic.query.filter_by(
            subject_id=subject.id, topic_name=name
        ).first()
        if duplicate and (not record or duplicate.id != record.id):
            raise ValueError("This topic already exists under the selected subject.")
        if (
            record
            and record.subject_id != subject.id
            and (
                record.assessments
                or record.analyses
                or record.recommendations
                or record.study_plans
                or record.study_progress
                or record.questions
            )
        ):
            raise ValueError(
                "A topic with assessment or study history cannot be moved to a "
                "different subject."
            )
        unit_id = form.get("unit_id", type=int)
        unit = db.session.get(Unit, unit_id) if unit_id else None
        if unit_id and (
            not unit or unit.subject_id != subject.id or not unit.is_active
        ):
            raise ValueError("Select an active unit belonging to that subject.")
        record = record or Topic(subject_id=subject.id, topic_name=name)
        record.subject_id = subject.id
        record.topic_name = name
        record.description = form.get("description", "").strip()
        record.unit_id = unit.id if unit else None
    elif entity == "unit":
        subject = db.session.get(
            Subject, _parse_required_int(form, "subject_id", "Subject")
        )
        if (
            not subject
            or subject.user_id is not None
            or subject.semester_id is None
            or not subject.is_active
        ):
            raise ValueError("Select an active shared curriculum subject.")
        number = form.get("unit_number", type=int)
        if number is None or number < 1:
            raise ValueError("Unit number must be a positive number.")
        if record and record.subject_id != subject.id and record.topics:
            raise ValueError(
                "A unit containing topics cannot be moved to another subject."
            )
        name = _required_text(form, "unit_name", "Unit name", 150)
        record = record or Unit(
            subject_id=subject.id, unit_number=number, unit_name=name
        )
        record.subject_id = subject.id
        record.unit_number, record.unit_name = number, name
        record.description = form.get("description", "").strip()
    elif entity == "subtopic":
        topic = db.session.get(
            Topic, _parse_required_int(form, "topic_id", "Topic")
        )
        if (
            not topic
            or topic.subject.user_id is not None
            or topic.subject.semester_id is None
            or not topic.is_active
        ):
            raise ValueError("Select an active shared curriculum topic.")
        name = _required_text(form, "subtopic_name", "Subtopic name", 150)
        duplicate = Subtopic.query.filter_by(
            topic_id=topic.id, subtopic_name=name
        ).first()
        if duplicate and (not record or duplicate.id != record.id):
            raise ValueError("This subtopic already exists under the selected topic.")
        position = form.get("position", type=int)
        if position is None or position < 1:
            raise ValueError("Subtopic order must be a positive number.")
        record = record or Subtopic(topic_id=topic.id, subtopic_name=name)
        record.topic_id = topic.id
        record.subtopic_name = name
        record.position = position
        record.description = form.get("description", "").strip()
    else:
        raise ValueError("Unknown curriculum record type.")

    if record is None:
        raise ValueError("Unable to save the selected curriculum record.")
    if "is_active" in form:
        record.is_active = form.get("is_active") == "true"
    if record not in db.session:
        db.session.add(record)
    if entity == "subject":
        related_subject = record
    elif entity in {"topic", "unit"}:
        related_subject = subject
    elif entity == "subtopic":
        related_subject = topic.subject
    else:
        related_subject = None
    semester = related_subject.curriculum_semester if related_subject else None
    if semester and semester.scheme.curriculum_status == "not_available":
        semester.scheme.curriculum_status = "partially_available"
    return record


def _curriculum_record(entity, record_id):
    models = {
        "course": Course,
        "university": University,
        "branch": Branch,
        "scheme": Scheme,
        "semester": Semester,
        "subject": Subject,
        "topic": Topic,
        "unit": Unit,
        "subtopic": Subtopic,
    }
    model = models.get(entity)
    if not model:
        abort(404)
    record = db.session.get(model, record_id)
    if not record:
        abort(404)
    if entity in {"subject", "topic"}:
        subject = record if entity == "subject" else record.subject
        if subject.user_id is not None or subject.semester_id is None:
            abort(404)
    if entity == "unit" and (
        record.subject.user_id is not None or record.subject.semester_id is None
    ):
        abort(404)
    if entity == "subtopic" and (
        record.topic.subject.user_id is not None
        or record.topic.subject.semester_id is None
    ):
        abort(404)
    return record


@curriculum_bp.route("/academic-profile", methods=["GET", "POST"])
@_require_role("student")
def academic_profile():
    user = _current_user()
    choices = _catalog_choices()
    enrollment = get_active_enrollment(user.id)
    history = (
        StudentEnrollment.query.filter_by(user_id=user.id)
        .order_by(StudentEnrollment.enrollment_date.desc(), StudentEnrollment.id.desc())
        .all()
    )

    if request.method == "POST":
        if request.form.get("action") == "add_course":
            try:
                course_name = _required_text(
                    request.form, "course_name", "Course name", 120
                )
                branch_name = request.form.get("branch_name", "").strip()
                if len(branch_name) > 120:
                    raise ValueError(
                        "Branch or specialization must be 120 characters or fewer."
                    )
                category = request.form.get("course_category", "Other")
                if category not in {
                    "Undergraduate",
                    "Postgraduate",
                    "Diploma",
                    "Other",
                }:
                    raise ValueError("Select a valid course category.")
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("curriculum.academic_profile"))

            course = _find_course_duplicate(course_name)
            if course and not course.is_active:
                flash(
                    "That course exists but is archived. Contact an administrator.",
                    "warning",
                )
                return redirect(url_for("curriculum.academic_profile"))
            if not course:
                course = Course(
                    course_code=_generated_course_code(course_name),
                    course_name=course_name,
                    course_category=category,
                )
                db.session.add(course)
                db.session.flush()

            branch = None
            if branch_name:
                branch = Branch.query.filter(
                    Branch.course_id == course.id,
                    func.lower(func.trim(Branch.branch_name))
                    == branch_name.lower(),
                ).first()
                if not branch:
                    branch = Branch(
                        course_id=course.id,
                        branch_code=_generated_branch_code(branch_name, course.id),
                        branch_name=branch_name,
                    )
                    db.session.add(branch)

            _log_activity(user.id, f"Added or selected course option: {course_name}.")
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                course = _find_course_duplicate(course_name)
                if not course or not course.is_active:
                    raise
                branch = None
                if branch_name:
                    branch = Branch.query.filter(
                        Branch.course_id == course.id,
                        func.lower(func.trim(Branch.branch_name))
                        == branch_name.lower(),
                    ).first()
                if branch_name and not branch:
                    raise

            flash(
                "Course added or selected. Choose an available branch, university, "
                "scheme, and semester to save your enrollment.",
                "success",
            )
            return redirect(
                url_for(
                    "curriculum.academic_profile",
                    course_id=course.id,
                    branch_id=branch.id if branch else None,
                )
            )

        if request.form.get("action") == "add_university":
            try:
                university_name = _required_text(
                    request.form, "university_name", "University name", 160
                )
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("curriculum.academic_profile"))

            existing = _find_university_duplicate(university_name)
            if existing:
                if existing.is_active:
                    flash(
                        f"{existing.university_name} is already listed and has been selected.",
                        "info",
                    )
                    return redirect(
                        url_for(
                            "curriculum.academic_profile",
                            university_id=existing.id,
                        )
                    )
                flash(
                    "That university exists but is archived. Contact an administrator.",
                    "warning",
                )
                return redirect(url_for("curriculum.academic_profile"))

            university = University(
                university_code=_generated_university_code(university_name),
                university_name=university_name,
            )
            db.session.add(university)
            _log_activity(user.id, f"Added university option: {university_name}.")
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                existing = _find_university_duplicate(university_name)
                if existing and existing.is_active:
                    flash(
                        f"{existing.university_name} is already listed and has been selected.",
                        "info",
                    )
                    return redirect(
                        url_for(
                            "curriculum.academic_profile",
                            university_id=existing.id,
                        )
                    )
                raise
            flash(
                "University added. Select its verified scheme and semester to save your enrollment.",
                "success",
            )
            return redirect(
                url_for("curriculum.academic_profile", university_id=university.id)
            )

        course = _active_entity(Course, request.form.get("course_id", type=int))
        branch = _active_entity(Branch, request.form.get("branch_id", type=int))
        university = _active_entity(
            University, request.form.get("university_id", type=int)
        )
        scheme = _active_entity(Scheme, request.form.get("scheme_id", type=int))
        requested_semester_id = request.form.get("semester_id", type=int)
        semester = _active_entity(Semester, requested_semester_id)
        custom_semester = " ".join(
            request.form.get("custom_semester", "").split()
        )
        if not all((course, branch, university, scheme)):
            flash(
                "Choose an active course, branch, university, and scheme.",
                "danger",
            )
        elif (
            branch.course_id != course.id
            or scheme.university_id != university.id
        ):
            flash("The selected academic options do not belong together.", "danger")
        else:
            if semester and (
                semester.branch_id != branch.id
                or semester.scheme_id != scheme.id
            ):
                flash("The selected semester does not belong to this branch and scheme.", "danger")
            else:
                if semester and custom_semester and (
                    " ".join(_term_label(semester).split()).casefold()
                    != custom_semester.casefold()
                ):
                    semester = None
                if not semester:
                    try:
                        semester = _student_semester_for_label(
                            branch, scheme, custom_semester
                        )
                    except ValueError as exc:
                        flash(str(exc), "danger")

                if semester and (
                    enrollment
                    and enrollment.course_id == course.id
                    and enrollment.branch_id == branch.id
                    and enrollment.university_id == university.id
                    and enrollment.scheme_id == scheme.id
                    and enrollment.semester_id == semester.id
                ):
                    flash("Your academic enrollment is already up to date.", "info")
                elif semester:
                    if enrollment:
                        previous_semester = enrollment.semester
                        progressed = (
                            enrollment.scheme_id == scheme.id
                            and enrollment.branch_id == branch.id
                            and previous_semester
                            and semester.semester_number
                            > previous_semester.semester_number
                        )
                        enrollment.enrollment_status = (
                            "completed" if progressed else "withdrawn"
                        )
                    db.session.add(
                        StudentEnrollment(
                            user_id=user.id,
                            course_id=course.id,
                            branch_id=branch.id,
                            university_id=university.id,
                            scheme_id=scheme.id,
                            semester_id=semester.id,
                            enrollment_date=date.today(),
                            enrollment_status="active",
                        )
                    )
                    _log_activity(user.id, "Updated academic enrollment.")
                    db.session.commit()
                    flash(
                        "Academic profile saved. Previous enrollment history was retained.",
                        "success",
                    )
                    return redirect(url_for("curriculum.academic_profile"))

    selected_course = None
    selected_branch = None
    selected_university = None
    if not enrollment:
        selected_course = _active_entity(Course, request.args.get("course_id", type=int))
        selected_branch = _active_entity(
            Branch, request.args.get("branch_id", type=int)
        )
        if selected_branch and (
            not selected_course or selected_branch.course_id != selected_course.id
        ):
            selected_branch = None
        selected_university = _active_entity(
            University, request.args.get("university_id", type=int)
        )
    enrollment_subject_count = 0
    enrollment_topic_count = 0
    if enrollment:
        enrollment_subject_count = Subject.query.filter_by(
            user_id=None,
            semester_id=enrollment.semester_id,
            is_active=True,
        ).count()
        enrollment_topic_count = (
            Topic.query.join(Subject)
            .filter(
                Subject.user_id.is_(None),
                Subject.semester_id == enrollment.semester_id,
                Subject.is_active.is_(True),
                Topic.is_active.is_(True),
            )
            .count()
        )

    return render_template(
        "curriculum/academic_profile.html",
        choices=choices,
        enrollment=enrollment,
        selected_course=selected_course,
        selected_branch=selected_branch,
        selected_university=selected_university,
        selected_semester_label=(
            _term_label(enrollment.semester) if enrollment else ""
        ),
        enrollment_subject_count=enrollment_subject_count,
        enrollment_topic_count=enrollment_topic_count,
        history=history,
    )


@curriculum_bp.route("/curriculum")
@_require_role("student")
def curriculum_catalog():
    user = _current_user()
    enrollment = get_active_enrollment(user.id)
    subjects = (
        student_subject_query(user.id)
        .order_by(Subject.subject_name.asc())
        .all()
    )
    topic_ids = [topic.id for subject in subjects for topic in subject.topics]
    question_counts = {
        topic_id: count
        for topic_id, count in db.session.query(
            Question.topic_id, func.count(Question.id)
        )
        .filter(Question.is_active.is_(True), Question.topic_id.in_(topic_ids))
        .group_by(Question.topic_id)
        .all()
    } if topic_ids else {}
    topic_performance = {
        item["topic"].id: item
        for item in build_analytics_summary(user.id)["topic_insights"]
    }
    return render_template(
        "curriculum/catalog.html",
        enrollment=enrollment,
        subjects=subjects,
        question_counts=question_counts,
        topic_performance=topic_performance,
    )


@curriculum_bp.route("/api/courses/<int:course_id>/branches")
def api_branches_for_course(course_id):
    if not _current_user():
        return jsonify({"error": "Authentication required"}), 401
    branches = (
        Branch.query.filter_by(course_id=course_id, is_active=True)
        .order_by(Branch.branch_name)
        .all()
    )
    return jsonify(
        {
            "branches": [
                {"id": branch.id, "code": branch.branch_code, "name": branch.branch_name}
                for branch in branches
            ]
        }
    )


@curriculum_bp.route("/api/branches/<int:branch_id>/semesters")
def api_semesters_for_branch(branch_id):
    if not _current_user():
        return jsonify({"error": "Authentication required"}), 401
    scheme_id = request.args.get("scheme_id", type=int)
    if not scheme_id:
        return jsonify({"semesters": []})
    semesters = (
        Semester.query.filter_by(
            branch_id=branch_id, scheme_id=scheme_id, is_active=True
        )
        .order_by(Semester.semester_number)
        .all()
    )
    return jsonify(
        {
            "semesters": [
                {
                    "id": semester.id,
                    "number": semester.semester_number,
                    "name": _term_label(semester),
                }
                for semester in semesters
            ]
        }
    )


@curriculum_bp.route("/api/semesters/<int:semester_id>/subjects")
def api_subjects_for_semester(semester_id):
    user = _current_user()
    if not user:
        return jsonify({"error": "Authentication required"}), 401
    semester = db.session.get(Semester, semester_id)
    if not semester or not semester.is_active:
        return jsonify({"subjects": []}), 404
    if user.role != "admin" and not StudentEnrollment.query.filter_by(
        user_id=user.id,
        semester_id=semester.id,
        enrollment_status="active",
    ).first():
        return jsonify({"error": "Forbidden"}), 403
    subjects = (
        Subject.query.filter_by(
            semester_id=semester.id, user_id=None, is_active=True
        )
        .order_by(Subject.subject_name)
        .all()
    )
    return jsonify(
        {
            "subjects": [
                {"id": subject.id, "code": subject.subject_code, "name": subject.subject_name}
                for subject in subjects
            ]
        }
    )


@curriculum_bp.route("/admin/curriculum")
@_require_role("admin")
def admin_curriculum():
    search = request.args.get("search", "").strip()
    pattern = f"%{search}%"

    def matching(query, *columns):
        if search:
            query = query.filter(db.or_(*(column.ilike(pattern) for column in columns)))
        return query

    return render_template(
        "admin/curriculum.html",
        search=search,
        courses=matching(
            Course.query.order_by(Course.course_category, Course.course_name),
            Course.course_code,
            Course.course_name,
            Course.course_category,
        ).all(),
        universities=matching(
            University.query.order_by(University.university_name),
            University.university_code,
            University.university_name,
        ).all(),
        branches=matching(
            Branch.query.join(Course).order_by(Branch.branch_name),
            Branch.branch_code,
            Branch.branch_name,
            Course.course_code,
            Course.course_name,
        ).all(),
        schemes=matching(
            Scheme.query.outerjoin(University).order_by(Scheme.scheme_name),
            Scheme.scheme_code,
            Scheme.scheme_name,
            Scheme.source_reference,
            Scheme.source_title,
            Scheme.academic_year,
            University.university_code,
            University.university_name,
        ).all(),
        semesters=matching(
            Semester.query.join(Branch)
            .join(Course, Branch.course_id == Course.id)
            .join(Scheme)
            .outerjoin(University)
            .order_by(Semester.semester_number),
            Semester.term_name,
            Branch.branch_name,
            Course.course_name,
            Scheme.scheme_name,
            University.university_name,
        ).all(),
        subjects=matching(
            Subject.query.filter(
                Subject.user_id.is_(None), Subject.semester_id.isnot(None)
            ).order_by(Subject.subject_name),
            Subject.subject_code,
            Subject.subject_name,
            Subject.description,
        ).all(),
        units=matching(
            Unit.query.join(Subject)
            .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
            .order_by(Subject.subject_name, Unit.unit_number),
            Unit.unit_name,
            Subject.subject_code,
            Subject.subject_name,
        ).all(),
        topics=matching(
            Topic.query.join(Subject)
            .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
            .order_by(Topic.topic_name),
            Topic.topic_name,
            Topic.description,
            Subject.subject_code,
            Subject.subject_name,
        ).all(),
        subtopics=matching(
            Subtopic.query.join(Topic)
            .join(Subject)
            .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
            .order_by(Subtopic.subtopic_name),
            Subtopic.subtopic_name,
            Subtopic.description,
            Topic.topic_name,
            Subject.subject_code,
        ).all(),
    )


@curriculum_bp.route(
    "/admin/curriculum/<entity>/new", methods=["GET", "POST"]
)
@curriculum_bp.route(
    "/admin/curriculum/<entity>/<int:record_id>/edit", methods=["GET", "POST"]
)
@_require_role("admin")
def admin_curriculum_form(entity, record_id=None):
    record = _curriculum_record(entity, record_id) if record_id else None
    if request.method == "POST":
        try:
            record = _save_curriculum_entity(entity, request.form, record)
            _log_activity(_current_user().id, f"Saved curriculum {entity} #{record.id}.")
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        except IntegrityError:
            db.session.rollback()
            flash("A record with the same code or semester already exists.", "danger")
        else:
            flash("Curriculum record saved.", "success")
            return redirect(url_for("curriculum.admin_curriculum"))

    return render_template(
        "admin/curriculum_form.html",
        entity=entity,
        record=record,
        choices=_catalog_choices(),
    )


@curriculum_bp.route(
    "/admin/curriculum/<entity>/<int:record_id>/deactivate", methods=["POST"]
)
@_require_role("admin")
def admin_curriculum_deactivate(entity, record_id):
    record = _curriculum_record(entity, record_id)
    if not hasattr(record, "is_active"):
        abort(404)
    record.is_active = False
    _log_activity(_current_user().id, f"Deactivated curriculum {entity} #{record.id}.")
    db.session.commit()
    flash("Record deactivated; its history and relationships were retained.", "success")
    return redirect(url_for("curriculum.admin_curriculum"))


def _csv_value(row, name):
    return (row.get(name) or "").strip()


def _upsert_curriculum_csv_row(row, row_number):
    course_code = _csv_value(row, "course_code").upper()
    course_name = _csv_value(row, "course_name")
    course_category = _csv_value(row, "course_category")
    branch_code = _csv_value(row, "branch_code").upper()
    branch_name = _csv_value(row, "branch_name")
    university_code = _csv_value(row, "university_code").upper()
    university_name = _csv_value(row, "university_name")
    scheme_code = _csv_value(row, "scheme_code").upper()
    scheme_name = _csv_value(row, "scheme_name")
    semester_raw = _csv_value(row, "semester_number")
    term_structure = _csv_value(row, "term_structure")
    terms_per_year_raw = _csv_value(row, "terms_per_year")
    total_terms_raw = _csv_value(row, "total_terms")
    term_name = _csv_value(row, "term_name")
    source_reference = _csv_value(row, "source_reference")
    source_title = _csv_value(row, "source_title")
    academic_year = _csv_value(row, "academic_year")
    curriculum_status = _csv_value(row, "curriculum_status")
    subject_code = _csv_value(row, "subject_code").upper()
    subject_name = _csv_value(row, "subject_name")
    topic_name = _csv_value(row, "topic_name")

    required = {
        "course_code": course_code,
        "course_name": course_name,
        "branch_code": branch_code,
        "branch_name": branch_name,
        "university_code": university_code,
        "university_name": university_name,
        "scheme_code": scheme_code,
        "scheme_name": scheme_name,
        "source_reference": source_reference,
        "semester_number": semester_raw,
        "subject_code": subject_code,
        "subject_name": subject_name,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        raise ValueError(f"CSV row {row_number}: missing {', '.join(missing)}.")
    try:
        semester_number = int(semester_raw)
    except ValueError as exc:
        raise ValueError(
            f"CSV row {row_number}: semester_number must be a positive integer."
        ) from exc
    if semester_number < 1:
        raise ValueError(
            f"CSV row {row_number}: semester_number must be a positive integer."
        )
    if course_category and course_category not in {
        "Undergraduate",
        "Postgraduate",
        "Diploma",
        "Other",
    }:
        raise ValueError(f"CSV row {row_number}: invalid course_category.")
    if term_structure and term_structure not in {"semester", "annual", "custom"}:
        raise ValueError(f"CSV row {row_number}: invalid term_structure.")

    course = Course.query.filter_by(course_code=course_code).first()
    if not course:
        course = Course(
            course_code=course_code,
            course_name=course_name,
            course_category=course_category or "Other",
        )
        db.session.add(course)
    course.course_name = course_name
    if course_category:
        course.course_category = course_category
    course.is_active = True

    university = _find_university_duplicate(
        university_name, university_code
    )
    if university and university.university_code.upper() != university_code:
        raise ValueError(
            f"CSV row {row_number}: university name already exists under code "
            f"{university.university_code}."
        )
    if not university:
        university = University(
            university_code=university_code, university_name=university_name
        )
        db.session.add(university)
    university.university_name = university_name
    university.is_active = True

    db.session.flush()
    branch = Branch.query.filter_by(
        course_id=course.id, branch_code=branch_code
    ).first()
    if not branch:
        branch = Branch(
            course=course, branch_code=branch_code, branch_name=branch_name
        )
        db.session.add(branch)
    branch.branch_name = branch_name
    branch.is_active = True

    scheme = Scheme.query.filter_by(
        university_id=university.id, scheme_code=scheme_code
    ).first()
    if not scheme:
        scheme = Scheme(
            university=university, scheme_code=scheme_code, scheme_name=scheme_name
        )
        db.session.add(scheme)
    scheme.scheme_name = scheme_name
    if source_reference:
        if len(source_reference) > 500:
            raise ValueError(
                f"CSV row {row_number}: source_reference must be 500 characters or fewer."
            )
        scheme.source_reference = source_reference
    if source_title:
        if len(source_title) > 250:
            raise ValueError(
                f"CSV row {row_number}: source_title must be 250 characters or fewer."
            )
        scheme.source_title = source_title
    if academic_year:
        if len(academic_year) > 20:
            raise ValueError(
                f"CSV row {row_number}: academic_year must be 20 characters or fewer."
            )
        scheme.academic_year = academic_year
    if curriculum_status:
        if curriculum_status not in {
            "complete",
            "partially_available",
            "not_available",
        }:
            raise ValueError(f"CSV row {row_number}: invalid curriculum_status.")
        scheme.curriculum_status = curriculum_status
    elif scheme.curriculum_status == "not_available":
        scheme.curriculum_status = "partially_available"
    if term_structure:
        scheme.term_structure = term_structure
    if terms_per_year_raw:
        try:
            scheme.terms_per_year = int(terms_per_year_raw)
        except ValueError as exc:
            raise ValueError(
                f"CSV row {row_number}: terms_per_year must be a positive integer."
            ) from exc
    elif term_structure == "annual":
        scheme.terms_per_year = 1
    elif term_structure == "semester":
        scheme.terms_per_year = 2
    if total_terms_raw:
        try:
            scheme.total_terms = int(total_terms_raw)
        except ValueError as exc:
            raise ValueError(
                f"CSV row {row_number}: total_terms must be a positive integer."
            ) from exc
    scheme.term_structure = scheme.term_structure or "semester"
    scheme.terms_per_year = scheme.terms_per_year or (
        1 if scheme.term_structure == "annual" else 2
    )
    scheme.total_terms = scheme.total_terms or 8
    if scheme.terms_per_year < 1 or scheme.total_terms < 1:
        raise ValueError(
            f"CSV row {row_number}: term counts must be positive integers."
        )
    if semester_number > scheme.total_terms:
        raise ValueError(
            f"CSV row {row_number}: semester_number exceeds the scheme's "
            f"{scheme.total_terms} total terms."
        )
    scheme.is_active = True

    db.session.flush()
    semester = Semester.query.filter_by(
        branch_id=branch.id,
        scheme_id=scheme.id,
        semester_number=semester_number,
    ).first()
    if not semester:
        semester = Semester(
            branch=branch, scheme=scheme, semester_number=semester_number
        )
        db.session.add(semester)
    if term_name:
        semester.term_name = term_name
    semester.is_active = True
    db.session.flush()

    subject = Subject.query.filter_by(
        user_id=None, semester_id=semester.id, subject_code=subject_code
    ).first()
    if not subject:
        subject = Subject(
            user_id=None,
            semester_id=semester.id,
            semester=term_name or f"Sem {semester_number}",
            subject_code=subject_code,
            subject_name=subject_name,
        )
        db.session.add(subject)
    subject.subject_name = subject_name
    subject.description = _csv_value(row, "subject_description")
    subject.semester = term_name or f"Sem {semester_number}"
    subject.is_active = True
    db.session.flush()

    unit_number_raw = _csv_value(row, "unit_number")
    unit_name = _csv_value(row, "unit_name")
    if bool(unit_number_raw) != bool(unit_name):
        raise ValueError(
            f"CSV row {row_number}: unit_number and unit_name must be provided together."
        )
    unit = None
    if unit_name:
        try:
            unit_number = int(unit_number_raw)
        except ValueError as exc:
            raise ValueError(
                f"CSV row {row_number}: unit_number must be a positive integer."
            ) from exc
        if unit_number < 1:
            raise ValueError(
                f"CSV row {row_number}: unit_number must be a positive integer."
            )
        unit = Unit.query.filter_by(
            subject_id=subject.id, unit_number=unit_number
        ).first()
        if not unit:
            unit = Unit(
                subject=subject, unit_number=unit_number, unit_name=unit_name
            )
        unit.unit_name = unit_name
        unit.description = _csv_value(row, "unit_description")
        unit.is_active = True
        db.session.add(unit)

    if topic_name:
        matching_topics = Topic.query.filter_by(
            subject_id=subject.id, topic_name=topic_name
        ).all()
        if len(matching_topics) > 1:
            raise ValueError(
                f"CSV row {row_number}: topic '{topic_name}' is ambiguous under "
                f"subject {subject_code}; resolve duplicates before importing."
            )
        topic = matching_topics[0] if matching_topics else Topic(
            subject=subject, topic_name=topic_name
        )
        topic.description = _csv_value(row, "topic_description")
        topic.is_active = True
        if unit:
            topic.unit = unit
        db.session.add(topic)
        db.session.flush()

        subtopic_name = _csv_value(row, "subtopic_name")
        if subtopic_name:
            subtopic = Subtopic.query.filter_by(
                topic=topic, subtopic_name=subtopic_name
            ).first()
            if not subtopic:
                subtopic = Subtopic(topic=topic, subtopic_name=subtopic_name)
            position_raw = _csv_value(row, "subtopic_position")
            if position_raw:
                try:
                    position = int(position_raw)
                except ValueError as exc:
                    raise ValueError(
                        f"CSV row {row_number}: subtopic_position must be a positive integer."
                    ) from exc
                if position < 1:
                    raise ValueError(
                        f"CSV row {row_number}: subtopic_position must be a positive integer."
                    )
                subtopic.position = position
            subtopic.description = _csv_value(row, "subtopic_description")
            subtopic.is_active = True
            db.session.add(subtopic)
    elif _csv_value(row, "subtopic_name"):
        raise ValueError(
            f"CSV row {row_number}: subtopic_name requires a topic_name."
        )


@curriculum_bp.route("/admin/curriculum/import", methods=["POST"])
@_require_role("admin")
def admin_curriculum_import():
    upload = request.files.get("curriculum_csv")
    if not upload or not upload.filename or not upload.filename.lower().endswith(".csv"):
        flash("Choose a CSV file to import.", "danger")
        return redirect(url_for("curriculum.admin_curriculum"))

    content = upload.stream.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        flash("CSV file exceeds the 5 MB limit.", "danger")
        return redirect(url_for("curriculum.admin_curriculum"))
    try:
        decoded = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(decoded))
        required_headers = {
            "course_code",
            "course_name",
            "branch_code",
            "branch_name",
            "university_code",
            "university_name",
            "scheme_code",
            "scheme_name",
            "source_reference",
            "semester_number",
            "subject_code",
            "subject_name",
            "topic_name",
            "topic_description",
            "subject_description",
        }
        if not reader.fieldnames or not required_headers.issubset(reader.fieldnames):
            raise ValueError(
                "CSV headers must include: " + ", ".join(sorted(required_headers))
            )
        count = 0
        for row_number, row in enumerate(reader, start=2):
            _upsert_curriculum_csv_row(row, row_number)
            count += 1
        if count == 0:
            raise ValueError("CSV contains no curriculum rows.")
        _log_activity(_current_user().id, f"Imported {count} curriculum CSV rows.")
        db.session.commit()
    except (UnicodeDecodeError, csv.Error, ValueError) as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(url_for("curriculum.admin_curriculum"))
    except IntegrityError:
        db.session.rollback()
        flash(
            "Import violates a curriculum uniqueness or relationship constraint; "
            "no rows were imported.",
            "danger",
        )
        return redirect(url_for("curriculum.admin_curriculum"))

    flash(f"Imported or updated {count} verified curriculum rows.", "success")
    return redirect(url_for("curriculum.admin_curriculum"))


def _validate_question_form(form):
    subject = db.session.get(Subject, form.get("subject_id", type=int))
    topic = db.session.get(Topic, form.get("topic_id", type=int))
    if (
        not subject
        or subject.user_id is not None
        or subject.semester_id is None
        or not subject.is_active
    ):
        raise ValueError("Choose an active shared curriculum subject.")
    if (
        not topic
        or topic.subject_id != subject.id
        or not topic.is_active
    ):
        raise ValueError("Choose an active topic belonging to that subject.")

    values = {
        "question_text": _required_text(form, "question_text", "Question text", 10000),
        "option_a": _required_text(form, "option_a", "Option A", 2000),
        "option_b": _required_text(form, "option_b", "Option B", 2000),
        "option_c": _required_text(form, "option_c", "Option C", 2000),
        "option_d": _required_text(form, "option_d", "Option D", 2000),
        "explanation": form.get("explanation", "").strip(),
    }
    correct_option = form.get("correct_option", "").upper()
    difficulty = form.get("difficulty", "")
    if correct_option not in {"A", "B", "C", "D"}:
        raise ValueError("Select the correct answer from A to D.")
    if difficulty not in {"Easy", "Medium", "Hard"}:
        raise ValueError("Select a valid difficulty level.")
    try:
        marks = float(form.get("marks", ""))
    except ValueError as exc:
        raise ValueError("Marks must be a valid number.") from exc
    if not 0 < marks <= 100:
        raise ValueError("Marks must be greater than zero and at most 100.")
    values.update(
        subject=subject,
        topic=topic,
        correct_option=correct_option,
        difficulty=difficulty,
        marks=marks,
    )
    return values


@curriculum_bp.route("/admin/questions", methods=["GET", "POST"])
@_require_role("admin")
def admin_questions():
    subjects = _catalog_choices()["subjects"]
    selected_topic_id = request.args.get("topic_id", type=int)
    query = Question.query
    if selected_topic_id:
        query = query.filter_by(topic_id=selected_topic_id)
    if request.method == "POST":
        try:
            values = _validate_question_form(request.form)
            question = Question(
                subject=values["subject"],
                topic=values["topic"],
                question_text=values["question_text"],
                option_a=values["option_a"],
                option_b=values["option_b"],
                option_c=values["option_c"],
                option_d=values["option_d"],
                correct_option=values["correct_option"],
                explanation=values["explanation"],
                difficulty=values["difficulty"],
                marks=values["marks"],
            )
            db.session.add(question)
            _log_activity(_current_user().id, "Added a question-bank item.")
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        except IntegrityError:
            db.session.rollback()
            flash("Question could not be saved because its links are invalid.", "danger")
        else:
            flash("Question added to the bank.", "success")
            return redirect(url_for("curriculum.admin_questions"))
    questions = query.order_by(Question.created_at.desc(), Question.id.desc()).all()
    return render_template(
        "admin/questions.html",
        questions=questions,
        subjects=subjects,
        topics=Topic.query.join(Subject)
        .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
        .order_by(Topic.topic_name)
        .all(),
        selected_topic_id=selected_topic_id,
    )


@curriculum_bp.route(
    "/admin/questions/<int:question_id>/edit", methods=["GET", "POST"]
)
@_require_role("admin")
def admin_question_edit(question_id):
    question = db.session.get(Question, question_id)
    if not question:
        abort(404)
    if request.method == "POST":
        try:
            values = _validate_question_form(request.form)
            question.subject = values["subject"]
            question.topic = values["topic"]
            question.question_text = values["question_text"]
            question.option_a = values["option_a"]
            question.option_b = values["option_b"]
            question.option_c = values["option_c"]
            question.option_d = values["option_d"]
            question.correct_option = values["correct_option"]
            question.explanation = values["explanation"]
            question.difficulty = values["difficulty"]
            question.marks = values["marks"]
            _log_activity(_current_user().id, f"Edited question #{question.id}.")
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        except IntegrityError:
            db.session.rollback()
            flash("Question could not be saved because its links are invalid.", "danger")
        else:
            flash("Question updated.", "success")
            return redirect(url_for("curriculum.admin_questions"))
    return render_template(
        "admin/question_form.html",
        question=question,
        subjects=_catalog_choices()["subjects"],
        topics=Topic.query.join(Subject)
        .filter(Subject.user_id.is_(None), Subject.semester_id.isnot(None))
        .order_by(Topic.topic_name)
        .all(),
    )


@curriculum_bp.route(
    "/admin/questions/<int:question_id>/deactivate", methods=["POST"]
)
@_require_role("admin")
def admin_question_deactivate(question_id):
    question = db.session.get(Question, question_id)
    if not question:
        abort(404)
    question.is_active = False
    _log_activity(_current_user().id, f"Deactivated question #{question.id}.")
    db.session.commit()
    flash("Question deactivated; saved assessment history was retained.", "success")
    return redirect(url_for("curriculum.admin_questions"))


def _can_access_attempt(user, attempt):
    return user.is_admin or attempt.user_id == user.id


def _complete_quiz_attempt(attempt):
    if attempt.attempt_status == "completed":
        return
    total = 0.0
    awarded = 0.0
    for answer in attempt.answers:
        correct = answer.selected_option == answer.correct_option
        answer.is_correct = correct
        answer.marks_awarded = answer.marks_possible if correct else 0.0
        total += answer.marks_possible
        awarded += answer.marks_awarded
    if total <= 0:
        raise ValueError("Quiz attempt has no valid question snapshots.")
    attempt.total_marks = total
    attempt.marks_obtained = awarded
    attempt.percentage = Assessment.compute_percentage(awarded, total)
    attempt.assessment_date = date.today()
    attempt.attempt_status = "completed"
    db.session.commit()
    run_user_analysis(attempt.user_id, notify=True)
    sync_recommendations_for_user(attempt.user_id)


@curriculum_bp.route("/topics/<int:topic_id>/quiz", methods=["GET", "POST"])
@_require_role("student")
def quiz_start(topic_id):
    user = _current_user()
    topic = db.session.get(Topic, topic_id)
    if (
        not topic
        or not topic.is_active
        or not student_can_access_subject(user.id, topic.subject)
    ):
        abort(404)
    questions_query = Question.query.filter_by(
        topic_id=topic.id, is_active=True
    )
    available_count = questions_query.count()
    if request.method == "POST":
        question_count = request.form.get("question_count", type=int)
        duration_minutes = request.form.get("duration_minutes", type=int)
        if not question_count or not 1 <= question_count <= 50:
            flash("Question count must be between 1 and 50.", "danger")
        elif not duration_minutes or not 1 <= duration_minutes <= 180:
            flash("Quiz duration must be between 1 and 180 minutes.", "danger")
        elif question_count > available_count:
            flash(
                f"Only {available_count} active questions are available for this topic.",
                "danger",
            )
        else:
            questions = questions_query.order_by(func.random()).limit(question_count).all()
            now = utc_now()
            attempt = Assessment(
                assessment_name=f"{topic.topic_name} Topic Quiz",
                subject_id=topic.subject_id,
                topic_id=topic.id,
                user_id=user.id,
                marks_obtained=0,
                total_marks=sum(question.marks for question in questions),
                percentage=0,
                assessment_date=date.today(),
                assessment_type="quiz",
                attempt_status="in_progress",
                started_at=now,
                expires_at=now + timedelta(minutes=duration_minutes),
                duration_seconds=duration_minutes * 60,
                question_count=len(questions),
            )
            db.session.add(attempt)
            db.session.flush()
            for question in questions:
                db.session.add(
                    StudentAnswer(
                        assessment=attempt,
                        question=question,
                        question_text=question.question_text,
                        option_a=question.option_a,
                        option_b=question.option_b,
                        option_c=question.option_c,
                        option_d=question.option_d,
                        correct_option=question.correct_option,
                        explanation=question.explanation,
                        marks_possible=question.marks,
                    )
                )
            _log_activity(user.id, f"Started topic quiz for {topic.topic_name}.")
            db.session.commit()
            return redirect(
                url_for("curriculum.quiz_attempt", assessment_id=attempt.id)
            )
    return render_template(
        "curriculum/quiz_start.html",
        topic=topic,
        available_count=available_count,
    )


@curriculum_bp.route("/quiz/<int:assessment_id>", methods=["GET"])
@_require_role("student")
def quiz_attempt(assessment_id):
    user = _current_user()
    attempt = db.session.get(Assessment, assessment_id)
    if not attempt or attempt.assessment_type != "quiz" or not _can_access_attempt(user, attempt):
        abort(404)
    if attempt.attempt_status == "completed":
        return redirect(url_for("curriculum.quiz_result", assessment_id=attempt.id))
    if utc_now() >= attempt.expires_at:
        _complete_quiz_attempt(attempt)
        return redirect(url_for("curriculum.quiz_result", assessment_id=attempt.id))

    questions = [
        {
            "answer_id": answer.id,
            "question_text": answer.question_text,
            "options": [
                ("A", answer.option_a),
                ("B", answer.option_b),
                ("C", answer.option_c),
                ("D", answer.option_d),
            ],
            "selected_option": answer.selected_option,
        }
        for answer in attempt.answers
    ]
    return render_template(
        "curriculum/quiz_attempt.html",
        attempt=attempt,
        questions=questions,
        remaining_seconds=max(0, int((attempt.expires_at - utc_now()).total_seconds())),
    )


@curriculum_bp.route("/quiz/<int:assessment_id>/answer", methods=["POST"])
@_require_role("student")
def quiz_save_answer(assessment_id):
    user = _current_user()
    attempt = db.session.get(Assessment, assessment_id)
    if not attempt or attempt.assessment_type != "quiz" or not _can_access_attempt(user, attempt):
        abort(404)
    if attempt.attempt_status != "in_progress" or utc_now() >= attempt.expires_at:
        return jsonify({"error": "Quiz time has expired."}), 410
    answer = db.session.get(StudentAnswer, request.form.get("answer_id", type=int))
    option = request.form.get("selected_option", "").upper()
    if not answer or answer.assessment_id != attempt.id:
        return jsonify({"error": "Invalid quiz question."}), 400
    if option not in {"A", "B", "C", "D"}:
        return jsonify({"error": "Choose a valid answer option."}), 400
    answer.selected_option = option
    db.session.commit()
    return jsonify({"saved": True})


@curriculum_bp.route("/quiz/<int:assessment_id>/submit", methods=["POST"])
@_require_role("student")
def quiz_submit(assessment_id):
    user = _current_user()
    attempt = db.session.get(Assessment, assessment_id)
    if not attempt or attempt.assessment_type != "quiz" or not _can_access_attempt(user, attempt):
        abort(404)
    if attempt.attempt_status == "in_progress":
        _complete_quiz_attempt(attempt)
        _log_activity(user.id, f"Completed topic quiz #{attempt.id}.")
        db.session.commit()
    return redirect(url_for("curriculum.quiz_result", assessment_id=attempt.id))


@curriculum_bp.route("/quiz/<int:assessment_id>/result")
@_require_role("student")
def quiz_result(assessment_id):
    user = _current_user()
    attempt = db.session.get(Assessment, assessment_id)
    if (
        not attempt
        or attempt.assessment_type != "quiz"
        or attempt.attempt_status != "completed"
        or not _can_access_attempt(user, attempt)
    ):
        abort(404)
    return render_template("curriculum/quiz_result.html", attempt=attempt)
