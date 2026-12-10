import math
import numpy as np
import pandas as pd

from src.database import (
    database_session,
    add_audit_log
)

def load_priority_settings(conn=None):

    if conn is None:

        with database_session() as connection:

            return load_priority_settings(connection)

    records = conn.execute("""

        SELECT setting_key, setting_value

        FROM settings

    """).fetchall()

    settings = {

        row["setting_key"]: row["setting_value"]

        for row in records

    }

    required_keys = [

        "model_weight",
        "balance_weight",
        "urgency_weight",
        "high_priority_threshold",
        "medium_priority_threshold",
        "balance_reference",
        "urgency_reference"

    ]

    for key in required_keys:

        if key not in settings:

            raise ValueError(
                f"Missing priority setting: {key}"
            )

    settings = {

        key: float(settings[key])

        for key in required_keys

    }

    validate_priority_settings(settings)

    return settings

# Validation Function

def validate_priority_settings(settings):

    for key, value in settings.items():

        if not math.isfinite(value):

            raise ValueError(
                f"Invalid setting: {key}"
            )

    weights = [

        settings["model_weight"],

        settings["balance_weight"],

        settings["urgency_weight"]

    ]

    if any(weight < 0 or weight > 1 for weight in weights):

        raise ValueError(
            "Weights must be between 0 and 1."
        )

    if not math.isclose(
        sum(weights),
        1.0,
        abs_tol=1e-8
    ):

        raise ValueError(
            "Priority weights must add up to 1."
        )

    high = settings["high_priority_threshold"]

    medium = settings["medium_priority_threshold"]

    if not 0 <= medium < high <= 100:

        raise ValueError(
            "Invalid priority thresholds."
        )

    if settings["balance_reference"] <= 0:

        raise ValueError(
            "Balance reference must be positive."
        )

    if settings["urgency_reference"] <= 0:

        raise ValueError(
            "Urgency reference must be positive."
        )

    return True

def get_priority_category(priority_score, settings):

    if priority_score >= settings[
        "high_priority_threshold"
    ]:

        return "High"

    elif priority_score >= settings[
        "medium_priority_threshold"
    ]:

        return "Medium"

    else:

        return "Low"

def calculate_priority(

    model_rank_score,

    outstanding_balance,

    days_since_last_contact,

    settings=None

):

    if settings is None:

        settings = load_priority_settings()

    validate_priority_settings(settings)

    model_rank_score = float(model_rank_score)

    outstanding_balance = float(outstanding_balance)

    days_since_last_contact = float(
        days_since_last_contact
    )

    values = [

        model_rank_score,

        outstanding_balance,

        days_since_last_contact

    ]

    if not all(math.isfinite(value) for value in values):

        raise ValueError(
            "Priority inputs must be finite numbers."
        )

    if not 0 <= model_rank_score <= 100:

        raise ValueError(
            "Model rank score must be between 0 and 100."
        )

    if outstanding_balance < 0:

        raise ValueError(
            "Outstanding balance cannot be negative."
        )

    if (
        days_since_last_contact < 0
        or not days_since_last_contact.is_integer()
    ):

        raise ValueError(
            "Contact days must be a non-negative integer."
        )

    # Normalize outstanding balance

    balance_score = min(

        outstanding_balance

        / settings["balance_reference"]

        * 100,

        100.0

    )

    # Normalize contact urgency

    urgency_score = min(

        days_since_last_contact

        / settings["urgency_reference"]

        * 100,

        100.0

    )

    # Calculate weighted contributions

    model_contribution = (

        model_rank_score

        * settings["model_weight"]

    )

    balance_contribution = (

        balance_score

        * settings["balance_weight"]

    )

    urgency_contribution = (

        urgency_score

        * settings["urgency_weight"]

    )

    # Calculate final priority score

    priority_score = round(

        model_contribution

        + balance_contribution

        + urgency_contribution,

        2

    )

    priority_category = get_priority_category(

        priority_score,

        settings

    )

    return {

        "model_rank_score": model_rank_score,

        "balance_score": balance_score,

        "urgency_score": urgency_score,

        "model_contribution": model_contribution,

        "balance_contribution": balance_contribution,

        "urgency_contribution": urgency_contribution,

        "priority_score": priority_score,

        "priority_category": priority_category

    }

