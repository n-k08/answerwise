from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


def make_report(sheet, exam):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=(595, 842), rightMargin=45, leftMargin=45)
    styles = getSampleStyleSheet()
    story = []

    def paragraph(text, style='BodyText'):
        story.append(Paragraph(escape(str(text)).replace('\n', '<br/>'), styles[style]))
        story.append(Spacer(1, 9))

    paragraph('Answerwise / Evaluation report', 'Title')
    paragraph(exam['title'], 'Heading1')
    paragraph(f"{exam['subject']} | {exam['class_name']}")
    paragraph(f"Student: {sheet['student_name']} | ID: {sheet.get('student_id') or 'Not provided'}")
    approved = sheet['status'] == 'approved'
    paragraph('TEACHER APPROVED' if approved else 'PROVISIONAL — awaiting teacher review', 'Heading2')
    final_marks = sheet.get('approved_marks', {}) if approved else {}
    evaluations = {e['number']: e for e in sheet.get('evaluations', [])}
    rows = [['Question', 'Awarded', 'Maximum']]
    for q in exam['questions']:
        result = evaluations.get(q['number'], {})
        value = final_marks.get(q['number'], result.get('marks', 'Pending'))
        rows.append([q['number'], str(value), str(q['max_marks'])])
    table = Table(rows, colWidths=[270, 105, 105], repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f766e')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('BOTTOMPADDING', (0, 0), (-1, -1), 10), ('TOPPADDING', (0, 0), (-1, -1), 10), ('LINEBELOW', (0, 1), (-1, -1), .4, colors.HexColor('#dddddd'))]))
    story.extend([table, Spacer(1, .25 * inch)])
    for q in exam['questions']:
        result = evaluations.get(q['number'])
        paragraph(f"Q{q['number']}. {q['text']}", 'Heading2')
        if not result:
            paragraph('Evaluation pending.')
            continue
        paragraph(result['feedback'])
        for c in result['criteria']:
            paragraph(f"{q['rubric'][c['index']]['description']}: {c['marks']} marks. {c['reason']}")
        for key, label in [('correct_concepts', 'Demonstrated'), ('missing_concepts', 'Missing'), ('incorrect_statements', 'Factual concerns')]:
            paragraph(f"{label}: " + ('; '.join(result[key]) or 'None identified'))
    if approved:
        paragraph('Teacher note: ' + sheet.get('approval_note', ''))
        paragraph('Approved at: ' + sheet.get('approved_at', ''))
    paragraph('AI assistance is subject to teacher judgment. Recognition probabilities are uncalibrated and do not measure correctness.')
    doc.build(story)
    return output.getvalue()
