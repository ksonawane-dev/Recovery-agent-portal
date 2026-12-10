import re
import sqlite3

from getpass import getpass

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from src.database import (
    database_session,
    add_audit_log
)
def validate_username(username):

    username = username.strip().lower()

    if not re.fullmatch(
        r"[a-z0-9_.-]{3,30}",
        username
    ):

        raise ValueError(
            "Username must contain 3–30 letters, "
            "numbers, dots, underscores or hyphens."
        )

    return username


def validate_password(password):

    if len(password) < 12:

        raise ValueError(
            "Password must contain at least 12 characters."
        )

    if len(password) > 128:

        raise ValueError(
            "Password cannot exceed 128 characters."
        )

    return True


def validate_full_name(full_name):

    full_name = full_name.strip()

    if not 2 <= len(full_name) <= 100:

        raise ValueError(
            "Full name must contain 2–100 characters."
        )

    return full_name

def require_role(conn, user_id, allowed_roles):

    user = conn.execute("""

        SELECT

            user_id,
            username,
            full_name,
            role,
            is_active

        FROM users

        WHERE user_id = ?

    """, (user_id,)).fetchone()

    if user is None:

        raise PermissionError(
            "User account not found."
        )

    if not user["is_active"]:

        raise PermissionError(
            "User account is inactive."
        )

    if user["role"] not in allowed_roles:

        raise PermissionError(
            "You do not have permission "
            "to perform this operation."
        )

    return dict(user)

def create_user(

    username,

    full_name,

    password,

    role,

    created_by=None

):

    username = validate_username(username)

    full_name = validate_full_name(full_name)

    validate_password(password)

    if role not in ["Manager", "Admin"]:

        raise ValueError("Invalid user role.")

    password_hash = generate_password_hash(
        password
    )

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        user_count = conn.execute("""

            SELECT COUNT(*) FROM users

        """).fetchone()[0]

        # Allow initial Admin creation only
        # when the users table is empty

        if user_count == 0:

            if role != "Admin" or created_by is not None:

                raise PermissionError(
                    "The first account must be an Admin."
                )

        else:

            if created_by is None:

                raise PermissionError(
                    "Admin authorization is required."
                )

            require_role(

                conn,

                created_by,

                ["Admin"]

            )

        existing_user = conn.execute("""

            SELECT user_id

            FROM users

            WHERE username = ?

        """, (username,)).fetchone()

        if existing_user:

            raise ValueError(
                "Username already exists."
            )

        cursor = conn.execute("""

            INSERT INTO users (

                username,

                full_name,

                password_hash,

                role,

                is_active

            )

            VALUES (?, ?, ?, ?, 1)

        """, (

            username,

            full_name,

            password_hash,

            role

        ))

        new_user_id = cursor.lastrowid

        add_audit_log(

            conn,

            action="CREATE_USER",

            user_id=created_by,

            entity_type="User",

            entity_id=str(new_user_id),

            description=(

                f"Created {role} account: {username}"

            )

        )

    return new_user_id

def authenticate_user(username, password):

    username = username.strip().lower()

    if not username or not password:

        return None

    if len(username) > 30 or len(password) > 128:

        return None

    with database_session() as conn:

        user = conn.execute("""

            SELECT

                user_id,

                username,

                full_name,

                password_hash,

                role,

                is_active

            FROM users

            WHERE username = ?

        """, (username,)).fetchone()

        if user is None:

            return None

        if not user["is_active"]:

            return None

        if not check_password_hash(

            user["password_hash"],

            password

        ):

            add_audit_log(

                conn,

                action="LOGIN_FAILED",

                user_id=user["user_id"],

                entity_type="User",

                entity_id=str(user["user_id"]),

                description="Invalid login credentials."

            )

            return None

        add_audit_log(

            conn,

            action="LOGIN_SUCCESS",

            user_id=user["user_id"],

            entity_type="User",

            entity_id=str(user["user_id"]),

            description="User logged in successfully."

        )

        return {

            "user_id": user["user_id"],

            "username": user["username"],

            "full_name": user["full_name"],

            "role": user["role"]

        }

def get_user_by_id(user_id):

    with database_session() as conn:

        user = conn.execute("""

            SELECT

                user_id,

                username,

                full_name,

                role,

                is_active

            FROM users

            WHERE user_id = ?

        """, (user_id,)).fetchone()

    if user is None:

        return None

    return dict(user)

