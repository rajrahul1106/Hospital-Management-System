# Database Design

This document covers the schema design, normalization, and the active
database objects (views, function, procedures, triggers). The full DDL
lives in [`schema.sql`](../schema.sql).

## Tables

| Table | Purpose | Key columns |
|-------|---------|-------------|
| `users` | Login accounts with hashed passwords and a role | `user_id` PK, `username` unique, `doctor_id` FK |
| `patients` | Patient records | `patient_id` PK |
| `doctors` | Doctor profiles and consultation fees | `doctor_id` PK |
| `appointments` | Scheduled slots | `appointment_id` PK, unique `(doctor_id, scheduled_date)` |
| `visits` | Created when an appointment is completed | `visit_id` PK, `appointment_id` unique FK |
| `prescriptions` | Medicines per visit | `prescription_id` PK, `visit_id` FK |
| `bills` | One bill per visit, `total` is a generated column | `bill_id` PK, `visit_id` unique FK |
| `audit_log` | Change history written by triggers | `audit_id` PK |

## Normalization

The schema is in **Third Normal Form (3NF)**.

**First Normal Form.** Every column holds a single atomic value. There are
no repeating groups or comma-packed lists. A visit can have many
prescriptions, so prescriptions live in their own table with a foreign key
back to the visit, rather than as repeated columns.

**Second Normal Form.** Every non-key column depends on the whole primary
key. All tables use a single-column surrogate key (`AUTO_INCREMENT`), so
there are no partial-key dependencies to worry about. A join table like
`appointments` references `patient_id` and `doctor_id` but its own
attributes (`scheduled_date`, `reason`, `status`) describe the appointment
itself, not the patient or doctor.

**Third Normal Form.** No non-key column depends on another non-key column.
A patient's name is stored only in `patients`; appointments reference the
patient by id instead of copying the name. The one place a value looks
duplicated is `bills.consultation_fee`, which is copied from
`doctors.consultation_fee` when a bill is created. That copy is deliberate:
a bill must record the fee that applied on the day of the visit, so later
changes to a doctor's fee do not silently rewrite past bills. This is point-in-time
data, not a transitive dependency.

**Derived data.** `bills.total` is a `STORED` generated column
(`consultation_fee + medicine_charges + other_charges`). It is computed by
the database, never inserted by the application, so the total can never
drift out of sync with its parts.

## Views

| View | What it returns |
|------|-----------------|
| `vw_appointment_details` | Appointments flattened with patient name, doctor name, and specialization. This is the 3-way join the appointment list needs on every load. |
| `vw_patient_summary` | Per-patient roll-up: visit count, last visit date, and live outstanding balance (via the stored function). |
| `vw_daily_revenue` | Billed vs collected totals grouped by day, for trend charts. |

## Stored function

`fn_patient_outstanding(patient_id)` returns the sum of a patient's unpaid
bill totals as a `DECIMAL(10,2)`. It is used by `vw_patient_summary` and
the analytics endpoint, so the "outstanding balance" logic lives in exactly
one place.

## Stored procedures

| Procedure | Output |
|-----------|--------|
| `sp_revenue_report()` | Billed and collected revenue per doctor |
| `sp_patient_history(patient_id)` | A patient's full visit and diagnosis history |
| `sp_monthly_revenue()` | Revenue grouped by month |
| `sp_doctor_utilization()` | Appointment count, completion rate, and cancellations per doctor |

## Triggers

**Auto-billing.** `trg_visit_autobill` fires `AFTER INSERT ON visits`. It
reads the treating doctor's consultation fee and inserts a matching bill.
The application never creates bills directly; recording a visit is enough.

**Audit trail.** Nine triggers (`AFTER INSERT/UPDATE/DELETE` on `patients`,
`appointments`, and `bills`) write a row into `audit_log` describing every
change. Because the auto-bill trigger inserts into `bills`, it cascades into
`trg_bill_ai`, so even automatically generated bills leave an audit entry.

## Indexes

Indexes back the columns the application filters and joins on most. Verified
with `EXPLAIN` against the seeded database:

| Query pattern | Index used | Access type |
|---------------|-----------|-------------|
| Appointments by doctor and status | `idx_appt_doctor_status` | `ref` |
| Patient lookup by last name | `idx_patient_name` | `ref` |
| Bills filtered by payment status | `idx_bill_status` | `ref` |

Each of these resolves through an index (`type=ref`) rather than a full
table scan (`type=ALL`). The composite `idx_appt_doctor_status (doctor_id,
status)` supports the doctor dashboard, which filters on both columns at
once, in a single index seek.

## Double-booking prevention

The `UNIQUE (doctor_id, scheduled_date)` constraint on `appointments` is
what actually blocks two appointments in the same doctor's slot. The
application catches the resulting integrity error and returns a clean
"pick another slot" message. Enforcing this in the database, not just in
application code, means the rule holds even under concurrent requests.
