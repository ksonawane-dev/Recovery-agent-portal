import math

from src.database import (
    database_session,
    add_audit_log
)

from src.authentication import require_role

from src.prioritization import (
    load_priority_settings,
    validate_priority_settings,
    calculate_priority
)


DEFAULT_SETTINGS = {
    "model_weight": 0.50,
    "balance_weight": 0.30,
    "urgency_weight": 0.20,
    "high_priority_threshold": 70,
    "medium_priority_threshold": 40,
    "balance_reference": 100000,
    "urgency_reference": 90
}

def get_settings(user_id):

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        settings = load_priority_settings(conn)

    return settings

def update_settings(user_id, new_settings):

    if set(new_settings.keys()) != set(DEFAULT_SETTINGS.keys()):

        raise ValueError(
            "All seven priority settings are required."
        )

    settings = {
        key: float(value)
        for key, value in new_settings.items()
    }

    validate_priority_settings(settings)

    if settings["medium_priority_threshold"] <= 0:

        raise ValueError(
            "Medium priority threshold must be greater than zero."
        )

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        old_settings = load_priority_settings(conn)

        if old_settings == settings:

            return {
                "updated_cases": 0,
                "expired_recommendations": 0,
                "changed": False
            }

        # Update priority settings

        for key, value in settings.items():

            conn.execute("""

                UPDATE settings

                SET setting_value = ?,
                    updated_at = CURRENT_TIMESTAMP

                WHERE setting_key = ?

            """, (str(value), key))

        # Retrieve cases requiring recalculation

        cases = conn.execute("""

            SELECT

                case_id,
                model_rank_score,
                outstanding_balance,
                days_since_last_contact

            FROM recovery_cases

            WHERE case_status != 'Closed'

            AND model_rank_score IS NOT NULL

        """).fetchall()

        # Recalculate case priorities

        updated_count = 0

        for case in cases:

            priority = calculate_priority(
                case["model_rank_score"],
                case["outstanding_balance"],
                case["days_since_last_contact"],
                settings
            )

            conn.execute("""

                UPDATE recovery_cases

                SET

                    balance_score = ?,
                    urgency_score = ?,
                    priority_score = ?,
                    priority_category = ?,
                    updated_at = CURRENT_TIMESTAMP

                WHERE case_id = ?

            """, (

                priority["balance_score"],
                priority["urgency_score"],
                priority["priority_score"],
                priority["priority_category"],
                case["case_id"]

            ))

            updated_count += 1

        # Expire outdated recommendations

        cursor = conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Priority settings changed.'

            WHERE status = 'Recommended'

        """)

        expired_count = cursor.rowcount

        # Record changed settings

        changes = []

        for key in settings:

            if old_settings[key] != settings[key]:

                changes.append(
                    f"{key}: "
                    f"{old_settings[key]} -> "
                    f"{settings[key]}"
                )

        add_audit_log(
            conn,
            action="UPDATE_SETTINGS",
            user_id=user_id,
            entity_type="Settings",
            entity_id="PriorityConfiguration",
            description=(
                "; ".join(changes)
                + f". Recalculated {updated_count} cases."
                + f" Expired {expired_count} recommendations."
            )
        )

    return {
        "updated_cases": updated_count,
        "expired_recommendations": expired_count,
        "changed": True
    }

def reset_settings(user_id):

    return update_settings(
        user_id,
        DEFAULT_SETTINGS.copy()
    )
def get_audit_logs(user_id):

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        logs = conn.execute("""

            SELECT

                l.log_id,
                l.created_at,
                u.full_name AS user_name,
                u.role,
                l.action,
                l.entity_type,
                l.entity_id,
                l.description

            FROM audit_logs AS l

            LEFT JOIN users AS u

                ON l.user_id = u.user_id

            ORDER BY l.log_id DESC

        """).fetchall()

    return [dict(log) for log in logs]

def verify_settings_management():

    import tempfile
    import sqlite3

    from pathlib import Path

    import src.database as database

    from src.case_management import get_case_by_id

    from src.assignment_management import (
        generate_and_save_recommendations,
        get_recommendations,
        approve_recommendation,
        get_assignments,
        complete_assignment
    )

    original_db_path = database.DB_PATH

    with tempfile.TemporaryDirectory() as temp_dir:

        test_db_path = (
            Path(temp_dir) / "test_settings.db"
        )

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
                    "Active Manager account required."
                )

            user_id = manager["user_id"]

            original_settings = get_settings(user_id)

            print("Original settings:")

            for key, value in original_settings.items():

                print(f"{key}: {value}")

            # Generate recommendations

            generate_and_save_recommendations(user_id)

            pending = get_recommendations(
                user_id,
                status="Recommended"
            )

            # Approve one assignment

            first = pending.iloc[0]

            assignment_id = approve_recommendation(
                user_id,
                int(first["recommendation_id"])
            )

            assigned_case_id = first["case_id"]

            # Approve and close another case

            second = pending.iloc[1]

            closed_assignment_id = approve_recommendation(
                user_id,
                int(second["recommendation_id"])
            )

            complete_assignment(
                user_id,
                closed_assignment_id,
                "Settings verification test."
            )

            closed_case_id = second["case_id"]

            closed_before = get_case_by_id(
                user_id,
                closed_case_id
            )

            # Regenerate recommendations

            generate_and_save_recommendations(user_id)

            pending_count = len(
                get_recommendations(
                    user_id,
                    status="Recommended"
                )
            )

            sample_before = get_case_by_id(
                user_id,
                assigned_case_id
            )

            # Modify priority settings

            modified_settings = original_settings.copy()

            modified_settings["model_weight"] = 0.30

            modified_settings["balance_weight"] = 0.50

            modified_settings["urgency_weight"] = 0.20

            result = update_settings(
                user_id,
                modified_settings
            )

            assert result["changed"] is True

            assert get_settings(user_id) == modified_settings

            print("\nSettings update: PASSED")

            print(
                "Recalculated cases:",
                result["updated_cases"]
            )

            # Verify priority recalculation

            sample_after = get_case_by_id(
                user_id,
                assigned_case_id
            )

            expected = calculate_priority(
                sample_after["model_rank_score"],
                sample_after["outstanding_balance"],
                sample_after["days_since_last_contact"],
                modified_settings
            )

            assert math.isclose(
                sample_after["priority_score"],
                expected["priority_score"],
                abs_tol=1e-6
            )

            print("Priority recalculation: PASSED")

            print(
                "Original priority:",
                sample_before["priority_score"]
            )

            print(
                "Updated priority:",
                sample_after["priority_score"]
            )

            # Verify expired recommendations

            assert (
                result["expired_recommendations"]
                == pending_count
            )

            assert len(
                get_recommendations(
                    user_id,
                    status="Recommended"
                )
            ) == 0

            print("Recommendation expiration: PASSED")

            # Verify existing assignment

            active = get_assignments(
                user_id,
                status="Active"
            )

            assert assignment_id in (
                active["assignment_id"].values
            )

            print("Active assignment preserved: PASSED")

            # Verify closed case

            closed_after = get_case_by_id(
                user_id,
                closed_case_id
            )

            assert (
                closed_before["priority_score"]
                == closed_after["priority_score"]
            )

            assert closed_after["case_status"] == "Closed"

            print("Closed case preserved: PASSED")

            # Test invalid weights

            invalid_settings = modified_settings.copy()

            invalid_settings["model_weight"] = 0.90

            try:

                update_settings(
                    user_id,
                    invalid_settings
                )

            except ValueError:

                print("Invalid weights rejection: PASSED")

            else:

                raise AssertionError(
                    "Invalid weights were accepted."
                )

            assert get_settings(user_id) == modified_settings

            # Test invalid thresholds

            invalid_settings = modified_settings.copy()

            invalid_settings["medium_priority_threshold"] = 90

            invalid_settings["high_priority_threshold"] = 70

            try:

                update_settings(
                    user_id,
                    invalid_settings
                )

            except ValueError:

                print("Invalid thresholds rejection: PASSED")

            else:

                raise AssertionError(
                    "Invalid thresholds were accepted."
                )

            # Test unchanged settings

            unchanged = update_settings(
                user_id,
                modified_settings
            )

            assert unchanged["changed"] is False

            assert unchanged["updated_cases"] == 0

            print("Unchanged settings handling: PASSED")

            # Test restore defaults

            reset_settings(user_id)

            assert get_settings(user_id) == DEFAULT_SETTINGS

            print("Restore defaults: PASSED")

            # Test unauthorized access

            try:

                get_settings(-1)

            except PermissionError:

                print("Unauthorized access rejection: PASSED")

            else:

                raise AssertionError(
                    "Unauthorized access was allowed."
                )

            # Verify audit logs

            logs = get_audit_logs(user_id)

            assert any(
                log["action"] == "UPDATE_SETTINGS"
                for log in logs
            )

            print("Audit logging: PASSED")

            # Database integrity

            with database_session() as conn:

                assert conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()[0] == "ok"

                assert len(
                    conn.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchall()
                ) == 0

            print("Database integrity: PASSED")

            print("\nAll settings management tests passed.")

        finally:

            database.DB_PATH = original_db_path

    print("Temporary test database removed.")
    print("Original database remains unchanged.")

if __name__ == "__main__":

    verify_settings_management()