def record_logout(user_id):

    with database_session() as conn:

        add_audit_log(

            conn,

            action="LOGOUT",

            user_id=user_id,

            entity_type="User",

            entity_id=str(user_id),

            description="User logged out."

        )

def setup_initial_accounts():

    with database_session() as conn:

        user_count = conn.execute("""

            SELECT COUNT(*) FROM users

        """).fetchone()[0]

    if user_count == 0:

        print("\nCREATE INITIAL ADMIN ACCOUNT")

        username = input("Admin username: ")

        full_name = input("Admin full name: ")

        password = getpass("Admin password: ")

        confirm = getpass("Confirm password: ")

        if password != confirm:

            raise ValueError(
                "Passwords do not match."
            )

        admin_id = create_user(

            username,

            full_name,

            password,

            "Admin"

        )

        print(
            "Admin account created successfully."
        )

    else:

        print("\nADMIN AUTHENTICATION REQUIRED")

        username = input("Admin username: ")

        password = getpass("Admin password: ")

        admin = authenticate_user(

            username,

            password

        )

        if admin is None or admin["role"] != "Admin":

            raise PermissionError(
                "Invalid Admin credentials."
            )

        admin_id = admin["user_id"]

    with database_session() as conn:

        manager_count = conn.execute("""

            SELECT COUNT(*)

            FROM users

            WHERE role = 'Manager'

            AND is_active = 1

        """).fetchone()[0]

    if manager_count > 0:

        print(
            "An active Manager account already exists."
        )

        return

    print("\nCREATE MANAGER ACCOUNT")

    username = input("Manager username: ")

    full_name = input("Manager full name: ")

    password = getpass("Manager password: ")

    confirm = getpass("Confirm password: ")

    if password != confirm:

        raise ValueError(
            "Passwords do not match."
        )

    create_user(

        username,

        full_name,

        password,

        "Manager",

        created_by=admin_id

    )

    print("Manager account created successfully.")

def verify_authentication():

    print("\nAUTHENTICATION VERIFICATION")

    username = input("Manager username: ")

    password = getpass("Manager password: ")

    # Test correct credentials

    user = authenticate_user(

        username,

        password

    )

    if user is None or user["role"] != "Manager":

        raise ValueError(
            "Manager authentication failed."
        )

    print("Correct credentials test: PASSED")

    # Test incorrect password

    wrong_password = password + "_incorrect"

    assert authenticate_user(

        username,

        wrong_password

    ) is None

    print("Incorrect password rejection: PASSED")

    # Test nonexistent username

    assert authenticate_user(

        "!invalid-user!",

        "invalid-password"

    ) is None

    print("Invalid username rejection: PASSED")

    # Test authorization

    with database_session() as conn:

        require_role(

            conn,

            user["user_id"],

            ["Manager"]

        )

        print("Manager authorization: PASSED")

        try:

            require_role(

                conn,

                user["user_id"],

                ["Admin"]

            )

        except PermissionError:

            print("Unauthorized access rejection: PASSED")

        else:

            raise AssertionError(
                "Unauthorized access was allowed."
            )

        stored_hash = conn.execute("""

            SELECT password_hash

            FROM users

            WHERE user_id = ?

        """, (user["user_id"],)).fetchone()[0]

        assert stored_hash != password

        assert check_password_hash(

            stored_hash,

            password

        )

        print("Password hashing verification: PASSED")

        # Test inactive account rejection
        # using a temporary transaction

        conn.execute("SAVEPOINT inactive_test")

        try:

            conn.execute("""

                UPDATE users

                SET is_active = 0

                WHERE user_id = ?

            """, (user["user_id"],))

            try:

                require_role(

                    conn,

                    user["user_id"],

                    ["Manager"]

                )

            except PermissionError:

                print("Inactive account rejection: PASSED")

            else:

                raise AssertionError(
                    "Inactive account was authorized."
                )

        finally:

            conn.execute(
                "ROLLBACK TO inactive_test"
            )

            conn.execute(
                "RELEASE inactive_test"
            )

    record_logout(user["user_id"])

    print("\nAll authentication checks passed.")

if __name__ == "__main__":

    try:

        setup_initial_accounts()

        verify_authentication()

    except (

        ValueError,

        PermissionError,

        sqlite3.Error

    ) as error:

        print(f"\nError: {error}")

        raise SystemExit(1)
