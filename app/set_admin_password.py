"""Vaihda admin-salasana: tallentaa vain PBKDF2-hashin tietokantaan.

Käyttö (feedback-käyttäjänä, app-kansiossa):  python set_admin_password.py
"""
from __future__ import annotations

import getpass
import sys

from db import init_db, set_admin_password

MIN_LENGTH = 12


def main() -> int:
    first = getpass.getpass("Uusi admin-salasana: ")
    if len(first) < MIN_LENGTH:
        print(f"Liian lyhyt. Vähintään {MIN_LENGTH} merkkiä.", file=sys.stderr)
        return 1
    if getpass.getpass("Sama uudelleen: ") != first:
        print("Salasanat eivät täsmää. Mitään ei muutettu.", file=sys.stderr)
        return 1
    init_db()
    set_admin_password(first)
    print("Tallennettu. Voit nyt poistaa ADMIN_PASSWORD-rivin .env-tiedostosta.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
