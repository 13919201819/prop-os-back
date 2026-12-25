import re
from typing import Optional

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def normalize_and_validate_email(
    raw: Optional[str],
    *,
    required: bool = False,
    field_name: str = "Email address",
) -> Optional[str]:
    clean = (raw or "").strip().lower()
    if not clean:
        if required:
            raise ValueError(f"{field_name} is required.")
        return "" if raw == "" else None
    if len(clean) > 254 or ".." in clean or not EMAIL_REGEX.match(clean):
        raise ValueError(f"Invalid {field_name.lower()} format: '{raw}'.")
    return clean


def normalize_and_validate_phone(
    raw: Optional[str],
    *,
    required: bool = False,
    field_name: str = "Phone number",
) -> Optional[str]:
    clean = (raw or "").strip()
    if not clean:
        if required:
            raise ValueError(f"{field_name} is required.")
        return "" if raw == "" else None
    if re.search(r"[a-zA-Z]", clean):
        raise ValueError(f"{field_name} must contain digits only (no letters).")
    digits = re.sub(r"\D", "", clean)
    if len(digits) < 10 or len(digits) > 15:
        raise ValueError(f"Invalid {field_name.lower()}: must have 10 to 15 digits.")
    if len(set(digits)) == 1 and len(digits) >= 10:
        raise ValueError(f"Invalid {field_name.lower()}: please enter a real number.")
    return clean
