"""
One-command database setup:  python init_db.py

Reads schema.sql and executes it against your MySQL/MariaDB server using
only the Python connector (no `mysql` CLI needed). It understands the
DELIMITER blocks used for the trigger and stored procedures, so the whole
file runs as-is.

Requires a running server and the connection values in .env (or the
defaults in config.py).
"""
import re
import sys
import mysql.connector
from mysql.connector import Error

from config import Config


def split_statements(sql):
    """
    Split a .sql script into executable statements, honoring
    `DELIMITER $$ ... $$` blocks (used for the trigger and procedures).
    """
    statements = []
    delimiter = ";"
    buffer = ""

    for line in sql.splitlines():
        stripped = line.strip()

        # Handle a delimiter change directive (client-side only).
        m = re.match(r"^DELIMITER\s+(\S+)$", stripped, re.IGNORECASE)
        if m:
            delimiter = m.group(1)
            continue

        # Skip standalone SQL line comments.
        if stripped.startswith("--") or stripped == "":
            # Keep blank lines inside a buffer so procedure bodies stay intact,
            # but drop pure comment lines.
            if stripped.startswith("--"):
                continue

        buffer += line + "\n"

        if buffer.rstrip().endswith(delimiter):
            stmt = buffer.rstrip()
            stmt = stmt[: -len(delimiter)].strip()
            if stmt:
                statements.append(stmt)
            buffer = ""

    if buffer.strip():
        statements.append(buffer.strip())
    return statements


def main():
    with open("schema.sql", "r", encoding="utf-8") as f:
        sql = f.read()

    statements = split_statements(sql)

    try:
        # Connect without selecting a database (schema.sql creates it).
        conn = mysql.connector.connect(**Config.db_params())
        cursor = conn.cursor()
        print(f"Connected to {Config.DB_HOST}:{Config.DB_PORT}. Running {len(statements)} statements...")

        for stmt in statements:
            cursor.execute(stmt)
            # Drain any result sets (e.g. from SELECT ... INTO in triggers).
            try:
                cursor.fetchall()
            except Error:
                pass

        conn.commit()
        cursor.close()
        conn.close()
        print("Database 'hms' created and seeded successfully.")
        print("Login with:  admin / admin123   (see README for all accounts)")
    except Error as e:
        print(f"Setup failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
