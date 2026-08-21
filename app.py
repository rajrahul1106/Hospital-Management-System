"""
Hospital Management System - Flask application.

Key changes from the first version:
  - Real login against a `users` table with hashed passwords.
  - @login_required protects every data route (nothing is open anymore).
  - Full CRUD for patients, doctors, appointments.
  - Double-booking is prevented by the DB unique constraint; the app
    catches the integrity error and returns a clean message.
  - Completing an appointment records a visit, which auto-generates a
    bill via a database trigger.
  - Consistent JSON key names between backend and frontend.
"""
from functools import wraps
from flask import (
    Flask, render_template, request, jsonify, redirect, url_for, session
)
from mysql.connector import Error, IntegrityError
from werkzeug.security import check_password_hash

from config import Config
from database.db_connect import get_cursor

app = Flask(__name__)
app.secret_key = Config.SECRET_KEY


# ==================== AUTH HELPERS ====================
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            # For API (JSON) calls return 401; for pages redirect to login.
            if request.path.startswith("/get_") or request.method == "POST":
                return jsonify({"success": False, "error": "Not authenticated"}), 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") not in roles:
                return jsonify({"success": False, "error": "Permission denied"}), 403
            return view(*args, **kwargs)
        return wrapped
    return decorator


def api_error(e):
    print(f"[error] {e}")
    return jsonify({"success": False, "error": str(e)}), 500


# ==================== HOME & AUTH ROUTES ====================
@app.route("/")
@app.route("/home")
def home():
    return render_template("home.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        try:
            with get_cursor() as cur:
                cur.execute(
                    "SELECT user_id, username, password_hash, full_name, role, doctor_id "
                    "FROM users WHERE username = %s",
                    (username,),
                )
                user = cur.fetchone()
        except Error as e:
            return render_template("login.html", error=f"Database error: {e}")

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["user_id"]
            session["username"] = user["full_name"]
            session["role"] = user["role"]
            session["doctor_id"] = user["doctor_id"]
            return redirect(url_for("dashboard"))

        return render_template("login.html", error="Invalid username or password")

    return render_template("login.html")


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template(
        "dashboard.html",
        role=session.get("role"),
        username=session.get("username"),
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# ==================== PATIENT ROUTES ====================
@app.route("/patients")
@login_required
def patients():
    return render_template("patients.html")


@app.route("/get_patients")
@login_required
def get_patients():
    try:
        with get_cursor() as cur:
            cur.execute(
                "SELECT patient_id, "
                "CONCAT(first_name, ' ', last_name) AS name, "
                "first_name, last_name, age, gender, phone, email, "
                "address, blood_group "
                "FROM patients ORDER BY patient_id DESC"
            )
            return jsonify({"success": True, "data": cur.fetchall()})
    except Error as e:
        return api_error(e)


@app.route("/add_patient", methods=["POST"])
@login_required
def add_patient():
    try:
        d = request.get_json() or {}
        first = (d.get("first_name") or "").strip()
        last = (d.get("last_name") or "").strip()
        age = d.get("age")
        gender = (d.get("gender") or "").lower()
        phone = (d.get("phone") or "").strip()
        email = (d.get("email") or "").strip() or None
        address = (d.get("address") or "").strip()
        blood_group = (d.get("blood_group") or "").strip() or None

        if not all([first, last, age, gender, phone, address]):
            return jsonify({"success": False, "error": "First name, last name, age, gender, phone and address are required"}), 400
        if gender not in ("male", "female", "other"):
            return jsonify({"success": False, "error": "Invalid gender"}), 400

        with get_cursor(commit=True) as cur:
            cur.execute(
                "INSERT INTO patients (first_name, last_name, age, gender, phone, email, address, blood_group) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (first, last, age, gender, phone, email, address, blood_group),
            )
        return jsonify({"success": True, "message": "Patient added"})
    except Error as e:
        return api_error(e)


@app.route("/update_patient", methods=["POST"])
@login_required
def update_patient():
    try:
        d = request.get_json() or {}
        pid = d.get("patient_id")
        if not pid:
            return jsonify({"success": False, "error": "patient_id required"}), 400
        with get_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE patients SET first_name=%s, last_name=%s, age=%s, gender=%s, "
                "phone=%s, email=%s, address=%s, blood_group=%s WHERE patient_id=%s",
                (
                    d.get("first_name"), d.get("last_name"), d.get("age"),
                    (d.get("gender") or "").lower(), d.get("phone"),
                    (d.get("email") or None), d.get("address"),
                    (d.get("blood_group") or None), pid,
                ),
            )
        return jsonify({"success": True, "message": "Patient updated"})
    except Error as e:
        return api_error(e)


@app.route("/delete_patient", methods=["POST"])
@login_required
@role_required("admin", "receptionist")
def delete_patient():
    try:
        pid = (request.get_json() or {}).get("patient_id")
        if not pid:
            return jsonify({"success": False, "error": "patient_id required"}), 400
        with get_cursor(commit=True) as cur:
            cur.execute("DELETE FROM patients WHERE patient_id=%s", (pid,))
        return jsonify({"success": True, "message": "Patient deleted"})
    except Error as e:
        return api_error(e)


# ==================== DOCTOR ROUTES ====================
@app.route("/doctors")
@login_required
def doctors():
    return render_template("doctors.html")


@app.route("/get_doctors")
@login_required
def get_doctors():
    try:
        with get_cursor() as cur:
            cur.execute(
                "SELECT doctor_id, full_name, specialization, experience, phone, "
                "email, consultation_fee, available FROM doctors ORDER BY doctor_id DESC"
            )
            return jsonify({"success": True, "data": cur.fetchall()})
    except Error as e:
        return api_error(e)


@app.route("/add_doctor", methods=["POST"])
@login_required
@role_required("admin")
def add_doctor():
    try:
        d = request.get_json() or {}
        name = (d.get("full_name") or "").strip()
        spec = (d.get("specialization") or "").strip()
        exp = d.get("experience") or 0
        phone = (d.get("phone") or "").strip()
        email = (d.get("email") or "").strip() or None
        fee = d.get("consultation_fee") or 500

        if not all([name, spec, phone]):
            return jsonify({"success": False, "error": "Name, specialization and phone are required"}), 400

        with get_cursor(commit=True) as cur:
            cur.execute(
                "INSERT INTO doctors (full_name, specialization, experience, phone, email, consultation_fee) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (name, spec, exp, phone, email, fee),
            )
        return jsonify({"success": True, "message": "Doctor added"})
    except Error as e:
        return api_error(e)


@app.route("/update_doctor", methods=["POST"])
@login_required
@role_required("admin")
def update_doctor():
    try:
        d = request.get_json() or {}
        did = d.get("doctor_id")
        if not did:
            return jsonify({"success": False, "error": "doctor_id required"}), 400
        with get_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE doctors SET full_name=%s, specialization=%s, experience=%s, "
                "phone=%s, email=%s, consultation_fee=%s, available=%s WHERE doctor_id=%s",
                (
                    d.get("full_name"), d.get("specialization"), d.get("experience") or 0,
                    d.get("phone"), (d.get("email") or None),
                    d.get("consultation_fee") or 500,
                    bool(d.get("available", True)), did,
                ),
            )
        return jsonify({"success": True, "message": "Doctor updated"})
    except Error as e:
        return api_error(e)


