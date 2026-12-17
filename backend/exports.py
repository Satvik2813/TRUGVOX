"""Local privacy preview and real XLSX/PDF downloads."""
import io
import json
from datetime import datetime, timezone
from html import escape
from fastapi import Depends, HTTPException
from fastapi.responses import Response
from backend.privacy import redact

def register_exports(app, db, auth):
    def records(redacted):
        with db() as c:
            rows = c.execute('SELECT * FROM visible_complaints ORDER BY created').fetchall()
        for r in rows:
            p = json.loads(r['payload'])
            text = redact(p['text'])['text'] if redacted else p['text']
            yield [r['id'], p['store_id'] or '', p['region'] or '', p['channel'], text, r['status'],
                   datetime.fromtimestamp(r['created'], timezone.utc).isoformat()]

    @app.get('/api/v1/complaints/{cid}/privacy', dependencies=[Depends(auth)])
    def privacy(cid: str):
        with db() as c:
            r = c.execute('SELECT payload FROM visible_complaints WHERE id=?', (cid,)).fetchone()
        if not r:
            raise HTTPException(404, 'Complaint not found')
        return redact(json.loads(r['payload'])['text'])

    @app.get('/api/v1/reports/complaints.xlsx', dependencies=[Depends(auth)])
    def xlsx(redacted: bool = True):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        book = Workbook()
        sheet = book.active
        sheet.title = 'Complaints'
        sheet.append(['Complaint UUID', 'Store', 'Region', 'Channel', 'Original text' if not redacted else 'Redacted text', 'Status', 'Received UTC'])
        for row in records(redacted):
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                # Explicit string type prevents formula evaluation without changing evidence text.
                cell.data_type = 's'
                cell.alignment = Alignment(vertical='top', wrap_text=True)
        for cell in sheet[1]:
            cell.font = Font(color='FFFFFF', bold=True)
            cell.fill = PatternFill('solid', fgColor='152238')
        for col, width in [('A', 40), ('B', 18), ('C', 18), ('D', 18), ('E', 80), ('F', 25), ('G', 30)]:
            sheet.column_dimensions[col].width = width
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        stream = io.BytesIO()
        book.save(stream)
        return Response(stream.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': 'attachment; filename=trugvox-complaints.xlsx'})

    @app.get('/api/v1/reports/complaints.pdf', dependencies=[Depends(auth)])
    def pdf(redacted: bool = True):
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from pathlib import Path
        import reportlab
        if 'TrugvoxVera' not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont('TrugvoxVera', str(Path(reportlab.__file__).parent / 'fonts' / 'Vera.ttf')))
        styles = getSampleStyleSheet()
        for style in styles.byName.values():
            style.fontName = 'TrugvoxVera'
        story = [Paragraph('TRUGVOX — complaint evidence report', styles['Title']),
                 Paragraph('Pattern redaction enabled' if redacted else 'Contains original private evidence', styles['Normal'])]
        rows = list(records(redacted))
        glyphs = pdfmetrics.getFont('TrugvoxVera').face.charToGlyph
        if any(ord(ch) not in glyphs for row in rows for value in row for ch in value if not ch.isspace()):
            raise HTTPException(422, 'PDF font does not cover some characters; export XLSX to preserve the full original text')
        story.append(Paragraph(f'{len(rows)} stored complaints. No AI classifications inferred.', styles['Normal']))
        for row in rows:
            story.extend([Spacer(1, 12), Paragraph(escape(f'{row[1]} / {row[2]} / {row[5]}'), styles['Heading3']),
                          Paragraph(escape(row[0]), styles['Normal']),
                          Paragraph(escape(row[4]).replace('\n', '<br/>'), styles['BodyText'])])
        stream = io.BytesIO()
        SimpleDocTemplate(stream, pagesize=A4, title='TRUGVOX evidence report').build(story)
        return Response(stream.getvalue(), media_type='application/pdf',
                        headers={'Content-Disposition': 'attachment; filename=trugvox-evidence.pdf'})
