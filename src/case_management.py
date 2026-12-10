import json
import math
import uuid

import pandas as pd

from src.database import (
    database_session,
    add_audit_log
)

from src.authentication import require_role

from src.prediction import (
    prepare_input_data,
    predict_single_case
)

from src.prioritization import (
    load_priority_settings,
    calculate_priority
)

def validate_case_details(
    loan_id,
    customer_name,
    region,
    complexity,
    outstanding_balance,
    days_since_last_contact
):

    loan_id = str(loan_id).strip()
    customer_name = str(customer_name or "").strip()
    region = str(region).strip()

    if not loan_id or len(loan_id) > 100:
        raise ValueError("Invalid loan ID.")

    if len(customer_name) > 100:
        raise ValueError("Customer name is too long.")

    if not region or len(region) > 100:
        raise ValueError("Invalid region.")

    if complexity not in [
        "Simple", "Moderate", "Complex"
    ]:
        raise ValueError("Invalid case complexity.")

    outstanding_balance = float(outstanding_balance)
    days_since_last_contact = float(days_since_last_contact)

    if (
        not math.isfinite(outstanding_balance)
        or outstanding_balance < 0
    ):
        raise ValueError("Invalid outstanding balance.")

    if (
        not math.isfinite(days_since_last_contact)
        or days_since_last_contact < 0
        or not days_since_last_contact.is_integer()
    ):
        raise ValueError(
            "Contact days must be a non-negative integer."
        )

    return {
        "loan_id": loan_id,
        "customer_name": customer_name,
        "region": region.title(),
        "complexity": complexity,
        "outstanding_balance": outstanding_balance,
        "days_since_last_contact": int(days_since_last_contact)
    }

def serialize_model_features(features):

    prepared = prepare_input_data(features)

    if len(prepared) != 1:
        raise ValueError(
            "Exactly one recovery case is required."
        )

    return prepared.to_json(
        orient="records"
    )

def prepare_case_features(features):

    serialized = serialize_model_features(features)

    feature_dictionary = json.loads(serialized)[0]

    return feature_dictionary