@app.route("/delete_doctor", methods=["POST"])
@login_required
@role_required("admin")
def delete_doctor():
    try:
        did = (request.get_json() or {}).get("doctor_id")
        if not did:
            return jsonify({"success": False, "error": "doctor_id required"}), 400
        with get_cursor(commit=True) as cur:
            cur.execute("DELETE FROM doctors WHERE doctor_id=%s", (did,))
        return jsonify({"success": True, "message": "Doctor deleted"})
    except IntegrityError:
        # ON DELETE RESTRICT: doctor still has appointments/visits.
        return jsonify({"success": False, "error": "Cannot delete: this doctor has appointments on record"}), 409
    except Error as e:
        return api_error(e)


# ==================== APPOINTMENT ROUTES ====================
@app.route("/appointments")
@login_required
def appointments():
    return render_template("appointments.html")


@app.route("/add_appointment_page")
@login_required
def add_appointment_page():
    return render_template("add_appointment.html")


@app.route("/get_appointments")
@login_required
def get_appointments():
    try:
        with get_cursor() as cur:
            # Doctors see only their own appointments; others see all.
            if session.get("role") == "doctor" and session.get("doctor_id"):
                cur.execute(
                    "SELECT * FROM vw_appointment_details WHERE doctor_id=%s "
                    "ORDER BY scheduled_date DESC",
                    (session["doctor_id"],),
                )
            else:
                cur.execute(
                    "SELECT * FROM vw_appointment_details ORDER BY scheduled_date DESC"
                )
            rows = cur.fetchall()

        data = []
        for r in rows:
            sched = r["scheduled_date"]
            data.append({
                "appointment_id": r["appointment_id"],
                "patient_name": r["patient_name"],
                "doctor_name": r["doctor_name"],
                "date": sched.strftime("%Y-%m-%d") if sched else "N/A",
                "time": sched.strftime("%H:%M") if sched else "N/A",
                "reason": r["reason"],
                "status": r["status"],
            })
        return jsonify({"success": True, "data": data})
    except Error as e:
        return api_error(e)


