"""
Database access helpers.

Connections come from a MySQL connection pool created once on first use.
Opening a fresh TCP connection per request is wasteful; a pool hands back
an already-open connection and returns it when the request is done.

The get_cursor context manager guarantees cleanup in a finally block and
leaves every pooled connection in a clean state (committed or rolled back)
before it goes back to the pool, so no open transaction leaks across
requests.
"""
from contextlib import contextmanager

import mysql.connector
from mysql.connector import Error
from mysql.connector.pooling import MySQLConnectionPool

from config import Config

# Lazily created so importing this module (e.g. from init_db.py, before the
# database exists) does not try to open connections.
_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        _pool = MySQLConnectionPool(
            pool_name="hms_pool",
            pool_size=Config.DB_POOL_SIZE,
            pool_reset_session=True,
            host=Config.DB_HOST,
            port=Config.DB_PORT,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            database=Config.DB_NAME,
        )
    return _pool


def get_db_connection():
    """Borrow a connection from the pool (call .close() to return it)."""
    return _get_pool().get_connection()


@contextmanager
def get_cursor(dictionary=True, commit=False):
    """
    Yields a cursor and guarantees cleanup.

        with get_cursor() as cur:                 # read
            cur.execute("SELECT ...")
            rows = cur.fetchall()

        with get_cursor(commit=True) as cur:      # write
            cur.execute("INSERT ...")

    On success the transaction is committed (write) or rolled back (read,
    to release the InnoDB snapshot). On any error it is rolled back and the
    exception re-raised so the caller can turn it into a clean JSON error.
    The connection is always returned to the pool.
    """
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=dictionary)
    try:
        yield cursor
        if commit:
            conn.commit()
        else:
            # End the read transaction so the next borrower of this pooled
            # connection starts with a fresh snapshot.
            conn.rollback()
    except Error:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()  # returns the connection to the pool


def test_connection():
    try:
        with get_cursor() as cur:
            cur.execute("SELECT DATABASE() AS db;")
            print(f"Connected to database: {cur.fetchone()['db']}")
            cur.execute("SHOW TABLES;")
            print("Tables:")
            for row in cur.fetchall():
                print(f"  - {list(row.values())[0]}")
        return True
    except Exception as e:
        print(f"Connection test failed: {e}")
        return False


if __name__ == "__main__":
    test_connection()
