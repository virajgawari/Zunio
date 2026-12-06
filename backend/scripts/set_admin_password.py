"""Set the founder admin login (email + password hash) in the root .env.

Run it yourself in a terminal:  python backend/scripts/set_admin_password.py
The password is read with getpass (not echoed) and only its PBKDF2 hash is stored.
"""

from __future__ import annotations

import getpass
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.auth import hash_password  # noqa: E402

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


def _upsert(lines: list[str], key: str, value: str) -> list[str]:
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    new_line = f"{key}={value}"
    out, done = [], False
    for line in lines:
        if pattern.match(line):
            if not done:
                out.append(new_line)
                done = True
            continue
        out.append(line)
    if not done:
        out.append(new_line)
    return out


def main() -> int:
    email = input("Founder admin email: ").strip().lower()
    if "@" not in email:
        print("That doesn't look like an email.")
        return 1
    password = getpass.getpass("New admin password (min 8 chars): ")
    if getpass.getpass("Repeat password: ") != password:
        print("Passwords don't match.")
        return 1
    try:
        pw_hash = hash_password(password)
    except ValueError as exc:
        print(exc)
        return 1

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    lines = _upsert(lines, "FOUNDER_ADMIN_EMAIL", email)
    # Single quotes keep dotenv from expanding the "$" separators in the hash.
    lines = _upsert(lines, "FOUNDER_ADMIN_PASSWORD_HASH", f"'{pw_hash}'")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved admin login for {email} to {ENV_PATH}. Restart the backend to apply it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
