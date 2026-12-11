"""Sample/demo data seeder for initial exploration and testing."""

from datetime import date, timedelta
from models import ActivityLog, Notification, StudyPlan, Subject, Topic, Assessment, User, db
from services.analysis import run_user_analysis
from services.recommendation import sync_recommendations_for_user
from services.study_planner import recalculate_study_progress


def seed_demo_data() -> None:
    """Populate database with demo admin, students, subjects, topics, and assessments."""
    if User.query.first() is not None:
        return

    admin = User(
        name="Dr. Elena Vance",
        email="admin@studyai.local",
        role="admin",
        contact_info="+1-555-0100",
        academic_info="Academic Analytics Administrator",
        status="active",
    )
    admin.set_password("Admin@123")

    student1 = User(
        name="Aarav Sharma",
        email="aarav@student.local",
        role="student",
        contact_info="+1-555-0142",
        academic_info="B.Sc. Computer Science — Semester 4",
        status="active",
    )
    student1.set_password("Student@123")

    student2 = User(
        name="Maya Patel",
        email="maya@student.local",
        role="student",
        contact_info="+1-555-0188",
        academic_info="B.Sc. Data Science — Semester 3",
        status="active",
    )
    student2.set_password("Student@123")

    db.session.add_all([admin, student1, student2])
    db.session.flush()

    # Subjects for Student 1 (Aarav)
    sub_dsa = Subject(
        subject_name="Data Structures & Algorithms",
        subject_code="CS401",
        description="Core algorithms, trees, graphs, and dynamic programming.",
        semester="Semester 4",
        user_id=student1.id,
    )
    sub_dbms = Subject(
        subject_name="Database Management Systems",
        subject_code="CS402",
        description="Relational algebra, SQL optimization, normalization, and transactions.",
        semester="Semester 4",
        user_id=student1.id,
    )
    sub_math = Subject(
        subject_name="Probability & Statistics",
        subject_code="MA403",
        description="Random variables, distributions, hypothesis testing, and Bayes theorem.",
        semester="Semester 4",
        user_id=student1.id,
    )
    db.session.add_all([sub_dsa, sub_dbms, sub_math])
    db.session.flush()

    # Topics for Student 1
    t_dp = Topic(
        topic_name="Dynamic Programming",
        description="Memoization, tabulation, knapsack, and state transitions.",
        subject_id=sub_dsa.id,
    )
    t_graphs = Topic(
        topic_name="Graph Traversal & Shortest Paths",
        description="BFS, DFS, Dijkstra, and topological sorting.",
        subject_id=sub_dsa.id,
    )
    t_sql = Topic(
        topic_name="SQL Joins & Indexing",
        description="Complex joins, B-trees, and query execution plans.",
        subject_id=sub_dbms.id,
    )
    t_norm = Topic(
        topic_name="Database Normalization",
        description="1NF, 2NF, 3NF, BCNF, and functional dependencies.",
        subject_id=sub_dbms.id,
    )
    t_bayes = Topic(
        topic_name="Conditional Probability & Bayes",
        description="Conditional distributions and Bayesian inference.",
        subject_id=sub_math.id,
    )
    db.session.add_all([t_dp, t_graphs, t_sql, t_norm, t_bayes])
    db.session.flush()

    today = date.today()
    sample_assessments = [
        # Weak & repeatedly low topic: Dynamic Programming
        ("DP Quiz 1", sub_dsa.id, t_dp.id, 16, 40, today - timedelta(days=25), "Struggled with state transition."),
        ("DP Lab Test", sub_dsa.id, t_dp.id, 18, 50, today - timedelta(days=10), "Missed tabulation edge cases."),
        # Average & improving topic: Graph Traversal
        ("Graph Quiz 1", sub_dsa.id, t_graphs.id, 28, 50, today - timedelta(days=20), "Good BFS understanding."),
        ("Graph Mid-Term", sub_dsa.id, t_graphs.id, 35, 50, today - timedelta(days=6), "Improved Dijkstra accuracy."),
        # Strong topic: SQL Joins & Indexing
        ("SQL Assignment 1", sub_dbms.id, t_sql.id, 44, 50, today - timedelta(days=18), "Strong join queries."),
        ("SQL Practical Exam", sub_dbms.id, t_sql.id, 46, 50, today - timedelta(days=4), "Excellent indexing analysis."),
        # Declining topic: Database Normalization
        ("Normalization Quiz", sub_dbms.id, t_norm.id, 39, 50, today - timedelta(days=16), "Clear on 1NF-3NF."),
        ("Normalization Test", sub_dbms.id, t_norm.id, 24, 50, today - timedelta(days=3), "Lost marks on BCNF decomposition."),
        # Weak topic: Bayes
        ("Probability Quiz 1", sub_math.id, t_bayes.id, 19, 50, today - timedelta(days=12), "Need more practice on Bayes rule."),
    ]

    for name, sid, tid, marks, total, dt, rem in sample_assessments:
        db.session.add(
            Assessment(
                assessment_name=name,
                subject_id=sid,
                topic_id=tid,
                user_id=student1.id,
                marks_obtained=marks,
                total_marks=total,
                percentage=Assessment.compute_percentage(marks, total),
                assessment_date=dt,
                remarks=rem,
            )
        )

    # Sample study plan items for Student 1
    db.session.add_all(
        [
            StudyPlan(
                user_id=student1.id,
                topic_id=t_dp.id,
                study_date=today,
                duration=60,
                task_description="Revise knapsack DP recurrence and solve 5 bottom-up problems.",
                completion_status="In Progress",
            ),
            StudyPlan(
                user_id=student1.id,
                topic_id=t_bayes.id,
                study_date=today + timedelta(days=1),
                duration=45,
                task_description="Work through 8 conditional probability word problems.",
                completion_status="Pending",
            ),
            StudyPlan(
                user_id=student1.id,
                topic_id=t_sql.id,
                study_date=today - timedelta(days=1),
                duration=30,
                task_description="Review composite indexing rules.",
                completion_status="Completed",
            ),
        ]
    )

    # Sample data for Student 2 (Maya)
    sub_ml = Subject(
        subject_name="Machine Learning Foundations",
        subject_code="DS301",
        description="Regression, classification, evaluation metrics.",
        semester="Semester 3",
        user_id=student2.id,
    )
    db.session.add(sub_ml)
    db.session.flush()
    t_reg = Topic(
        topic_name="Linear & Logistic Regression",
        description="Gradient descent and cost functions.",
        subject_id=sub_ml.id,
    )
    db.session.add(t_reg)
    db.session.flush()
    db.session.add(
        Assessment(
            assessment_name="ML Mid-Term",
            subject_id=sub_ml.id,
            topic_id=t_reg.id,
            user_id=student2.id,
            marks_obtained=41,
            total_marks=50,
            percentage=82.0,
            assessment_date=today - timedelta(days=5),
            remarks="Solid grasp of gradient descent.",
        )
    )

    db.session.add_all(
        [
            ActivityLog(user_id=admin.id, activity="System initialized with demo academic records."),
            ActivityLog(user_id=student1.id, activity="Completed SQL indexing revision session."),
            Notification(
                user_id=student1.id,
                title="Upcoming Study Reminder",
                message="You have a 60-minute Dynamic Programming revision block scheduled today.",
                notification_type="reminder",
                is_read=False,
            ),
        ]
    )

    db.session.commit()

    # Run analytics & recommendation sync for both students
    run_user_analysis(student1.id, notify=True)
    sync_recommendations_for_user(student1.id)
    recalculate_study_progress(student1.id)

    run_user_analysis(student2.id, notify=True)
    sync_recommendations_for_user(student2.id)
    recalculate_study_progress(student2.id)