def get_priority_breakdown(result, settings):

    breakdown = pd.DataFrame({

        "Component": [

            "Model ranking",

            "Outstanding balance",

            "Contact urgency"

        ],

        "ComponentScore": [

            result["model_rank_score"],

            result["balance_score"],

            result["urgency_score"]

        ],

        "WeightPercentage": [

            settings["model_weight"] * 100,

            settings["balance_weight"] * 100,

            settings["urgency_weight"] * 100

        ],

        "Contribution": [

            result["model_contribution"],

            result["balance_contribution"],

            result["urgency_contribution"]

        ]

    })

    return breakdown.round(2)

def generate_priority_explanation(result):

    contributions = {

        "model ranking":
            result["model_contribution"],

        "outstanding balance":
            result["balance_contribution"],

        "contact urgency":
            result["urgency_contribution"]

    }

    strongest_factor = max(

        contributions,

        key=contributions.get

    )

    return (

        f"This case has a priority score of "

        f"{result['priority_score']:.2f} out of 100 "

        f"and belongs to the "

        f"{result['priority_category']} priority category. "

        f"The model ranking contributes "

        f"{result['model_contribution']:.2f} points, "

        f"outstanding balance contributes "

        f"{result['balance_contribution']:.2f} points, "

        f"and contact urgency contributes "

        f"{result['urgency_contribution']:.2f} points. "

        f"The largest weighted contribution comes from "

        f"{strongest_factor}. "

        f"This score indicates review priority, "

        f"not permission to contact the customer."

    )

def calculate_database_case_priority(case_id):

    with database_session() as conn:

        settings = load_priority_settings(conn)

        record = conn.execute("""

            SELECT

                case_id,

                model_rank_score,

                outstanding_balance,

                days_since_last_contact

            FROM recovery_cases

            WHERE case_id = ?

        """, (case_id,)).fetchone()

    if record is None:

        raise ValueError(
            f"Case not found: {case_id}"
        )

    if record["model_rank_score"] is None:

        raise ValueError(
            "Model ranking is unavailable."
        )

    result = calculate_priority(

        record["model_rank_score"],

        record["outstanding_balance"],

        record["days_since_last_contact"],

        settings

    )

    result["case_id"] = case_id

    result["breakdown"] = get_priority_breakdown(

        result,

        settings

    )

    result["summary"] = generate_priority_explanation(
        result
    )

    return result

def recalculate_all_priorities(user_id=None):

    updated_count = 0

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        settings = load_priority_settings(conn)

        records = conn.execute("""

            SELECT

                case_id,

                model_rank_score,

                outstanding_balance,

                days_since_last_contact

            FROM recovery_cases

            WHERE case_status != 'Closed'

            AND model_rank_score IS NOT NULL

        """).fetchall()

        for row in records:

            result = calculate_priority(

                row["model_rank_score"],

                row["outstanding_balance"],

                row["days_since_last_contact"],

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

                result["balance_score"],

                result["urgency_score"],

                result["priority_score"],

                result["priority_category"],

                row["case_id"]

            ))

            updated_count += 1

        # Expire recommendations based on old priorities

        if updated_count > 0:

            cursor = conn.execute("""

                UPDATE recommendations

                SET

                    status = 'Expired',

                    review_reason =
                        'Case priorities recalculated.'

                WHERE status = 'Recommended'

            """)

            expired_count = cursor.rowcount

            add_audit_log(

                conn,

                action="RECALCULATE_PRIORITIES",

                user_id=user_id,

                entity_type="RecoveryCase",

                description=(

                    f"Recalculated {updated_count} cases. "

                    f"Expired {expired_count} recommendations."

                )

            )

    return updated_count

