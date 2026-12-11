"""Signed time-limited token helpers for email verification and password reset."""

import hmac
import hashlib
import secrets
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

EMAIL_VERIFICATION_SALT = "email-verification-v1"
PASSWORD_RESET_SALT = "password-reset-v1"


def generate_email_otp(secret_key: str, user_id: int, email: str) -> tuple[str, str]:
    """Generate a six-digit code and its keyed digest for storage."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    digest = _email_otp_digest(secret_key, user_id, email, code)
    return code, digest


def verify_email_otp(
    secret_key: str, user_id: int, email: str, code: str, stored_digest: str
) -> bool:
    """Check a submitted code against its keyed digest."""
    candidate = _email_otp_digest(secret_key, user_id, email, code)
    return hmac.compare_digest(candidate, stored_digest)


def _email_otp_digest(secret_key: str, user_id: int, email: str, code: str) -> str:
    payload = f"{user_id}:{email.strip().lower()}:{code}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _password_fingerprint(password_hash: str) -> str:
    """Return a short hash prefix so reset tokens invalidate once password changes."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def generate_verification_token(secret_key: str, user_id: int, email: str) -> str:
    """Create a signed token encoding the user ID and email address."""
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(
        {"user_id": user_id, "email": email.strip().lower()},
        salt=EMAIL_VERIFICATION_SALT,
    )


def verify_verification_token(
    secret_key: str, token: str, max_age: int = 86400
) -> dict | None:
    """Validate an email verification token and return payload or None."""
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        data = serializer.loads(token, salt=EMAIL_VERIFICATION_SALT, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("user_id"), int) or not isinstance(data.get("email"), str):
        return None
    return data


def generate_password_reset_token(
    secret_key: str, user_id: int, password_hash: str
) -> str:
    """Create a signed single-use password reset token."""
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(
        {"user_id": user_id, "pw_fp": _password_fingerprint(password_hash)},
        salt=PASSWORD_RESET_SALT,
    )


def verify_password_reset_token(
    secret_key: str,
    token: str,
    current_password_hash: str | None = None,
    max_age: int = 1800,
) -> dict | None:
    """Validate a password reset token; optionally verify password fingerprint."""
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        data = serializer.loads(token, salt=PASSWORD_RESET_SALT, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("user_id"), int) or not isinstance(data.get("pw_fp"), str):
        return None
    if current_password_hash is not None:
        if data["pw_fp"] != _password_fingerprint(current_password_hash):
            return None
    return data


def password_token_matches_user(payload: dict, password_hash: str) -> bool:
    """Return True if the token payload fingerprint matches the user's current password hash."""
    return payload.get("pw_fp") == _password_fingerprint(password_hash)
