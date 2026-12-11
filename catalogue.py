"""Seed programme and editable specialization starting options."""

from models import Branch, Course, Scheme, Semester, University, db


PROGRAMMES = (
    ("BE", "B.E.", "Undergraduate"),
    ("BTECH", "B.Tech", "Undergraduate"),
    ("BCA", "BCA", "Undergraduate"),
    ("BSC", "B.Sc.", "Undergraduate"),
    ("BCOM", "B.Com.", "Undergraduate"),
    ("BBA", "BBA", "Undergraduate"),
    ("BA", "BA", "Undergraduate"),
    ("BPHARM", "B.Pharm.", "Undergraduate"),
    ("BARCH", "B.Arch.", "Undergraduate"),
    ("BDES", "B.Des.", "Undergraduate"),
    ("BSW", "BSW", "Undergraduate"),
    ("BVOC", "B.Voc.", "Undergraduate"),
    ("LLB", "LLB", "Undergraduate"),
    ("MBBS", "MBBS", "Undergraduate"),
    ("BDS", "BDS", "Undergraduate"),
    ("BSC-NURSING", "B.Sc. Nursing", "Undergraduate"),
    ("BPT", "BPT", "Undergraduate"),
    ("BHM", "BHM", "Undergraduate"),
    ("ME", "M.E.", "Postgraduate"),
    ("MTECH", "M.Tech", "Postgraduate"),
    ("MCA", "MCA", "Postgraduate"),
    ("MSC", "M.Sc.", "Postgraduate"),
    ("MCOM", "M.Com.", "Postgraduate"),
    ("MBA", "MBA", "Postgraduate"),
    ("MA", "MA", "Postgraduate"),
    ("MPHARM", "M.Pharm.", "Postgraduate"),
    ("MARCH", "M.Arch.", "Postgraduate"),
    ("LLM", "LLM", "Postgraduate"),
    ("MSW", "MSW", "Postgraduate"),
    ("MD", "MD", "Postgraduate"),
    ("MS", "MS", "Postgraduate"),
    ("MPT", "MPT", "Postgraduate"),
    ("DIP-CS", "Diploma in Computer Science", "Diploma"),
    ("DIP-IT", "Diploma in Information Technology", "Diploma"),
    ("DIP-EC", "Diploma in Electronics", "Diploma"),
    ("DIP-EE", "Diploma in Electrical Engineering", "Diploma"),
    ("DIP-ME", "Diploma in Mechanical Engineering", "Diploma"),
    ("DIP-CE", "Diploma in Civil Engineering", "Diploma"),
    ("DIP-AUTO", "Diploma in Automobile Engineering", "Diploma"),
    ("DIP-PHARM", "Diploma in Pharmacy", "Diploma"),
)

ENGINEERING_BRANCHES = (
    ("CSE", "Computer Science and Engineering"),
    ("ISE", "Information Science and Engineering"),
    ("AIML", "Artificial Intelligence and Machine Learning"),
    ("AIDS", "Artificial Intelligence and Data Science"),
    ("DS", "Data Science"),
    ("CY", "Cyber Security"),
    ("CSBS", "Computer Science and Business Systems"),
    ("ECE", "Electronics and Communication Engineering"),
    ("EEE", "Electrical and Electronics Engineering"),
    ("MECH", "Mechanical Engineering"),
    ("CIVIL", "Civil Engineering"),
    ("BIOTECH", "Biotechnology"),
    ("CHEM", "Chemical Engineering"),
    ("AERO", "Aerospace Engineering"),
    ("AUTO", "Automobile Engineering"),
    ("MTR", "Mechatronics"),
    ("ROBO", "Robotics and Automation"),
)

