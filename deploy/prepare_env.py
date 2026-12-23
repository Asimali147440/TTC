"""Used by connect_supabase (.bat / .command): creates .env if needed and makes sure it has the Supabase slots.

Existing values are never changed. Exit code 0: DATABASE_URL is still blank. Exit code 3: it is filled in.
"""
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLOTS = ("DATABASE_URL", "SUPABASE_DB_PASSWORD", "SUPABASE_URL", "SUPABASE_SECRET_KEY")
SECTION = re.compile(r"^# --- Supabase: .*?(?=^\s*$)", flags=re.M | re.S)


def read_slot(text, name):
    """The value, or None when the line is not there."""
    match = re.search(rf"^[ \t]*{name}[ \t]*=[ \t]*(.*?)[ \t\r]*$", text, flags=re.M)
    return match.group(1) if match else None


def main():
    env = ROOT / ".env"
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    if env.exists():
        text = env.read_text(encoding="utf-8-sig")
        missing = [name for name in SLOTS if read_slot(text, name) is None]
        if missing:
            section = SECTION.search(example).group(0)
            for name in set(SLOTS) - set(missing):
                section = section.replace(f"\n{name}=", f"\n# (already filled in below) {name}")
            text = section + "\n" + text
    else:
        text = re.sub(r"^SECRET_KEY=.*$", "SECRET_KEY=" + secrets.token_urlsafe(64), example, flags=re.M)
    env.write_text(text, encoding="utf-8")
    env.chmod(0o600)
    return 3 if read_slot(text, "DATABASE_URL") else 0


if __name__ == "__main__":
    sys.exit(main())
