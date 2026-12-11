"""PDF (ReportLab) and CSV report generation service."""

import csv
import io
from datetime import datetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_performance_pdf(user, analytics_summary: dict, recommendations: list) -> io.BytesIO:
    """Build a multi-section academic performance & weakness report PDF in memory."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.6 * inch,
        leftMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontSize=18,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=6,
    )
    section_style = ParagraphStyle(
        "SectionHeader",
        parent=styles["Heading2"],
        fontSize=13,
        textColor=colors.HexColor("#4F46E5"),
        spaceBefore=14,
        spaceAfter=6,
    )
    normal_style = styles["Normal"]

    elements = []
    elements.append(Paragraph("AI Study Weakness Analyser — Academic Report", title_style))
    elements.append(
        Paragraph(
            f"Student: <b>{user.name}</b> ({user.email}) &nbsp;|&nbsp; "
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            normal_style,
        )
    )
    elements.append(Spacer(1, 12))

    # 1. Executive Summary Table
    elements.append(Paragraph("1. Overall Academic Summary", section_style))
    summary_data = [
        ["Metric", "Value", "Metric", "Value"],
        [
            "Total Subjects",
            str(analytics_summary["total_subjects"]),
            "Overall Average",
            f"{analytics_summary['overall_average']}% ({analytics_summary['overall_status']})",
        ],
        [
            "Total Topics",
            str(analytics_summary["total_topics"]),
            "Strong Topics (80%+)",
            str(analytics_summary["strong_count"]),
        ],
        [
            "Total Assessments",
            str(analytics_summary["total_assessments"]),
            "Average / Weak Topics",
            f"{analytics_summary['average_count']} Avg / {analytics_summary['weak_count']} Weak",
        ],
    ]
    summary_table = Table(summary_data, colWidths=[1.6 * inch, 1.8 * inch, 1.8 * inch, 2.0 * inch])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4F46E5")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F8FAFC")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(summary_table)

    # 2. Subject-wise Performance
    elements.append(Paragraph("2. Subject-Wise Performance", section_style))
    subj_rows = [["Subject", "Code", "Topics", "Assessments", "Avg %", "Status"]]
    for item in analytics_summary["subject_insights"]:
        avg_str = f"{item['average_percentage']}%" if item["average_percentage"] is not None else "N/A"
        subj_rows.append(
            [
                item["subject"].subject_name[:28],
                item["subject"].subject_code,
                str(item["topic_count"]),
                str(item["assessment_count"]),
                avg_str,
                item["performance_status"],
            ]
        )
    if len(subj_rows) == 1:
        subj_rows.append(["No subjects recorded", "-", "0", "0", "-", "-"])

    subj_table = Table(
        subj_rows, colWidths=[2.1 * inch, 0.9 * inch, 0.7 * inch, 1.0 * inch, 0.9 * inch, 1.6 * inch]
    )
    subj_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(subj_table)

    # 3. Topic Weakness Breakdown
    elements.append(Paragraph("3. Topic-Wise Weakness Analysis", section_style))
    topic_rows = [["Topic", "Subject", "Avg %", "Status", "Weakness", "Trend"]]
    for item in analytics_summary["topic_insights"]:
        avg_str = f"{item['average_percentage']}%" if item["average_percentage"] is not None else "N/A"
        topic_rows.append(
            [
                item["topic"].topic_name[:26],
                item["subject"].subject_code,
                avg_str,
                item["performance_status"],
                item["weakness_level"],
                item["trend"],
            ]
        )
    if len(topic_rows) == 1:
        topic_rows.append(["No topics recorded", "-", "-", "-", "-", "-"])

    topic_table = Table(
        topic_rows, colWidths=[2.1 * inch, 0.9 * inch, 0.8 * inch, 1.1 * inch, 1.1 * inch, 1.2 * inch]
    )
    topic_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(topic_table)

    # 4. Personalized Recommendations
    elements.append(Paragraph("4. Personalized Study Recommendations", section_style))
    if recommendations:
        for rec in recommendations[:10]:
            topic_name = rec.topic.topic_name if rec.topic else "Topic"
            elements.append(
                Paragraph(
                    f"<b>[{rec.priority}] {topic_name} ({rec.status}):</b> {rec.recommendation_text}",
                    normal_style,
                )
            )
            elements.append(Spacer(1, 5))
    else:
        elements.append(
            Paragraph("Add assessments to receive personalized study recommendations.", normal_style)
        )

    doc.build(elements)
    buffer.seek(0)
    return buffer


def generate_assessments_csv(assessments: list) -> str:
    """Export assessment records to CSV string."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Assessment Name",
            "Subject Code",
            "Subject Name",
            "Topic",
            "Marks Obtained",
            "Total Marks",
            "Percentage (%)",
            "Assessment Date",
            "Remarks",
        ]
    )
    for item in assessments:
        writer.writerow(
            [
                item.id,
                item.assessment_name,
                item.subject.subject_code if item.subject else "",
                item.subject.subject_name if item.subject else "",
                item.topic.topic_name if item.topic else "",
                item.marks_obtained,
                item.total_marks,
                item.percentage,
                item.assessment_date.isoformat() if item.assessment_date else "",
                item.remarks or "",
            ]
        )
    return output.getvalue()