PROGRAMME_SPECIALIZATIONS = {
    "BCA": (
        ("GENERAL", "General"),
        ("AIML", "Artificial Intelligence and Machine Learning"),
        ("CYBER", "Cyber Security"),
        ("DATA", "Data Science"),
        ("CLOUD", "Cloud Computing"),
    ),
    "BSC": (
        ("GENERAL", "General"),
        ("CS", "Computer Science"),
        ("IT", "Information Technology"),
        ("MATH", "Mathematics"),
        ("PHYS", "Physics"),
        ("CHEM", "Chemistry"),
        ("BIO", "Biology"),
        ("STAT", "Statistics"),
        ("DATA", "Data Science"),
    ),
    "BCOM": (
        ("GENERAL", "General"),
        ("ACCT", "Accounting and Finance"),
        ("BANK", "Banking and Insurance"),
        ("TAX", "Taxation"),
        ("ANALYTICS", "Business Analytics"),
    ),
    "BBA": (
        ("GENERAL", "General"),
        ("FIN", "Finance"),
        ("MKT", "Marketing"),
        ("HR", "Human Resources"),
        ("OPS", "Operations"),
        ("ANALYTICS", "Business Analytics"),
        ("ENT", "Entrepreneurship"),
    ),
    "BA": (
        ("GENERAL", "General"),
        ("ENG", "English"),
        ("ECON", "Economics"),
        ("HIST", "History"),
        ("POLSCI", "Political Science"),
        ("PSY", "Psychology"),
        ("SOC", "Sociology"),
    ),
    "BARCH": (
        ("GENERAL", "General"),
        ("URBAN", "Urban Design"),
        ("LAND", "Landscape Architecture"),
        ("INTERIOR", "Interior Architecture"),
    ),
    "BDES": (
        ("GENERAL", "General"),
        ("COMM", "Communication Design"),
        ("PRODUCT", "Product Design"),
        ("FASHION", "Fashion Design"),
        ("INTERACTION", "Interaction Design"),
    ),
    "BSW": (
        ("GENERAL", "General"),
        ("COMMUNITY", "Community Development"),
        ("MEDICAL", "Medical and Psychiatric Social Work"),
        ("CHILD", "Family and Child Welfare"),
    ),
    "BVOC": (
        ("GENERAL", "General"),
        ("IT", "Information Technology"),
        ("RETAIL", "Retail Management"),
        ("HEALTH", "Healthcare"),
        ("TOURISM", "Tourism and Hospitality"),
    ),
    "BHM": (
        ("GENERAL", "General"),
        ("HOTEL", "Hotel Operations"),
        ("FOOD", "Food Production"),
        ("FRONT", "Front Office"),
        ("HOSPITALITY", "Hospitality Management"),
    ),
    "MCA": (
        ("GENERAL", "General"),
        ("AIML", "Artificial Intelligence and Machine Learning"),
        ("DATA", "Data Science"),
        ("CYBER", "Cyber Security"),
        ("CLOUD", "Cloud Computing"),
    ),
    "MSC": (
        ("GENERAL", "General"),
        ("CS", "Computer Science"),
        ("DATA", "Data Science"),
        ("MATH", "Mathematics"),
        ("PHYS", "Physics"),
        ("CHEM", "Chemistry"),
        ("STAT", "Statistics"),
        ("BIO", "Biology"),
    ),
    "MCOM": (
        ("GENERAL", "General"),
        ("ACCT", "Accounting"),
        ("FIN", "Finance"),
        ("TAX", "Taxation"),
        ("BANK", "Banking"),
    ),
    "MBA": (
        ("GENERAL", "General"),
        ("FIN", "Finance"),
        ("MKT", "Marketing"),
        ("HR", "Human Resources"),
        ("OPS", "Operations"),
        ("ANALYTICS", "Business Analytics"),
        ("INTERNATIONAL", "International Business"),
        ("ENT", "Entrepreneurship"),
    ),
    "MA": (
        ("GENERAL", "General"),
        ("ENG", "English"),
        ("ECON", "Economics"),
        ("HIST", "History"),
        ("POLSCI", "Political Science"),
        ("PSY", "Psychology"),
        ("SOC", "Sociology"),
    ),
    "MPHARM": (
        ("GENERAL", "General"),
        ("PHARMACEUTICS", "Pharmaceutics"),
        ("PHARMACOLOGY", "Pharmacology"),
        ("PHARM-CHEM", "Pharmaceutical Chemistry"),
        ("PHARMACOGNOSY", "Pharmacognosy"),
        ("QUALITY", "Quality Assurance"),
    ),
    "MARCH": (
        ("GENERAL", "General"),
        ("URBAN", "Urban Design"),
        ("LAND", "Landscape Architecture"),
        ("INTERIOR", "Interior Architecture"),
    ),
    "LLM": (
        ("GENERAL", "General"),
        ("CONSTITUTIONAL", "Constitutional Law"),
        ("CORPORATE", "Corporate Law"),
        ("CRIMINAL", "Criminal Law"),
        ("INTERNATIONAL", "International Law"),
    ),
    "MSW": (
        ("GENERAL", "General"),
        ("COMMUNITY", "Community Development"),
        ("MEDICAL", "Medical Social Work"),
        ("HR", "Human Resources"),
    ),
    "MD": (
        ("GENERAL", "General"),
        ("MEDICINE", "General Medicine"),
        ("PEDIATRICS", "Pediatrics"),
        ("RADIOLOGY", "Radiodiagnosis"),
        ("DERM", "Dermatology"),
        ("ANESTHESIA", "Anesthesiology"),
        ("PATHOLOGY", "Pathology"),
        ("COMMUNITY", "Community Medicine"),
    ),
    "MS": (
        ("GENERAL", "General"),
        ("SURGERY", "General Surgery"),
        ("ORTHO", "Orthopedics"),
        ("ENT", "Otorhinolaryngology"),
        ("OPHTHALMOLOGY", "Ophthalmology"),
        ("OBG", "Obstetrics and Gynecology"),
    ),
    "MPT": (
        ("GENERAL", "General"),
        ("ORTHO", "Orthopedics"),
        ("NEURO", "Neurology"),
        ("CARDIO", "Cardiopulmonary"),
        ("SPORTS", "Sports Physiotherapy"),
    ),
}