@app.route("/add_appointment", methods=["POST"])
@login_required
def add_appointment():
    try:
        d = request.get_json() or {}
        patient_id = d.get("patient_id")
        doctor_id = d.get("doctor_id")
        date = d.get("date")
        time = d.get("time")
        reason = (d.get("reason") or "General consultation").strip()

        if not all([patient_id, doctor_id, date, time]):
            return jsonify({"success": False, "error": "Patient, doctor, date and time are required"}), 400

        scheduled = f"{date} {time}:00"
        try:
            with get_cursor(commit=True) as cur:
                cur.execute(
                    "INSERT INTO appointments (patient_id, doctor_id, scheduled_date, reason, status) "
                    "VALUES (%s, %s, %s, %s, 'scheduled')",
                    (patient_id, doctor_id, scheduled, reason),
                )
        except IntegrityError:
            # Unique (doctor_id, scheduled_date) violated -> real double-booking block.
            return jsonify({"success": False, "error": "That doctor is already booked at this time. Pick another slot."}), 409

        return jsonify({"success": True, "message": "Appointment booked"})
    except Error as e:
        return api_error(e)


@app.route("/update_appointment_status", methods=["POST"])
@login_required
def update_appointment_status():
    """Cancel or check-in an appointment. Completing goes through /complete_visit."""
    try:
        d = request.get_json() or {}
        aid = d.get("appointment_id")
        status = (d.get("status") or "").lower()
        if status not in ("scheduled", "checked_in", "cancelled"):
            return jsonify({"success": False, "error": "Invalid status"}), 400
        with get_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE appointments SET status=%s WHERE appointment_id=%s",
                (status, aid),
            )
        return jsonify({"success": True, "message": f"Appointment marked {status}"})
    except Error as e:
        return api_error(e)


@app.route("/complete_visit", methods=["POST"])
@login_required
def complete_visit():
    """
    Mark an appointment completed and record a visit. The DB trigger then
    auto-creates the bill from the doctor's consultation fee.
    """
    try:
        d = request.get_json() or {}
        aid = d.get("appointment_id")
        diagnosis = (d.get("diagnosis") or "").strip() or None
        notes = (d.get("notes") or "").strip() or None
        if not aid:
            return jsonify({"success": False, "error": "appointment_id required"}), 400

        with get_cursor(commit=True) as cur:
            cur.execute(
                "SELECT patient_id, doctor_id, status FROM appointments WHERE appointment_id=%s",
                (aid,),
            )
            appt = cur.fetchone()
            if not appt:
                return jsonify({"success": False, "error": "Appointment not found"}), 404
            if appt["status"] == "completed":
                return jsonify({"success": False, "error": "Already completed"}), 409

            cur.execute(
                "INSERT INTO visits (appointment_id, patient_id, doctor_id, diagnosis, notes) "
                "VALUES (%s, %s, %s, %s, %s)",
                (aid, appt["patient_id"], appt["doctor_id"], diagnosis, notes),
            )
            cur.execute(
                "UPDATE appointments SET status='completed' WHERE appointment_id=%s",
                (aid,),
            )
        return jsonify({"success": True, "message": "Visit recorded and bill generated"})
    except Error as e:
        return api_error(e)


# ==================== BILLING ROUTES ====================
@app.route("/billing")
@login_required
@role_required("admin", "receptionist")
def billing():
    return render_template("billing.html")


@app.route("/get_bills")
@login_required
def get_bills():
    try:
        with get_cursor() as cur:
            cur.execute(
                "SELECT b.bill_id, "
                "CONCAT(p.first_name, ' ', p.last_name) AS patient_name, "
                "d.full_name AS doctor_name, "
                "b.consultation_fee, b.medicine_charges, b.other_charges, b.total, "
                "b.bill_date, b.status "
                "FROM bills b "
                "JOIN visits v   ON b.visit_id = v.visit_id "
                "JOIN patients p ON v.patient_id = p.patient_id "
                "JOIN doctors  d ON v.doctor_id  = d.doctor_id "
                "ORDER BY b.bill_date DESC, b.bill_id DESC"
            )
            rows = cur.fetchall()
        for r in rows:
            r["bill_date"] = r["bill_date"].strftime("%Y-%m-%d") if r["bill_date"] else "N/A"
            for k in ("consultation_fee", "medicine_charges", "other_charges", "total"):
                r[k] = float(r[k])
        return jsonify({"success": True, "data": rows})
    except Error as e:
        return api_error(e)


@app.route("/update_billing_status", methods=["POST"])
@login_required
@role_required("admin", "receptionist")
def update_billing_status():
    try:
        d = request.get_json() or {}
        bill_id = d.get("bill_id")
        status = (d.get("status") or "").lower()
        if status not in ("unpaid", "partial", "paid"):
            return jsonify({"success": False, "error": "Invalid status"}), 400
        with get_cursor(commit=True) as cur:
            cur.execute("UPDATE bills SET status=%s WHERE bill_id=%s", (status, bill_id))
        return jsonify({"success": True, "message": "Billing status updated"})
    except Error as e:
        return api_error(e)


