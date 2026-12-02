"""PDF documents (prescription, invoice, discharge summary) built with fpdf2."""
import hashlib
import hmac
from datetime import datetime

from flask import current_app
from fpdf import FPDF

BRAND = (37, 99, 235)


def _t(value):
    """Core PDF fonts are Latin-1 only."""
    if value is None:
        return ''
    return str(value).replace('₹', 'Rs.').encode('latin-1', 'replace').decode('latin-1')


def signature_for(kind, obj_id):
    key = current_app.config['SECRET_KEY'].encode()
    return hmac.new(key, f'{kind}:{obj_id}'.encode(), hashlib.sha256).hexdigest()[:16]


class _Doc(FPDF):
    def __init__(self, title):
        super().__init__(format='A4')
        self.doc_title = title
        self.set_auto_page_break(True, margin=18)
        self.add_page()

    def header(self):
        self.set_font('Helvetica', 'B', 18)
        self.set_text_color(*BRAND)
        self.cell(0, 9, 'Upchaar360', new_x='LMARGIN', new_y='NEXT')
        self.set_font('Helvetica', '', 9)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, _t(self.doc_title), new_x='LMARGIN', new_y='NEXT')
        self.set_draw_color(*BRAND)
        self.line(10, self.get_y() + 2, 200, self.get_y() + 2)
        self.ln(6)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-14)
        self.set_font('Helvetica', 'I', 8)
        self.set_text_color(130, 130, 130)
        self.cell(0, 6, _t(f'Generated {datetime.now():%d %b %Y %H:%M} - page {self.page_no()}'), align='C')

    def kv(self, label, value, w=40):
        self.set_font('Helvetica', 'B', 10)
        self.cell(w, 6, _t(label))
        self.set_font('Helvetica', '', 10)
        self.multi_cell(0, 6, _t(value) or '-', new_x='LMARGIN', new_y='NEXT')

    def section(self, title):
        self.ln(3)
        self.set_font('Helvetica', 'B', 12)
        self.set_text_color(*BRAND)
        self.cell(0, 7, _t(title), new_x='LMARGIN', new_y='NEXT')
        self.set_text_color(0, 0, 0)

    def table(self, headers, rows, widths):
        self.set_font('Helvetica', 'B', 9)
        self.set_fill_color(235, 241, 255)
        for h, w in zip(headers, widths):
            self.cell(w, 7, _t(h), border=1, fill=True)
        self.ln()
        self.set_font('Helvetica', '', 9)
        for row in rows:
            for v, w in zip(row, widths):
                self.cell(w, 7, _t(v)[:60], border=1)
            self.ln()

    def output_bytes(self):
        return bytes(self.output())


def prescription_pdf(treatment, verify_url=None):
    appt = treatment.appointment
    doc, pat = appt.doctor, appt.patient
    pdf = _Doc('Prescription')
    pdf.kv('Doctor', f'{doc.full_name} - {doc.specialization}')
    pdf.kv('Qualification', doc.qualification)
    pdf.kv('Licence No.', doc.license_number)
    pdf.kv('Patient', f'{pat.full_name} (ID {pat.id})')
    pdf.kv('Age / Gender', f'{pat.age or "-"} / {pat.gender or "-"}')
    pdf.kv('Allergies', pat.allergies or 'None recorded')
    pdf.kv('Visit date', f'{appt.appointment_date} {appt.appointment_time}')
    vitals = []
    if treatment.bp_systolic and treatment.bp_diastolic:
        vitals.append(f'BP {treatment.bp_systolic}/{treatment.bp_diastolic} mmHg')
    if treatment.pulse:
        vitals.append(f'Pulse {treatment.pulse}/min')
    if treatment.temperature:
        vitals.append(f'Temp {treatment.temperature} C')
    if treatment.spo2:
        vitals.append(f'SpO2 {treatment.spo2}%')
    if treatment.weight:
        vitals.append(f'Weight {treatment.weight} kg')
    if vitals:
        pdf.kv('Vitals', ', '.join(vitals))
    pdf.section('Diagnosis')
    pdf.set_font('Helvetica', '', 10)
    pdf.multi_cell(0, 6, _t(treatment.diagnosis), new_x='LMARGIN', new_y='NEXT')
    pdf.section('Rx')
    if treatment.items:
        pdf.table(['Medicine', 'Dosage', 'Frequency', 'Days', 'Qty', 'Instructions'],
                  [[i.drug_name, i.dosage, i.frequency, i.duration_days, i.quantity, i.instructions]
                   for i in treatment.items], [45, 25, 25, 15, 15, 65])
    for label, value in (('Prescription notes', treatment.prescription), ('Medicines (free text)', treatment.medicines),
                         ('Advice', treatment.notes)):
        if value:
            pdf.ln(2)
            pdf.kv(label, value, w=45)
    if treatment.follow_up_required:
        pdf.kv('Follow-up', treatment.follow_up_date or 'Required')
    pdf.ln(10)
    pdf.set_font('Helvetica', 'I', 9)
    pdf.cell(0, 5, _t(f'Digitally issued by {doc.full_name}'), new_x='LMARGIN', new_y='NEXT')
    if verify_url:
        pdf.cell(0, 5, _t(f'Verify: {verify_url}'), new_x='LMARGIN', new_y='NEXT')
    return pdf.output_bytes()


def invoice_pdf(inv, paid_amount):
    pat = inv.patient
    pdf = _Doc(f'Invoice {inv.number}')
    pdf.kv('Invoice No.', inv.number)
    pdf.kv('Date', f'{inv.created_at:%d %b %Y}')
    pdf.kv('Patient', f'{pat.full_name} (ID {pat.id})')
    pdf.kv('Type', inv.kind.title())
    pdf.kv('Status', inv.status)
    if pat.health_plan and inv.discount:
        pdf.kv('Plan', f'{pat.health_plan.name} ({pat.plan_member_id or "-"})')
    pdf.section('Items')
    pdf.table(['Description', 'Qty', 'Unit (Rs.)', 'Amount (Rs.)'],
              [[i.description, i.quantity, f'{i.unit_price:.2f}', f'{i.amount:.2f}'] for i in inv.items],
              [110, 15, 32, 33])
    pdf.ln(2)
    for label, value in (('Subtotal', inv.subtotal), ('Discount', -inv.discount), ('Tax', inv.tax),
                         ('Total', inv.total), ('Paid', paid_amount)):
        pdf.set_font('Helvetica', 'B' if label == 'Total' else '', 10)
        pdf.cell(157, 6, _t(label), align='R')
        pdf.cell(33, 6, _t(f'Rs. {value:.2f}'), align='R', new_x='LMARGIN', new_y='NEXT')
    return pdf.output_bytes()


def discharge_pdf(adm):
    pat = adm.patient
    pdf = _Doc('Discharge Summary')
    pdf.kv('Patient', f'{pat.full_name} (ID {pat.id})')
    pdf.kv('Consultant', adm.doctor.full_name)
    pdf.kv('Ward / Bed', f'{adm.bed.ward.name} / {adm.bed.number}')
    pdf.kv('Admitted', f'{adm.admitted_at:%d %b %Y %H:%M}')
    pdf.kv('Discharged', f'{adm.discharged_at:%d %b %Y %H:%M}' if adm.discharged_at else '-')
    pdf.kv('Reason', adm.reason)
    pdf.section('Summary')
    pdf.set_font('Helvetica', '', 10)
    pdf.multi_cell(0, 6, _t(adm.discharge_summary or '-'), new_x='LMARGIN', new_y='NEXT')
    return pdf.output_bytes()
