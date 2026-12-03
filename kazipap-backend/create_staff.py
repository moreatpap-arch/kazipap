
import sqlite3
from getpass import getpass
from pathlib import Path

from pwdlib import PasswordHash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "kazipap.db"
password_hash = PasswordHash.recommended()


def main():
    email = input("Staff email: ").strip().lower()
    if not email or "@" not in email:
        print("Please enter a valid email address.")
        return

    password = getpass("Staff password (input hidden): ")
    if len(password) < 12:
        print("Use a password with at least 12 characters.")
        return

    confirm_password = getpass("Confirm password: ")
    if password != confirm_password:
        print("Passwords do not match.")
        return

    hashed_password = password_hash.hash(password)

    try:
        with sqlite3.connect(DB_PATH) as connection:
            columns = {
                column[1]
                for column in connection.execute(
                    "PRAGMA table_info(users)"
                ).fetchall()
            }

            required = {
                "id", "email", "phone", "role",
                "created_at", "password_hash"
            }
            if not required.issubset(columns):
                print("Database schema is not ready. No account created.")
                return

            existing = connection.execute(
                "SELECT id FROM users WHERE email = ?",
                (email,),
            ).fetchone()

            if existing:
                print("That email already exists. No changes made.")
                return

            connection.execute(
                """
                INSERT INTO users (email, phone, role, password_hash)
                VALUES (?, NULL, 'staff', ?)
                """,
                (email, hashed_password),
            )

        print("Staff account created successfully.")
        print("Keep the email private to your intended staff user.")
        print("You can now test staff login through POST /login.")

    except sqlite3.Error as error:
        print(f"Database error. No account confirmed: {error}")


if __name__ == "__main__":
    main()