# ==================== DROPDOWN HELPERS ====================
@app.route("/get_patient_dropdown")
@login_required
def get_patient_dropdown():
    try:
        with get_cursor() as cur:
            cur.execute(
                "SELECT patient_id, CONCAT(first_name, ' ', last_name) AS name "
                "FROM patients ORDER BY first_name, last_name"
            )
            return jsonify({"success": True, "data": cur.fetchall()})
    except Error as e:
        return api_error(e)


@app.route("/get_doctor_dropdown")
@login_required
def get_doctor_dropdown():
    try:
        with get_cursor() as cur:
            cur.execute(
                "SELECT doctor_id, full_name AS name, specialization "
                "FROM doctors WHERE available = TRUE ORDER BY full_name"
            )
            return jsonify({"success": True, "data": cur.fetchall()})
    except Error as e:
        return api_error(e)


# ==================== STATISTICS & REPORTS ====================
@app.route("/get_statistics")
@login_required
def get_statistics():
    try:
        with get_cursor() as cur:
            stats = {}
            cur.execute("SELECT COUNT(*) AS c FROM patients")
            stats["total_patients"] = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM doctors")
            stats["total_doctors"] = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM appointments")
            stats["total_appointments"] = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM appointments WHERE DATE(scheduled_date) = CURDATE()")
            stats["today_appointments"] = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(SUM(total), 0) AS s FROM bills WHERE status = 'paid'")
            stats["revenue_collected"] = float(cur.fetchone()["s"])
        return jsonify({"success": True, "data": stats})
    except Error as e:
        return api_error(e)


@app.route("/get_revenue_report")
@login_required
@role_required("admin")
def get_revenue_report():
    """Calls the sp_revenue_report stored procedure."""
    try:
        with get_cursor() as cur:
            cur.callproc("sp_revenue_report")
            data = []
            for result in cur.stored_results():
                data = result.fetchall()
            for r in data:
                r["total_billed"] = float(r["total_billed"])
                r["collected"] = float(r["collected"])
        return jsonify({"success": True, "data": data})
    except Error as e:
        return api_error(e)


@app.route("/get_analytics")
@login_required
@role_required("admin")
def get_analytics():
    """
    One call feeds the whole analytics dashboard. Pulls from two stored
    procedures (monthly revenue, doctor utilization), two grouped queries,
    the patient-summary view, and the audit_log.
    """
    try:
        with get_cursor() as cur:
            # Monthly revenue (stored procedure).
            cur.callproc("sp_monthly_revenue")
            monthly = []
            for res in cur.stored_results():
                monthly = res.fetchall()
            for m in monthly:
                m["billed"] = float(m["billed"] or 0)
                m["collected"] = float(m["collected"] or 0)

            # Doctor utilization (stored procedure).
            cur.callproc("sp_doctor_utilization")
            utilization = []
            for res in cur.stored_results():
                utilization = res.fetchall()
            for u in utilization:
                u["completion_rate"] = float(u["completion_rate"] or 0)

            # Appointments grouped by status.
            cur.execute(
                "SELECT status, COUNT(*) AS count FROM appointments GROUP BY status"
            )
            by_status = cur.fetchall()

            # Patients grouped by gender.
            cur.execute(
                "SELECT gender, COUNT(*) AS count FROM patients GROUP BY gender"
            )
            by_gender = cur.fetchall()

            # Top outstanding balances (view + stored function under the hood).
            cur.execute(
                "SELECT patient_name, outstanding_balance FROM vw_patient_summary "
                "WHERE outstanding_balance > 0 ORDER BY outstanding_balance DESC LIMIT 5"
            )
            top_outstanding = cur.fetchall()
            for t in top_outstanding:
                t["outstanding_balance"] = float(t["outstanding_balance"] or 0)

            # Recent activity from the audit trail.
            cur.execute(
                "SELECT table_name, action, details, changed_at FROM audit_log "
                "ORDER BY audit_id DESC LIMIT 8"
            )
            recent_audit = cur.fetchall()
            for r in recent_audit:
                r["changed_at"] = (
                    r["changed_at"].strftime("%Y-%m-%d %H:%M") if r["changed_at"] else ""
                )

        return jsonify({
            "success": True,
            "data": {
                "monthly_revenue": monthly,
                "doctor_utilization": utilization,
                "appointments_by_status": by_status,
                "patients_by_gender": by_gender,
                "top_outstanding": top_outstanding,
                "recent_audit": recent_audit,
            },
        })
    except Error as e:
        return api_error(e)


if __name__ == "__main__":
    app.run(debug=Config.DEBUG, port=Config.PORT)
