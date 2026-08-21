"""
Central configuration. All secrets and DB settings come from the
environment (loaded from a .env file if present), never hardcoded.

Copy .env.example to .env and fill in your values before running.
"""
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv is optional; env vars still work without it.
    pass


class Config:
    # --- Flask ---
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me-in-production")
    DEBUG = os.environ.get("FLASK_DEBUG", "True").lower() == "true"
    PORT = int(os.environ.get("PORT", 5002))

    # --- Database ---
    DB_HOST = os.environ.get("DB_HOST", "localhost")
    DB_PORT = int(os.environ.get("DB_PORT", 3306))
    DB_USER = os.environ.get("DB_USER", "root")
    DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
    DB_NAME = os.environ.get("DB_NAME", "hms")

    # Connection pool size. One pooled connection is held per concurrent
    # request; 10 is comfortable for a dev / demo workload.
    DB_POOL_SIZE = int(os.environ.get("DB_POOL_SIZE", 10))

    @classmethod
    def db_params(cls):
        """Keyword args for mysql.connector.connect (without the database),
        used by init_db.py to create the database before it exists."""
        return {
            "host": cls.DB_HOST,
            "port": cls.DB_PORT,
            "user": cls.DB_USER,
            "password": cls.DB_PASSWORD,
        }
