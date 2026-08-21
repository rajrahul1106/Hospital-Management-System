"""
End-to-end tests driving the real Flask app against a live database.

Covered: authentication, route protection, patient CRUD, database-level
double-booking prevention, the visit -> auto-bill trigger, billing status,
statistics, the stored-procedure revenue report, the analytics endpoint,
role enforcement, and the audit trail.
"""
import json


def body(resp):
    return json.loads(resp.data)


# ---------------- Authentication & access control ----------------

def test_unauthenticated_api_is_blocked(client):
    resp = client.get("/get_patients")
    assert resp.status_code == 401


def test_unauthenticated_page_redirects_to_login(client):
    resp = client.get("/dashboard")
    assert resp.status_code == 302
    assert "/login" in resp.location


def test_login_rejects_wrong_password(client):
    resp = client.post("/login", data={"username": "admin", "password": "nope"})
    assert b"Invalid username or password" in resp.data


def test_login_succeeds_and_redirects(client, login):
    resp = login(client, "admin", "admin123")
    assert resp.status_code == 302
    assert "/dashboard" in resp.location


# ---------------- Patient CRUD ----------------

def test_add_and_list_patient(admin):
    resp = admin.post("/add_patient", json={
        "first_name": "Test", "last_name": "Kumar", "age": 30,
        "gender": "male", "phone": "9000000000", "address": "Pune",
        "blood_group": "A+",
    })
    assert body(resp)["success"]

    data = body(admin.get("/get_patients"))["data"]
    newest = data[0]
    assert newest["name"] == "Test Kumar"       # CONCAT key the frontend reads
    assert newest["patient_id"] is not None


def test_update_patient(admin):
    admin.post("/add_patient", json={
        "first_name": "Edit", "last_name": "Me", "age": 40,
        "gender": "female", "phone": "9000000001", "address": "Mumbai",
    })
    pid = body(admin.get("/get_patients"))["data"][0]["patient_id"]
    resp = admin.post("/update_patient", json={
        "patient_id": pid, "first_name": "Edited", "last_name": "Me",
        "age": 41, "gender": "female", "phone": "9000000002", "address": "Delhi",
    })
    assert body(resp)["success"]
    updated = [p for p in body(admin.get("/get_patients"))["data"] if p["patient_id"] == pid][0]
    assert updated["age"] == 41


# ---------------- Double-booking prevention (DB constraint) ----------------

def test_double_booking_is_rejected(admin):
    slot = {"doctor_id": 1, "date": "2027-01-15", "time": "10:00"}
    first = admin.post("/add_appointment", json={"patient_id": 1, "reason": "a", **slot})
    assert body(first)["success"]

    second = admin.post("/add_appointment", json={"patient_id": 2, "reason": "b", **slot})
    assert second.status_code == 409
    assert not body(second)["success"]


# ---------------- Visit completion auto-bills via trigger ----------------

def test_complete_visit_generates_bill(admin):
    admin.post("/add_appointment", json={
        "patient_id": 1, "doctor_id": 2, "date": "2027-02-20",
        "time": "09:30", "reason": "visit test",
    })
    appts = body(admin.get("/get_appointments"))["data"]
    aid = [a for a in appts if a["date"] == "2027-02-20"][0]["appointment_id"]

    before = len(body(admin.get("/get_bills"))["data"])
    resp = admin.post("/complete_visit", json={"appointment_id": aid, "diagnosis": "dx"})
    assert body(resp)["success"]

    bills = body(admin.get("/get_bills"))["data"]
    assert len(bills) == before + 1
    # Doctor 2's consultation fee is 600; the trigger seeds the bill with it.
    assert bills[0]["total"] == 600.0


def test_cannot_complete_twice(admin):
    admin.post("/add_appointment", json={
        "patient_id": 2, "doctor_id": 3, "date": "2027-03-10",
        "time": "11:00", "reason": "dup complete",
    })
    aid = [a for a in body(admin.get("/get_appointments"))["data"]
           if a["date"] == "2027-03-10"][0]["appointment_id"]
    admin.post("/complete_visit", json={"appointment_id": aid})
    again = admin.post("/complete_visit", json={"appointment_id": aid})
    assert again.status_code == 409


# ---------------- Billing ----------------

def test_update_billing_status(admin):
    bill_id = body(admin.get("/get_bills"))["data"][0]["bill_id"]
    resp = admin.post("/update_billing_status", json={"bill_id": bill_id, "status": "paid"})
    assert body(resp)["success"]


# ---------------- Statistics & reports ----------------

def test_statistics_shape(admin):
    d = body(admin.get("/get_statistics"))["data"]
    for key in ("total_patients", "total_doctors", "total_appointments",
                "today_appointments", "revenue_collected"):
        assert key in d


def test_revenue_report_uses_stored_proc(admin):
    d = body(admin.get("/get_revenue_report"))
    assert d["success"]
    assert len(d["data"]) >= 1
    assert "total_billed" in d["data"][0]


def test_analytics_endpoint(admin):
    d = body(admin.get("/get_analytics"))
    assert d["success"]
    data = d["data"]
    for key in ("monthly_revenue", "doctor_utilization", "appointments_by_status",
                "patients_by_gender", "top_outstanding", "recent_audit"):
        assert key in data
    # Seeding writes rows, so the audit trail is never empty.
    assert len(data["recent_audit"]) >= 1


# ---------------- Role-based access ----------------

def test_receptionist_cannot_add_doctor(client, login):
    login(client, "reception", "staff123")
    resp = client.post("/add_doctor", json={
        "full_name": "X", "specialization": "Y", "phone": "1",
    })
    assert resp.status_code == 403


def test_doctor_sees_only_own_appointments(client, login):
    login(client, "dr.mehta", "doctor123")
    d = body(client.get("/get_appointments"))
    assert d["success"]
    assert all("Mehta" in a["doctor_name"] for a in d["data"])


# ---------------- Audit trail ----------------

def test_audit_trail_records_patient_insert(admin):
    admin.post("/add_patient", json={
        "first_name": "Audit", "last_name": "Check", "age": 25,
        "gender": "other", "phone": "9111111111", "address": "Pune",
    })
    audit = body(admin.get("/get_analytics"))["data"]["recent_audit"]
    assert any(row["table_name"] == "patients" and row["action"] == "INSERT"
               for row in audit)