def seed_programme_options() -> int:
    """Add missing programme and branch choices without replacing administrator data."""
    added = 0
    for code, name, category in PROGRAMMES:
        course = Course.query.filter_by(course_code=code).first()
        if course is None:
            course = Course(
                course_code=code,
                course_name=name,
                course_category=category,
                description="",
            )
            db.session.add(course)
            db.session.flush()
            added += 1
        elif course.course_category == "Other":
            course.course_category = category

        if code in {"BE", "BTECH", "ME", "MTECH"}:
            branch_options = ENGINEERING_BRANCHES
        elif code.startswith("DIP-") and code != "DIP-PHARM":
            branch_options = ((code[4:], name[len("Diploma in ") :]),)
        elif code in PROGRAMME_SPECIALIZATIONS:
            branch_options = PROGRAMME_SPECIALIZATIONS[code]
        else:
            branch_options = (("GENERAL", "General"),)

        existing_codes = {
            branch_code
            for (branch_code,) in db.session.query(Branch.branch_code).filter_by(
                course_id=course.id
            )
        }
        for branch_code, branch_name in branch_options:
            if branch_code in existing_codes:
                continue
            db.session.add(
                Branch(
                    course_id=course.id,
                    branch_code=branch_code,
                    branch_name=branch_name,
                )
            )
            added += 1

    db.session.commit()
    return added


VTU_CSE_SCHEMES = (
    {
        "code": "VTU-2022",
        "name": "2022 Scheme",
        "academic_year": "2022",
        "source_title": (
            "2022 Scheme UG Engineering syllabus, including CSE semester "
            "3 and corrected semester 4 circulars"
        ),
        "source_reference": (
            "https://vtu.ac.in/en/b-e-scheme-syllabus/; "
            "https://vtu.ac.in/2023/02/28773/; "
            "https://vtu.ac.in/2023/10/31450/; "
            "https://vtu.ac.in/2024/03/32706/"
        ),
    },
    {
        "code": "VTU-2025",
        "name": "2025 Scheme",
        "academic_year": "2025",
        "source_title": (
            "UG Engineering Scheme and Syllabus 2025, including CSE "
            "semester 3 and 4 entries"
        ),
        "source_reference": (
            "https://vtu.ac.in/en/b-e-scheme-syllabus/; "
            "https://vtu.ac.in/pdf/2025syll3to8/34csesch.pdf; "
            "https://vtu.ac.in/pdf/2025syll3to8/34cscommsyll.pdf; "
            "https://vtu.ac.in/pdf/2025syll3to8/4csesyll.pdf"
        ),
    },
)


def seed_vtu_cse_term_options() -> dict[str, int]:
    """Create only the officially listed VTU B.E. CSE scheme and term options."""
    university = University.query.filter_by(university_code="VTU").first()
    if not university:
        university = University(
            university_code="VTU",
            university_name="Visvesvaraya Technological University",
        )
        db.session.add(university)
        db.session.flush()

    course = Course.query.filter_by(course_code="BE").first()
    if not course:
        raise ValueError("The B.E. course must exist before seeding VTU CSE terms.")
    branch = Branch.query.filter_by(course_id=course.id, branch_code="CSE").first()
    if not branch:
        raise ValueError(
            "The B.E. Computer Science and Engineering branch must exist before "
            "seeding VTU terms."
        )

    schemes_added = 0
    semesters_added = 0
    for scheme_data in VTU_CSE_SCHEMES:
        scheme = Scheme.query.filter_by(
            university_id=university.id,
            scheme_code=scheme_data["code"],
        ).first()
        is_new_scheme = scheme is None
        if not scheme:
            scheme = Scheme(
                university=university,
                scheme_code=scheme_data["code"],
                scheme_name=scheme_data["name"],
            )
            db.session.add(scheme)
            db.session.flush()
            schemes_added += 1

        needs_initial_configuration = is_new_scheme or not scheme.source_title
        if not needs_initial_configuration:
            continue

        scheme.scheme_name = scheme_data["name"]
        scheme.source_title = scheme_data["source_title"]
        scheme.source_reference = scheme_data["source_reference"]
        scheme.academic_year = scheme_data["academic_year"]
        scheme.term_structure = "semester"
        scheme.terms_per_year = 2
        scheme.total_terms = 8
        if scheme.curriculum_status == "not_available":
            scheme.curriculum_status = "partially_available"
        scheme.is_active = True

        for number in range(1, 9):
            semester = Semester.query.filter_by(
                branch_id=branch.id,
                scheme_id=scheme.id,
                semester_number=number,
            ).first()
            if not semester:
                semester = Semester(
                    branch_id=branch.id,
                    scheme_id=scheme.id,
                    semester_number=number,
                )
                db.session.add(semester)
                semesters_added += 1
            semester.is_active = True

    db.session.commit()
    return {"schemes_added": schemes_added, "semesters_added": semesters_added}
