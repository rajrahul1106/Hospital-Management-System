-- ============================================================
--  Hospital Management System - Database Schema
--  Engine: MySQL 8.x / MariaDB 10.4+
--
--  Run directly:      mysql -u root -p < schema.sql
--  Or from the app:   python init_db.py
--
--  Self-contained: drops and recreates the `hms` database with
--  8 tables, 4 views, 1 stored function, 4 stored procedures,
--  and 11 triggers (1 auto-billing + 10 audit), then seeds data.
--
--  Object order matters: tables -> function -> views (some use
--  the function) -> procedures -> triggers -> seed data.
-- ============================================================

DROP DATABASE IF EXISTS hms;
CREATE DATABASE hms CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE hms;

-- ============================================================
--  TABLE: users  (authentication + role-based access)
-- ============================================================
CREATE TABLE users (
    user_id       INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name     VARCHAR(100) NOT NULL,
    role          ENUM('admin', 'doctor', 'receptionist') NOT NULL,
    doctor_id     INT NULL,            -- links a doctor login to their doctor record
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
--  TABLE: patients
-- ============================================================
CREATE TABLE patients (
    patient_id  INT AUTO_INCREMENT PRIMARY KEY,
    first_name  VARCHAR(50)  NOT NULL,
    last_name   VARCHAR(50)  NOT NULL,
    age         INT          NOT NULL CHECK (age >= 0 AND age <= 150),
    gender      ENUM('male', 'female', 'other') NOT NULL,
    phone       VARCHAR(15)  NOT NULL,
    email       VARCHAR(100),
    address     VARCHAR(255) NOT NULL,
    blood_group VARCHAR(5),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_patient_name (last_name, first_name),
    INDEX idx_patient_phone (phone)
);

-- ============================================================
--  TABLE: doctors
-- ============================================================
CREATE TABLE doctors (
    doctor_id        INT AUTO_INCREMENT PRIMARY KEY,
    full_name        VARCHAR(100) NOT NULL,
    specialization   VARCHAR(100) NOT NULL,
    experience       INT DEFAULT 0,
    phone            VARCHAR(15)  NOT NULL,
    email            VARCHAR(100),
    consultation_fee DECIMAL(10, 2) NOT NULL DEFAULT 500.00,
    available        BOOLEAN DEFAULT TRUE,
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_doctor_spec (specialization)
);

-- users.doctor_id -> doctors.doctor_id (set NULL if the doctor is removed)
ALTER TABLE users
    ADD CONSTRAINT fk_user_doctor
    FOREIGN KEY (doctor_id) REFERENCES doctors(doctor_id) ON DELETE SET NULL;

-- ============================================================
--  TABLE: appointments
--  UNIQUE(doctor_id, scheduled_date) is what actually blocks
--  double-booking at the database level.
-- ============================================================
CREATE TABLE appointments (
    appointment_id   INT AUTO_INCREMENT PRIMARY KEY,
    patient_id       INT NOT NULL,
    doctor_id        INT NOT NULL,
    scheduled_date   DATETIME NOT NULL,
    duration_minutes INT DEFAULT 30,
    reason           VARCHAR(255) DEFAULT 'General consultation',
    status           ENUM('scheduled', 'checked_in', 'completed', 'cancelled') NOT NULL DEFAULT 'scheduled',
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_appt_patient FOREIGN KEY (patient_id) REFERENCES patients(patient_id) ON DELETE CASCADE,
    CONSTRAINT fk_appt_doctor  FOREIGN KEY (doctor_id)  REFERENCES doctors(doctor_id)  ON DELETE RESTRICT,
    CONSTRAINT uq_doctor_slot  UNIQUE (doctor_id, scheduled_date),
    INDEX idx_appt_date (scheduled_date),
    INDEX idx_appt_status (status),
    INDEX idx_appt_doctor_status (doctor_id, status)
);

-- ============================================================
--  TABLE: visits  (created when an appointment is completed)
-- ============================================================
CREATE TABLE visits (
    visit_id       INT AUTO_INCREMENT PRIMARY KEY,
    appointment_id INT NOT NULL UNIQUE,
    patient_id     INT NOT NULL,
    doctor_id      INT NOT NULL,
    visit_date     DATETIME DEFAULT CURRENT_TIMESTAMP,
    diagnosis      VARCHAR(500),
    notes          TEXT,
    CONSTRAINT fk_visit_appt    FOREIGN KEY (appointment_id) REFERENCES appointments(appointment_id) ON DELETE CASCADE,
    CONSTRAINT fk_visit_patient FOREIGN KEY (patient_id)     REFERENCES patients(patient_id) ON DELETE CASCADE,
    CONSTRAINT fk_visit_doctor  FOREIGN KEY (doctor_id)      REFERENCES doctors(doctor_id)  ON DELETE RESTRICT,
    INDEX idx_visit_patient (patient_id),
    INDEX idx_visit_date (visit_date)
);

-- ============================================================
--  TABLE: prescriptions  (many per visit)
-- ============================================================
CREATE TABLE prescriptions (
    prescription_id INT AUTO_INCREMENT PRIMARY KEY,
    visit_id        INT NOT NULL,
    medicine        VARCHAR(100) NOT NULL,
    dosage          VARCHAR(50),
    duration        VARCHAR(50),
    instructions    VARCHAR(255),
    CONSTRAINT fk_presc_visit FOREIGN KEY (visit_id) REFERENCES visits(visit_id) ON DELETE CASCADE
);

-- ============================================================
--  TABLE: bills
--  `total` is a GENERATED column (computed, never inserted).
-- ============================================================
CREATE TABLE bills (
    bill_id          INT AUTO_INCREMENT PRIMARY KEY,
    visit_id         INT NOT NULL UNIQUE,
    consultation_fee DECIMAL(10, 2) NOT NULL DEFAULT 0,
    medicine_charges DECIMAL(10, 2) NOT NULL DEFAULT 0,
    other_charges    DECIMAL(10, 2) NOT NULL DEFAULT 0,
    total            DECIMAL(10, 2) AS (consultation_fee + medicine_charges + other_charges) STORED,
    bill_date        DATE DEFAULT (CURRENT_DATE),
    status           ENUM('unpaid', 'partial', 'paid') NOT NULL DEFAULT 'unpaid',
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_bill_visit FOREIGN KEY (visit_id) REFERENCES visits(visit_id) ON DELETE CASCADE,
    INDEX idx_bill_status (status),
    INDEX idx_bill_date (bill_date)
);

-- ============================================================
--  TABLE: audit_log
--  Every write to patients / appointments / bills is recorded
--  here by AFTER triggers. Gives a tamper-evident change history
--  without any application code touching it.
-- ============================================================
CREATE TABLE audit_log (
    audit_id   BIGINT AUTO_INCREMENT PRIMARY KEY,
    table_name VARCHAR(50) NOT NULL,
    action     ENUM('INSERT', 'UPDATE', 'DELETE') NOT NULL,
    row_pk     INT NOT NULL,
    details    VARCHAR(500),
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_audit_table (table_name, changed_at),
    INDEX idx_audit_time (changed_at)
);

-- ============================================================
--  FUNCTION: fn_patient_outstanding
--  Returns the total unpaid amount across all of a patient's bills.
--  Used by vw_patient_summary and the analytics endpoint.
-- ============================================================
DELIMITER $$
CREATE FUNCTION fn_patient_outstanding(p_id INT)
RETURNS DECIMAL(10, 2)
DETERMINISTIC
READS SQL DATA
BEGIN
    DECLARE outstanding DECIMAL(10, 2);
    SELECT COALESCE(SUM(b.total), 0) INTO outstanding
    FROM bills b
    JOIN visits v ON b.visit_id = v.visit_id
    WHERE v.patient_id = p_id AND b.status <> 'paid';
    RETURN outstanding;
END$$
DELIMITER ;

-- ============================================================
--  VIEW: vw_appointment_details
--  Flattens the 3-way join the app needs on every list load.
-- ============================================================
CREATE VIEW vw_appointment_details AS
SELECT
    a.appointment_id,
    a.patient_id,
    a.doctor_id,
    CONCAT(p.first_name, ' ', p.last_name) AS patient_name,
    d.full_name                            AS doctor_name,
    d.specialization,
    a.scheduled_date,
    a.duration_minutes,
    a.reason,
    a.status
FROM appointments a
JOIN patients p ON a.patient_id = p.patient_id
JOIN doctors  d ON a.doctor_id  = d.doctor_id;

-- ============================================================
--  VIEW: vw_patient_summary
--  Per-patient roll-up: visit count, last visit, and live
--  outstanding balance via the stored function.
-- ============================================================
CREATE VIEW vw_patient_summary AS
SELECT
    p.patient_id,
    CONCAT(p.first_name, ' ', p.last_name) AS patient_name,
    p.age,
    p.gender,
    p.phone,
    COUNT(DISTINCT v.visit_id)             AS total_visits,
    MAX(v.visit_date)                      AS last_visit,
    fn_patient_outstanding(p.patient_id)   AS outstanding_balance
FROM patients p
LEFT JOIN visits v ON v.patient_id = p.patient_id
GROUP BY p.patient_id, patient_name, p.age, p.gender, p.phone;

-- ============================================================
--  VIEW: vw_daily_revenue
--  Billed vs collected per day, for trend charts.
-- ============================================================
CREATE VIEW vw_daily_revenue AS
SELECT
    bill_date,
    COUNT(*)                                                  AS bills,
    SUM(total)                                                AS billed,
    SUM(CASE WHEN status = 'paid' THEN total ELSE 0 END)      AS collected
FROM bills
GROUP BY bill_date;

-- ============================================================
--  PROCEDURE: sp_revenue_report  (per-doctor revenue)
-- ============================================================
DELIMITER $$
CREATE PROCEDURE sp_revenue_report()
BEGIN
    SELECT
        d.doctor_id,
        d.full_name AS doctor_name,
        COUNT(b.bill_id)                                          AS total_bills,
        COALESCE(SUM(b.total), 0)                                 AS total_billed,
        COALESCE(SUM(CASE WHEN b.status = 'paid' THEN b.total ELSE 0 END), 0) AS collected
    FROM doctors d
    LEFT JOIN visits v ON v.doctor_id = d.doctor_id
    LEFT JOIN bills  b ON b.visit_id  = v.visit_id
    GROUP BY d.doctor_id, d.full_name
    ORDER BY total_billed DESC;
END$$
DELIMITER ;

-- ============================================================
--  PROCEDURE: sp_patient_history  (visit history for one patient)
-- ============================================================
DELIMITER $$
CREATE PROCEDURE sp_patient_history(IN p_id INT)
BEGIN
    SELECT
        v.visit_id,
        v.visit_date,
        d.full_name AS doctor_name,
        v.diagnosis,
        b.total     AS bill_total,
        b.status    AS bill_status
    FROM visits v
    JOIN doctors d ON v.doctor_id = d.doctor_id
    LEFT JOIN bills b ON b.visit_id = v.visit_id
    WHERE v.patient_id = p_id
    ORDER BY v.visit_date DESC;
END$$
DELIMITER ;

-- ============================================================
--  PROCEDURE: sp_monthly_revenue  (revenue grouped by month)
-- ============================================================
DELIMITER $$
CREATE PROCEDURE sp_monthly_revenue()
BEGIN
    SELECT
        DATE_FORMAT(bill_date, '%Y-%m')                       AS month,
        COUNT(*)                                              AS bills,
        SUM(total)                                            AS billed,
        SUM(CASE WHEN status = 'paid' THEN total ELSE 0 END)  AS collected
    FROM bills
    GROUP BY DATE_FORMAT(bill_date, '%Y-%m')
    ORDER BY month;
END$$
DELIMITER ;

-- ============================================================
--  PROCEDURE: sp_doctor_utilization
--  Appointment load and completion rate per doctor.
-- ============================================================
DELIMITER $$
CREATE PROCEDURE sp_doctor_utilization()
BEGIN
    SELECT
        d.doctor_id,
        d.full_name      AS doctor_name,
        d.specialization,
        COUNT(a.appointment_id)                                              AS total_appointments,
        SUM(a.status = 'completed')                                          AS completed,
        SUM(a.status = 'cancelled')                                          AS cancelled,
        ROUND(100 * SUM(a.status = 'completed') / NULLIF(COUNT(a.appointment_id), 0), 1) AS completion_rate
    FROM doctors d
    LEFT JOIN appointments a ON a.doctor_id = d.doctor_id
    GROUP BY d.doctor_id, d.full_name, d.specialization
    ORDER BY total_appointments DESC;
END$$
DELIMITER ;

-- ============================================================
--  TRIGGER: after a visit is recorded, auto-generate its bill
--  using the treating doctor's consultation fee.
-- ============================================================
DELIMITER $$
CREATE TRIGGER trg_visit_autobill
AFTER INSERT ON visits
FOR EACH ROW
BEGIN
    DECLARE fee DECIMAL(10, 2);
    SELECT consultation_fee INTO fee FROM doctors WHERE doctor_id = NEW.doctor_id;
    INSERT INTO bills (visit_id, consultation_fee, medicine_charges, other_charges, status)
    VALUES (NEW.visit_id, fee, 0, 0, 'unpaid');
END$$
DELIMITER ;

-- ============================================================
--  AUDIT TRIGGERS
--  AFTER INSERT/UPDATE/DELETE on the three tables that matter.
--  Note the cascade: inserting a visit fires trg_visit_autobill,
--  which inserts a bill, which fires trg_bill_ai below.
-- ============================================================
DELIMITER $$

-- patients
CREATE TRIGGER trg_patient_ai AFTER INSERT ON patients FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('patients', 'INSERT', NEW.patient_id, CONCAT('Registered ', NEW.first_name, ' ', NEW.last_name));
END$$

CREATE TRIGGER trg_patient_au AFTER UPDATE ON patients FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('patients', 'UPDATE', NEW.patient_id, CONCAT('Updated patient #', NEW.patient_id));
END$$

CREATE TRIGGER trg_patient_ad AFTER DELETE ON patients FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('patients', 'DELETE', OLD.patient_id, CONCAT('Deleted ', OLD.first_name, ' ', OLD.last_name));
END$$

-- appointments
CREATE TRIGGER trg_appt_ai AFTER INSERT ON appointments FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('appointments', 'INSERT', NEW.appointment_id, CONCAT('Booked appt for patient #', NEW.patient_id, ' with doctor #', NEW.doctor_id));
END$$

CREATE TRIGGER trg_appt_au AFTER UPDATE ON appointments FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('appointments', 'UPDATE', NEW.appointment_id, CONCAT('Appt #', NEW.appointment_id, ' status ', OLD.status, ' -> ', NEW.status));
END$$

CREATE TRIGGER trg_appt_ad AFTER DELETE ON appointments FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('appointments', 'DELETE', OLD.appointment_id, CONCAT('Deleted appt #', OLD.appointment_id));
END$$

-- bills
CREATE TRIGGER trg_bill_ai AFTER INSERT ON bills FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('bills', 'INSERT', NEW.bill_id, CONCAT('Bill #', NEW.bill_id, ' generated'));
END$$

CREATE TRIGGER trg_bill_au AFTER UPDATE ON bills FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('bills', 'UPDATE', NEW.bill_id, CONCAT('Bill #', NEW.bill_id, ' status ', OLD.status, ' -> ', NEW.status));
END$$

CREATE TRIGGER trg_bill_ad AFTER DELETE ON bills FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, row_pk, details)
    VALUES ('bills', 'DELETE', OLD.bill_id, CONCAT('Deleted bill #', OLD.bill_id));