def verify_prioritization():

    settings = load_priority_settings()

    print("Priority settings loaded successfully.\n")

    for key, value in settings.items():

        print(f"{key}: {value}")

    with database_session() as conn:

        records = conn.execute("""

            SELECT

                case_id,

                model_rank_score,

                outstanding_balance,

                days_since_last_contact,

                priority_score,

                priority_category

            FROM recovery_cases

            WHERE data_source =
                'Historical Bondora + Synthetic Operations'

            ORDER BY case_id

        """).fetchall()

    if not records:

        raise ValueError(
            "No seeded cases found."
        )

    maximum_error = 0.0

    categories = []

    for row in records:

        result = calculate_priority(

            row["model_rank_score"],

            row["outstanding_balance"],

            row["days_since_last_contact"],

            settings

        )

        difference = abs(

            result["priority_score"]

            - row["priority_score"]

        )

        maximum_error = max(

            maximum_error,

            difference

        )

        if not np.isclose(

            result["priority_score"],

            row["priority_score"],

            atol=1e-6,

            rtol=0

        ):

            raise ValueError(

                f"Priority mismatch: {row['case_id']}"

            )

        if (
            result["priority_category"]
            != row["priority_category"]
        ):

            raise ValueError(

                f"Category mismatch: {row['case_id']}"

            )

        categories.append(
            result["priority_category"]
        )

    print("\nTotal cases tested:", len(records))

    print(
        "Maximum priority difference:",
        maximum_error
    )

    print("\nPriority distribution:")

    print(
        pd.Series(categories).value_counts()
    )

    # Display individual case explanation

    sample = calculate_database_case_priority(

        records[0]["case_id"]

    )

    print("\nSample case:", sample["case_id"])

    print(
        sample["breakdown"].to_string(index=False)
    )

    print(
        "\nFinal priority:",
        sample["priority_score"]
    )

    print(
        "Priority category:",
        sample["priority_category"]
    )

    print("\nGenerated explanation:")

    print(sample["summary"])

    print("\nAll priority verification checks passed.")

def test_priority_boundaries():

    settings = load_priority_settings()

    # Minimum possible score

    result = calculate_priority(
        0, 0, 0, settings
    )

    assert result["priority_score"] == 0

    assert result["priority_category"] == "Low"

    # Maximum possible score

    result = calculate_priority(

        100,

        settings["balance_reference"],

        math.ceil(settings["urgency_reference"]),

        settings

    )

    assert result["priority_score"] == 100

    assert result["priority_category"] == "High"

    # Values exceeding reference limits

    result = calculate_priority(

        100,

        settings["balance_reference"] * 2,

        math.ceil(settings["urgency_reference"] * 2),

        settings

    )

    assert result["balance_score"] == 100

    assert result["urgency_score"] == 100

    assert result["priority_score"] == 100

    # Test invalid inputs

    invalid_inputs = [

        (-10, 50000, 30),

        (110, 50000, 30),

        (50, -1000, 30),

        (50, 50000, -5),

        (50, 50000, 2.5),

        (float("nan"), 50000, 30)

    ]

    for inputs in invalid_inputs:

        try:

            calculate_priority(*inputs, settings=settings)

        except ValueError:

            continue

        raise AssertionError(
            f"Invalid input accepted: {inputs}"
        )

    # Test priority thresholds

    assert get_priority_category(

        settings["high_priority_threshold"],

        settings

    ) == "High"

    assert get_priority_category(

        settings["medium_priority_threshold"],

        settings

    ) == "Medium"

    # Test alternative valid weights without changing database

    modified_settings = settings.copy()

    modified_settings["model_weight"] = 0.30

    modified_settings["balance_weight"] = 0.50

    modified_settings["urgency_weight"] = 0.20

    result = calculate_priority(

        80,

        settings["balance_reference"] * 0.5,

        0,

        modified_settings

    )

    assert result["priority_score"] == 49.0

    print("\nAll boundary condition tests passed.")

    print("Invalid input rejection passed.")

    print("Configurable weight test passed.")

if __name__ == "__main__":

    verify_prioritization()

    test_priority_boundaries()