def add_case(
    user_id,
    loan_id,
    customer_name,
    region,
    complexity,
    outstanding_balance,
    days_since_last_contact,
    model_features
):

    details = validate_case_details(
        loan_id,
        customer_name,
        region,
        complexity,
        outstanding_balance,
        days_since_last_contact
    )

    with database_session() as conn:
        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

    features = prepare_case_features(model_features)

    prediction = predict_single_case(features)

    case_id = "C-" + uuid.uuid4().hex[:12].upper()

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        existing = conn.execute("""

            SELECT case_id
            FROM recovery_cases
            WHERE loan_id = ?

        """, (details["loan_id"],)).fetchone()

        if existing:
            raise ValueError(
                "A case already exists for this loan ID."
            )

        settings = load_priority_settings(conn)

        priority = calculate_priority(
            prediction["model_rank_score"],
            details["outstanding_balance"],
            details["days_since_last_contact"],
            settings
        )

        conn.execute("""

            INSERT INTO recovery_cases (

                case_id,
                loan_id,
                customer_name,
                region,
                complexity,
                outstanding_balance,
                days_since_last_contact,
                model_features,
                model_score,
                model_rank_score,
                balance_score,
                urgency_score,
                priority_score,
                priority_category,
                case_status,
                data_source

            )

            VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?
            )

        """, (

            case_id,
            details["loan_id"],
            details["customer_name"],
            details["region"],
            details["complexity"],
            details["outstanding_balance"],
            details["days_since_last_contact"],
            json.dumps(features, allow_nan=False),
            prediction["model_score"],
            prediction["model_rank_score"],
            priority["balance_score"],
            priority["urgency_score"],
            priority["priority_score"],
            priority["priority_category"],
            "Pending",
            "Manual"

        ))

        conn.execute("""

            UPDATE recommendations
            SET status = 'Expired',
                review_reason = 'New recovery case added.'
            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="CREATE_CASE",
            user_id=user_id,
            entity_type="RecoveryCase",
            entity_id=case_id,
            description="New recovery case registered."
        )

    return case_id

def get_cases(user_id):

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        cases = pd.read_sql_query("""

            SELECT

                case_id,
                loan_id,
                customer_name,
                region,
                complexity,
                outstanding_balance,
                days_since_last_contact,
                model_score,
                model_rank_score,
                priority_score,
                priority_category,
                case_status,
                data_source,
                created_at,
                updated_at

            FROM recovery_cases

            ORDER BY priority_score DESC, case_id

        """, conn)

    return cases

def get_case_by_id(user_id, case_id):

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        record = conn.execute("""

            SELECT *
            FROM recovery_cases
            WHERE case_id = ?

        """, (case_id,)).fetchone()

    if record is None:
        raise ValueError(
            f"Case not found: {case_id}"
        )

    result = dict(record)

    if result["model_features"]:

        result["model_features"] = json.loads(
            result["model_features"]
        )

    return result

def update_case(
    user_id,
    case_id,
    customer_name,
    region,
    complexity,
    outstanding_balance,
    days_since_last_contact
):

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        record = conn.execute("""

            SELECT *
            FROM recovery_cases
            WHERE case_id = ?

        """, (case_id,)).fetchone()

        if record is None:
            raise ValueError("Case not found.")

        if record["case_status"] == "Closed":
            raise ValueError(
                "Closed cases cannot be edited."
            )

        details = validate_case_details(
            record["loan_id"],
            customer_name,
            region,
            complexity,
            outstanding_balance,
            days_since_last_contact
        )

        active_assignment = conn.execute("""

            SELECT assignment_id
            FROM assignments
            WHERE case_id = ?
            AND assignment_status = 'Active'

        """, (case_id,)).fetchone()

        if active_assignment and (

            details["region"] != record["region"]

            or

            details["complexity"] != record["complexity"]

        ):
            raise ValueError(
                "Region or complexity cannot be changed "
                "while an active assignment exists."
            )

        settings = load_priority_settings(conn)

        priority = calculate_priority(
            record["model_rank_score"],
            details["outstanding_balance"],
            details["days_since_last_contact"],
            settings
        )

        conn.execute("""

            UPDATE recovery_cases

            SET

                customer_name = ?,
                region = ?,
                complexity = ?,
                outstanding_balance = ?,
                days_since_last_contact = ?,
                balance_score = ?,
                urgency_score = ?,
                priority_score = ?,
                priority_category = ?,
                updated_at = CURRENT_TIMESTAMP

            WHERE case_id = ?

        """, (

            details["customer_name"],
            details["region"],
            details["complexity"],
            details["outstanding_balance"],
            details["days_since_last_contact"],
            priority["balance_score"],
            priority["urgency_score"],
            priority["priority_score"],
            priority["priority_category"],
            case_id

        ))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Recovery case updated.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="UPDATE_CASE",
            user_id=user_id,
            entity_type="RecoveryCase",
            entity_id=case_id,
            description="Recovery case details updated."
        )

    return priority

def update_case_model_features(
    user_id,
    case_id,
    model_features
):

    with database_session() as conn:
        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

    features = prepare_case_features(model_features)

    prediction = predict_single_case(features)

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        record = conn.execute("""

            SELECT *
            FROM recovery_cases
            WHERE case_id = ?

        """, (case_id,)).fetchone()

        if record is None:
            raise ValueError("Case not found.")

        if record["case_status"] == "Closed":
            raise ValueError(
                "Closed cases cannot be edited."
            )

        settings = load_priority_settings(conn)

        priority = calculate_priority(
            prediction["model_rank_score"],
            record["outstanding_balance"],
            record["days_since_last_contact"],
            settings
        )

        conn.execute("""

            UPDATE recovery_cases

            SET

                model_features = ?,
                model_score = ?,
                model_rank_score = ?,
                balance_score = ?,
                urgency_score = ?,
                priority_score = ?,
                priority_category = ?,
                updated_at = CURRENT_TIMESTAMP

            WHERE case_id = ?

        """, (

            json.dumps(features, allow_nan=False),
            prediction["model_score"],
            prediction["model_rank_score"],
            priority["balance_score"],
            priority["urgency_score"],
            priority["priority_score"],
            priority["priority_category"],
            case_id

        ))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Model inputs corrected.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="UPDATE_MODEL_FEATURES",
            user_id=user_id,
            entity_type="RecoveryCase",
            entity_id=case_id,
            description="Model inputs and scores updated."
        )

    return {
        **prediction,
        **priority
    }

def verify_case_management():

    import tempfile
    import sqlite3

    from pathlib import Path
    import src.database as database

    original_db_path = database.DB_PATH

    with tempfile.TemporaryDirectory() as temp_dir:

        test_db_path = Path(temp_dir) / "test_recovery.db"

        source = sqlite3.connect(original_db_path)
        destination = sqlite3.connect(test_db_path)

        try:
            source.backup(destination)
        finally:
            source.close()
            destination.close()

        database.DB_PATH = test_db_path

        try:

            with database_session() as conn:

                manager = conn.execute("""

                    SELECT user_id
                    FROM users
                    WHERE role = 'Manager'
                    AND is_active = 1
                    LIMIT 1

                """).fetchone()

            if manager is None:
                raise ValueError(
                    "No active Manager account found."
                )

            user_id = manager["user_id"]

            cases = get_cases(user_id)

            original_count = len(cases)

            print("Initial cases:", original_count)

            sample = get_case_by_id(
                user_id,
                "C001"
            )

            # Test case creation

            case_id = add_case(
                user_id=user_id,
                loan_id="TEST-" + uuid.uuid4().hex,
                customer_name="Test Customer",
                region="Pune",
                complexity="Simple",
                outstanding_balance=50000,
                days_since_last_contact=30,
                model_features=sample["model_features"]
            )

            created = get_case_by_id(
                user_id,
                case_id
            )

            assert created["case_status"] == "Pending"

            assert created["model_score"] is not None

            assert created["priority_score"] is not None

            assert len(get_cases(user_id)) == original_count + 1

            print("\nCase creation: PASSED")
            print("Generated CaseID:", case_id)
            print("Model score:", created["model_score"])
            print("Priority score:", created["priority_score"])

            # Test operational update

            updated = update_case(
                user_id=user_id,
                case_id=case_id,
                customer_name="Updated Test Customer",
                region="Pune",
                complexity="Simple",
                outstanding_balance=90000,
                days_since_last_contact=80
            )

            assert (
                updated["priority_score"]
                > created["priority_score"]
            )

            print("\nCase update: PASSED")
            print("Updated priority:", updated["priority_score"])

            # Test model feature update

            result = update_case_model_features(
                user_id,
                case_id,
                sample["model_features"]
            )

            assert math.isclose(
                result["model_score"],
                created["model_score"],
                abs_tol=1e-6
            )

            print("Model feature update: PASSED")

            # Test duplicate loan ID

            try:

                add_case(
                    user_id=user_id,
                    loan_id=created["loan_id"],
                    customer_name="Duplicate Customer",
                    region="Pune",
                    complexity="Simple",
                    outstanding_balance=50000,
                    days_since_last_contact=30,
                    model_features=sample["model_features"]
                )

            except ValueError as error:

                if "already exists" not in str(error):
                    raise

                print("Duplicate loan rejection: PASSED")

            else:

                raise AssertionError(
                    "Duplicate loan was accepted."
                )

            # Test invalid balance

            try:

                validate_case_details(
                    "TEST-INVALID",
                    "Test Customer",
                    "Pune",
                    "Simple",
                    -500,
                    30
                )

            except ValueError:

                print("Invalid balance rejection: PASSED")

            else:

                raise AssertionError(
                    "Invalid balance was accepted."
                )

            # Test unauthorized access

            try:

                get_cases(-1)

            except PermissionError:

                print("Unauthorized access rejection: PASSED")

            else:

                raise AssertionError(
                    "Unauthorized access was allowed."
                )

            # Check audit logs

            with database_session() as conn:

                logs = conn.execute("""

                    SELECT COUNT(*)
                    FROM audit_logs
                    WHERE entity_id = ?
                    AND entity_type = 'RecoveryCase'

                """, (case_id,)).fetchone()[0]

            assert logs == 3

            print("Audit logging: PASSED")

            print("\nAll case management tests passed.")

        finally:

            database.DB_PATH = original_db_path

    print("Temporary test database removed.")
    print("Original database remains unchanged.")

if __name__ == "__main__":

    verify_case_management()