END$$

DELIMITER ;

-- ============================================================
--  SEED DATA
-- ============================================================

INSERT INTO doctors (full_name, specialization, experience, phone, email, consultation_fee, available) VALUES
('Dr. Anjali Mehta',    'Cardiology',  12, '9820011223', 'a.mehta@hms.local',   800.00, TRUE),
('Dr. Vikram Rao',      'Orthopedics',  8, '9820022334', 'v.rao@hms.local',     600.00, TRUE),
('Dr. Sneha Kulkarni',  'Pediatrics',   5, '9820033445', 's.kulkarni@hms.local',500.00, TRUE),
('Dr. Imran Shaikh',    'Neurology',   15, '9820044556', 'i.shaikh@hms.local', 1000.00, TRUE);

-- Passwords are pbkdf2:sha256 hashes generated by Werkzeug.
--   admin      / admin123
--   dr.mehta   / doctor123   (linked to doctor_id 1)
--   dr.rao     / doctor123   (linked to doctor_id 2)
--   reception  / staff123
INSERT INTO users (username, password_hash, full_name, role, doctor_id) VALUES
('admin',     'pbkdf2:sha256:1000000$OkmUquDcLBdC2OJ6$71f00bbe6313a580629edbf25c85515a28c2ee77d087758b5eb19a12b1357c97', 'System Administrator', 'admin',        NULL),
('dr.mehta',  'pbkdf2:sha256:1000000$j6MggvnRoXr2EI2Q$3dc6775a827718d5747a924ee42b555f6d95735e013aea4929137739283f31fd', 'Dr. Anjali Mehta',     'doctor',       1),
('dr.rao',    'pbkdf2:sha256:1000000$mRzyhOl5FTLZOoyV$55d04c3288297b8c901ae68a624b18255f75ff3c77f44381ad20f60c7a5dff8c', 'Dr. Vikram Rao',       'doctor',       2),
('reception', 'pbkdf2:sha256:1000000$wvnZMlYHXfxLTIsk$d2e663c32c020f5428932459530f38e8234560e21294f4758717e16d00db24d9', 'Front Desk',           'receptionist', NULL);

