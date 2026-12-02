"""Patient ratings and reviews for completed appointments."""
from flask import Blueprint, redirect, url_for, flash, request, render_template, abort

from auth_utils import role_required, current_patient, family_patient_ids, clean, to_int
from models import db, Appointment, Review

bp = Blueprint('reviews', __name__)


@bp.route('/appointments/<int:appointment_id>/review', methods=['GET', 'POST'])
@role_required('Patient')
def review(appointment_id):
    appt = Appointment.query.get_or_404(appointment_id)
    if appt.patient_id not in family_patient_ids(current_patient()):
        abort(403)
    if appt.status != 'Completed':
        flash('You can review a visit once it is completed.', 'warning')
        return redirect(url_for('patient_history'))
    existing = Review.query.filter_by(appointment_id=appt.id).first()
    if request.method == 'POST':
        rating = to_int(request.form.get('rating'))
        if rating not in (1, 2, 3, 4, 5):
            flash('Choose a rating from 1 to 5 stars.', 'danger')
            return redirect(request.url)
        r = existing or Review(appointment_id=appt.id, doctor_id=appt.doctor_id, patient_id=appt.patient_id)
        r.rating = rating
        r.comment = clean(request.form.get('comment'), 1000)
        db.session.add(r)
        db.session.commit()
        flash('Thank you for your feedback!', 'success')
        return redirect(url_for('patient_doctor_profile', doctor_id=appt.doctor_id))
    return render_template('reviews/form.html', appt=appt, review=existing)
