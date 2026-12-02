import os
import secrets
import warnings


def _is_production():
    """True when running on a deployed host (Vercel, Heroku-style DATABASE_URL, or FLASK_ENV=production)."""
    return bool(
        os.environ.get('VERCEL')
        or os.environ.get('DATABASE_URL')
        or os.environ.get('FLASK_ENV') == 'production'
    )


def _secret_key():
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    if _is_production():
        raise RuntimeError(
            'SECRET_KEY environment variable is not set. Set it to a long random value '
            '(e.g. python -c "import secrets; print(secrets.token_hex(32))") before deploying.'
        )
    # Local development only: random per-process key (sessions reset on restart).
    warnings.warn('SECRET_KEY not set; using a random development key.')
    return secrets.token_hex(32)


class Config:
    SECRET_KEY = _secret_key()

    # Use Vercel DATABASE_URL if available, otherwise fallback to local SQLite
    database_url = os.environ.get('DATABASE_URL')
    # Name the driver explicitly: SQLAlchemy 2.1 defaults "postgresql://" to psycopg 3,
    # but this project installs psycopg2 (psycopg2-binary in requirements.txt).
    if database_url and database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif database_url and database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg2://", 1)

    SQLALCHEMY_DATABASE_URI = database_url or 'sqlite:///hmdbms.sql'

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Uploads (medical documents) are capped at 5 MB; allow a little overhead for the form
    MAX_CONTENT_LENGTH = 6 * 1024 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = _is_production()
    REMEMBER_COOKIE_SECURE = _is_production()