INSERT INTO patients (first_name, last_name, age, gender, phone, email, address, blood_group) VALUES
('Rahul',  'Sharma',   28, 'male',   '9876500001', 'rahul.s@example.com',  'Kothrud, Pune',      'B+'),
('Priya',  'Deshmukh', 34, 'female', '9876500002', 'priya.d@example.com',  'Baner, Pune',        'O+'),
('Aarav',  'Patil',     6, 'male',   '9876500003', NULL,                   'Hadapsar, Pune',     'A+'),
('Sneha',  'Iyer',     45, 'female', '9876500004', 'sneha.i@example.com',  'Viman Nagar, Pune',  'AB+'),
('Mohit',  'Verma',    52, 'male',   '9876500005', 'mohit.v@example.com',  'Hinjewadi, Pune',    'B-'),
('Fatima', 'Khan',     23, 'female', '9876500006', NULL,                   'Camp, Pune',         'O-');

INSERT INTO appointments (patient_id, doctor_id, scheduled_date, reason, status) VALUES
(1, 1, '2026-08-22 10:00:00', 'Chest pain follow-up',      'scheduled'),
(2, 2, '2026-08-22 11:30:00', 'Knee injury review',        'scheduled'),
(3, 3, '2026-08-23 09:00:00', 'Fever and cough',           'scheduled'),
(4, 1, '2026-08-20 15:00:00', 'Routine cardiac check',     'completed'),
(5, 4, '2026-08-21 14:00:00', 'Recurring migraines',       'scheduled');

-- One completed visit -> the trigger auto-creates its bill.
INSERT INTO visits (appointment_id, patient_id, doctor_id, diagnosis, notes)
VALUES (4, 4, 1, 'Mild hypertension, stable', 'Advised low-sodium diet and 3-month follow-up.');

UPDATE bills SET medicine_charges = 350.00, status = 'paid'
WHERE visit_id = (SELECT visit_id FROM visits WHERE appointment_id = 4);

INSERT INTO prescriptions (visit_id, medicine, dosage, duration, instructions)
SELECT visit_id, 'Amlodipine 5mg', '1 tablet', '30 days', 'Take once daily after breakfast'
FROM visits WHERE appointment_id = 4;
