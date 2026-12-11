"""Application configuration settings loaded from environment variables."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base configuration for AI Study Weakness Analyser."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-ai-study-weakness-analyser-key-2026")
    INSTANCE_DIR = BASE_DIR / "instance"
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{(INSTANCE_DIR / 'database.db').as_posix()}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    AUTO_CREATE_SCHEMA = False
    AUTO_SEED_DEMO_DATA = os.environ.get(
        "AUTO_SEED_DEMO_DATA", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}

    MAIL_SERVER = os.environ.get("MAIL_SERVER", "smtp.gmail.com").strip()
    MAIL_PORT = os.environ.get("MAIL_PORT", "587")
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "").strip()
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER", "").strip()
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    MAIL_USE_SSL = os.environ.get("MAIL_USE_SSL", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    EMAIL_VERIFICATION_EXPIRATION = int(
        os.environ.get("EMAIL_VERIFICATION_EXPIRATION", "86400")
    )
    EMAIL_OTP_EXPIRATION = int(os.environ.get("EMAIL_OTP_EXPIRATION", "600"))
    EMAIL_OTP_MAX_ATTEMPTS = int(os.environ.get("EMAIL_OTP_MAX_ATTEMPTS", "5"))
    EMAIL_OTP_RESEND_COOLDOWN = int(
        os.environ.get("EMAIL_OTP_RESEND_COOLDOWN", "60")
    )
    PASSWORD_RESET_EXPIRATION = int(
        os.environ.get("PASSWORD_RESET_EXPIRATION", "1800")
    )

    # Optional Google Gemini API configuration (server-side only)
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip()

    # Session security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"


class TestingConfig(Config):
    """Configuration used by pytest automated tests."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    GEMINI_API_KEY = ""
    AUTO_CREATE_SCHEMA = True
    AUTO_SEED_DEMO_DATA = False
