# AI Study Weakness Analyser

A professional academic performance analytics web application built with **Python**, **Flask**, **Flask-SQLAlchemy**, **SQLite**, **Jinja2**, **Bootstrap 5**, **Chart.js**, **ReportLab**, and **Vanilla JavaScript**.

## Features
- **Authentication & Role-Based Access Control:** Secure password hashing, session management, Student & Admin roles, and strict per-student data isolation.
- **Subject, Topic & Assessment CRUD:** Cascading subject-topic selection, automatic percentage calculation, and strict input validation.
- **AI Weakness Detection Engine:** Classifies topics into Strong (`75–100%`), Average (`50–74%`), and Weak (`<50%`), detects repeatedly low-scoring topics, and flags declining vs. improving trends.
- **Personalized Recommendations & AI Study Assistant:** Priority-ordered study tips, simplified explanations, practice prompts, and optional server-side Google Gemini API integration.
- **Smart Study Planner & Progress Tracking:** Auto-schedules weak-topic revision sessions and tracks topic completion percentages.
- **Reports & Exports:** Interactive performance reports, ReportLab PDF export, and CSV assessment export.
- **Admin Dashboard:** Monitor student summaries, toggle account statuses, manage subjects/topics, and inspect system activity logs.

## Optional Demo Accounts
- **Student:** `aarav@student.local` / `Student@123`
- **Student 2:** `maya@student.local` / `Student@123`
- **Admin:** `admin@studyai.local` / `Admin@123`

Demo records are not created by default. To seed them into an empty development
database, explicitly set `$env:AUTO_SEED_DEMO_DATA = "true"` before starting the app.

## Running on Windows (VS Code PowerShell)
```powershell
cd AI_Study_Weakness_Analyser
python -m pip install -r requirements.txt
$env:SECRET_KEY = "replace-with-secure-key"
# Optional outbound email delivery (Gmail SMTP example; recipients may use any email domain):
# $env:MAIL_USERNAME = "your-account@gmail.com"
# $env:MAIL_PASSWORD = "your-google-app-password"
# $env:MAIL_DEFAULT_SENDER = "your-account@gmail.com"
# Optional Gemini API integration:
# $env:GEMINI_API_KEY = "your-google-gemini-api-key"
python -m flask --app app db-safe-upgrade
python app.py
```

Database schema changes are managed with Flask-Migrate; the application no longer
creates or alters production tables during startup. `db-safe-upgrade` backs up a
file-backed SQLite database to `instance/backups/`, verifies the backup, and then
applies pending migrations. Demo-data seeding is disabled by default; keep
`$env:AUTO_SEED_DEMO_DATA = "false"` when upgrading an existing database. The baseline
revision adopts a complete existing schema without recreating it; on a fresh database
it creates the legacy schema before applying later revisions.

The safe upgrade adds the programme names requested in the catalogue brief, the
provided engineering branches, and broad editable specialization suggestions for
other programme types. These suggestions are not guaranteed to be offered by every
university. It also configures the official VTU B.E. CSE 2022 and 2025 scheme
metadata and eight selectable semester terms for each scheme. The records include
the scheme year, official source references, and a **Partially Available** status;
no subject or topic syllabus text is seeded. This allows verified course enrollment
while clearly identifying that detailed curriculum import is still pending.
Other university, regulation, subject, unit, topic, and subtopic mappings must be
added from verified sources through **Admin Dashboard → Curriculum Catalog**. The
existing `student_enrollments` history is the academic profile record; a duplicate
profile table is intentionally not introduced. Students can add missing courses
and optional branches directly from Academic Profile; administrators manage their
verified university schemes and semester offerings.

CSV import requires the following UTF-8 headers, including `source_reference` with
the official regulation/syllabus source (one row per subject/topic; leave topic
fields blank when importing a subject without a topic). Additional fields are optional
and allow category, source document metadata, availability status, term-system,
unit, and subtopic data:

```csv
course_code,course_name,course_category,branch_code,branch_name,university_code,university_name,scheme_code,scheme_name,source_reference,source_title,academic_year,curriculum_status,term_structure,terms_per_year,total_terms,semester_number,term_name,subject_code,subject_name,subject_description,unit_number,unit_name,unit_description,topic_name,topic_description,subtopic_name,subtopic_description,subtopic_position
```

Supported term structures are `semester`, `annual`, and `custom`; each syllabus
scheme has its own term count and belongs to a university/version. Add the official
syllabus document title or URL to the scheme's source reference so imported curriculum
data remains traceable; the source reference is searchable in admin catalogue
management and can be supplied as the optional `source_reference` CSV column.
Searchable
dependent selections keep branches, terms, subjects, and topics scoped to their
parents. Assessment records are protected by both application validation and a
database constraint that requires the selected topic to belong to the selected
subject. Rows update matching catalog entries; omitted rows are retained. The
`db-safe-upgrade` command backs up the SQLite database before schema changes and
adds only missing built-in programme/branch options and the VTU CSE 2022/2025
scheme-term options.

Students can add a missing university from Academic Profile. University names are
matched case-insensitively and protected by a normalized unique database index.
Adding a university or course does not fabricate a scheme or semester offering;
administrators must add the university's actual scheme and branch/semester offerings
before an enrollment can be saved. Students can still save valid enrollment details
when the scheme has no imported subjects or topics; the profile displays the current
curriculum availability status. The semester field offers Semester 1–8 defaults and
active scheme terms, accepts custom term labels, and stores custom terms under the
selected branch and scheme so they remain available after logout.

When SMTP is configured, newly registered students receive a 6-digit email verification code and must verify it before signing in. Codes expire after 10 minutes, allow 5 attempts, and can be resent after 60 seconds. Users can also request password reset links via the Forgot Password page.
Open `http://127.0.0.1:5000` in your browser.

## Running Automated Tests
```powershell
python -m pytest -v
```
