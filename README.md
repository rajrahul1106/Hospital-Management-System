# Hospital Management System

A full-stack hospital management app built around a real relational database.
Flask serves a role-based web UI over a normalized MySQL schema that uses
views, a stored function, stored procedures, triggers, and an audit trail.
The point of the project is the database layer, not just CRUD screens.

![CI](https://github.com/rajrahul1106/hospital-management-system/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![MySQL](https://img.shields.io/badge/MySQL-8.0-orange)
![License](https://img.shields.io/badge/license-MIT-green)

> The CI badge points at `rajrahul1106/hospital-management-system`. If you
> push to a repo with a different name, update the path in the badge URL.

## What it does

- Three roles with different access: **admin**, **doctor**, **receptionist**.
- Full CRUD for patients, doctors, and appointments.
- Booking that blocks double-booked slots at the database level.
- Completing an appointment records a visit, which auto-generates a bill
  through a trigger. No application code creates the bill.
- An admin analytics dashboard with charts for revenue, appointment status,
  patient demographics, and doctor load, plus a live audit trail.
- Every change to patients, appointments, and bills is logged automatically.

## Tech stack

| Layer | Choice |
|-------|--------|
| Backend | Python, Flask |
| Database | MySQL 8 / MariaDB 10.4+, accessed with parameterized SQL |
| Driver | `mysql-connector-python` with a connection pool |
| Auth | Server-side sessions, `pbkdf2:sha256` password hashes |
| Frontend | Jinja templates, vanilla JS, Chart.js |
| Tests | pytest against a live database |
| CI | GitHub Actions with a MySQL service container |
| Packaging | Docker and docker-compose |

## Database design

```mermaid
erDiagram
    doctors     ||--o{ users        : "linked login"
    patients    ||--o{ appointments : books
    doctors     ||--o{ appointments : handles
    appointments||--|| visits       : "completed as"
    patients    ||--o{ visits       : has
    doctors     ||--o{ visits       : conducts
    visits      ||--o{ prescriptions: includes
    visits      ||--|| bills        : "billed by"

    patients {
        int patient_id PK
        varchar first_name
        varchar last_name
        int age
        enum gender
    }
    doctors {
        int doctor_id PK
        varchar full_name
        varchar specialization
        decimal consultation_fee
    }
    appointments {
        int appointment_id PK
        int patient_id FK
        int doctor_id FK
        datetime scheduled_date
        enum status
    }
    visits {
        int visit_id PK
        int appointment_id FK
        varchar diagnosis
    }
    bills {
        int bill_id PK
        int visit_id FK
        decimal total
        enum status
    }
    audit_log {
        bigint audit_id PK
        varchar table_name
        enum action
    }
```

The schema holds 8 tables, 4 views, 1 stored function, 4 stored procedures,
and 11 triggers. Highlights:

- **Double-booking** is prevented by a `UNIQUE (doctor_id, scheduled_date)`
  constraint, so the rule holds even under concurrent requests.
- **Auto-billing** happens in a trigger on `visits`, using the doctor's fee.
- **Audit logging** is done by triggers, so no application code can forget
  to record a change.
- **`bills.total`** is a generated column, computed by the database.
- **Indexes** back the hot query paths, verified with `EXPLAIN`.

Full write-up, including the normalization analysis and EXPLAIN output, is in
[`docs/DATABASE.md`](docs/DATABASE.md).

## Run it with Docker

The fastest way. The database container loads `schema.sql` on first boot,
so it comes up already seeded.

```bash
docker compose up --build
```

Then open http://localhost:5002 and log in with `admin` / `admin123`.

## Run it locally

You need a running MySQL or MariaDB server.

```bash
# 1. Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure the database connection
cp .env.example .env            # then edit .env with your MySQL details

# 4. Create the schema and seed data
python init_db.py

# 5. Start the app
python app.py
```

The app runs on http://localhost:5002.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest
```

The test suite rebuilds a clean, seeded database before it runs, then drives
the real app through 16 end-to-end tests covering authentication, route
protection, patient CRUD, database-level double-booking prevention, the
visit-to-bill trigger, the stored-procedure reports, the analytics endpoint,
role enforcement, and the audit trail. The same suite runs in CI on every
push.

## Demo accounts

| Username | Password | Role |
|----------|----------|------|
| `admin` | `admin123` | Admin (full access + analytics) |
| `dr.mehta` | `doctor123` | Doctor (sees only their own appointments) |
| `dr.rao` | `doctor123` | Doctor |
| `reception` | `staff123` | Receptionist |

## API reference

All data routes require a session. JSON routes return `401` when not logged
in and `403` when the role is not allowed.

| Method | Route | Role | Purpose |
|--------|-------|------|---------|
| POST | `/login` | any | Start a session |
| GET | `/get_patients` | any | List patients |
| POST | `/add_patient` | any | Create a patient |
| POST | `/update_patient` | any | Edit a patient |
| POST | `/delete_patient` | admin, receptionist | Remove a patient |
| GET | `/get_doctors` | any | List doctors |
| POST | `/add_doctor` | admin | Create a doctor |
| GET | `/get_appointments` | any | List appointments (doctors see only their own) |
| POST | `/add_appointment` | any | Book a slot (blocks double-booking) |
| POST | `/complete_visit` | any | Record a visit and auto-generate its bill |
| GET | `/get_bills` | any | List bills |
| POST | `/update_billing_status` | admin, receptionist | Mark a bill paid or partial |
| GET | `/get_statistics` | any | Dashboard quick stats |
| GET | `/get_revenue_report` | admin | Per-doctor revenue (stored procedure) |
| GET | `/get_analytics` | admin | Data for the analytics dashboard |

## Project structure

```
hms_project/
├── app.py                  # Flask routes and request handling
├── config.py               # Environment-based config
├── init_db.py              # Runs schema.sql (understands DELIMITER blocks)
├── schema.sql              # Full DDL: tables, views, function, procedures, triggers, seed
├── database/
│   └── db_connect.py       # Connection pool + cursor context manager
├── templates/              # Jinja templates
├── static/                 # CSS and assets
├── tests/                  # pytest suite
├── docs/
│   └── DATABASE.md         # Schema and design deep-dive
├── Dockerfile
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Scope

This is a course-style database project, built to show relational design and
SQL depth rather than to run a real hospital. Authentication uses simple
server-side sessions, and the data model is deliberately compact. The focus
is the database layer: normalization, constraints, triggers, views, stored
routines, indexing, and an audit trail, wrapped in a working full-stack app
with tests and CI.

## License

MIT.
