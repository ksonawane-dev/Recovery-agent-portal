import json
import pandas as pd
import joblib

from src.database import (
    PROJECT_DIR,
    database_session,
    initialize_database,
    initialize_settings,
    add_audit_log
)


SYNTHETIC_DIR = PROJECT_DIR / "data" / "synthetic"

PROCESSED_DIR = PROJECT_DIR / "data" / "processed"

MODELS_DIR = PROJECT_DIR / "models"


CASES_PATH = SYNTHETIC_DIR / "recovery_cases.csv"

AGENTS_PATH = SYNTHETIC_DIR / "recovery_agents.csv"

MODEL_DATA_PATH = PROCESSED_DIR / "bondora_model_data.csv"

MODEL_INFO_PATH = MODELS_DIR / "model_information.joblib"

def load_seed_data():

    required_files = [
        CASES_PATH,
        AGENTS_PATH,
        MODEL_DATA_PATH,
        MODEL_INFO_PATH
    ]

    for path in required_files:

        if not path.exists():

            raise FileNotFoundError(
                f"Required file not found: {path}"
            )

    # Load operational data

    cases = pd.read_csv(CASES_PATH)

    agents = pd.read_csv(AGENTS_PATH)

    # Load model information

    model_information = joblib.load(
        MODEL_INFO_PATH
    )

    feature_columns = list(
        model_information["original_features"]
    )

    # Load original model features

    model_data = pd.read_csv(
        MODEL_DATA_PATH,
        usecols=["LoanId"] + feature_columns
    )

    # Check duplicate identifiers

    if cases["CaseID"].duplicated().any():

        raise ValueError("Duplicate case IDs found.")

    if cases["LoanId"].duplicated().any():

        raise ValueError("Duplicate loan IDs found.")

    if agents["AgentID"].duplicated().any():

        raise ValueError("Duplicate agent IDs found.")

    if model_data["LoanId"].duplicated().any():

        raise ValueError(
            "Duplicate loan IDs in model data."
        )

    # Merge operational cases with original features

    cases = cases.merge(

        model_data,

        on="LoanId",

        how="left",

        validate="one_to_one",

        indicator=True

    )

    # Check whether all cases have matching loan records

    unmatched = cases[
        cases["_merge"] != "both"
    ]

    if not unmatched.empty:

        raise ValueError(
            f"{len(unmatched)} cases have no matching loan record."
        )

    cases = cases.drop(columns="_merge")

    print("Recovery cases loaded:", len(cases))

    print("Recovery agents loaded:", len(agents))

    print("Original model features:", len(feature_columns))

    print("Loan feature matching successful.")

    return cases, agents, feature_columns

def prepare_model_features(row, feature_columns):

    features = {}

    for feature in feature_columns:

        value = row[feature]

        if pd.isna(value):

            features[feature] = None

        elif hasattr(value, "item"):

            features[feature] = value.item()

        else:

            features[feature] = value

    return json.dumps(
        features,
        allow_nan=False
    )

def seed_database():

    cases, agents, feature_columns = load_seed_data()

    inserted_cases = 0

    inserted_agents = 0

    with database_session() as conn:

        # Start a write transaction

        conn.execute("BEGIN IMMEDIATE")

        # Import recovery cases

        for _, row in cases.iterrows():

            model_features = prepare_model_features(
                row,
                feature_columns
            )

            cursor = conn.execute("""

                INSERT INTO recovery_cases (

                    case_id,
                    loan_id,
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
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?
                )

                ON CONFLICT(case_id) DO NOTHING

            """, (

                str(row["CaseID"]),

                str(row["LoanId"]),

                str(row["Region"]),

                str(row["Complexity"]),

                float(row["OutstandingBalance"]),

                int(row["DaysSinceLastContact"]),

                model_features,

                float(row["ModelScore"]),

                float(row["ModelRankScore"]),

                float(row["BalanceScore"]),

                float(row["UrgencyScore"]),

                float(row["PriorityScore"]),

                str(row["PriorityCategory"]),

                "Pending",

                "Historical Bondora + Synthetic Operations"

            ))

            inserted_cases += cursor.rowcount

        # Import recovery agents

        for _, row in agents.iterrows():

            availability_value = str(
                row["Availability"]
            ).strip().lower()

            if availability_value not in [
                "true", "false", "1", "0"
            ]:

                raise ValueError(
                    "Invalid agent availability value."
                )

            availability = int(
                availability_value in ["true", "1"]
            )

            cursor = conn.execute("""

                INSERT INTO agents (

                    agent_id,
                    agent_name,
                    region,
                    experience_years,
                    expertise_level,
                    max_capacity,
                    existing_workload,
                    availability,
                    is_active,
                    data_source

                )

                VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?
                )

                ON CONFLICT(agent_id) DO NOTHING

            """, (

                str(row["AgentID"]),

                str(row["AgentName"]),

                str(row["Region"]),

                int(row["ExperienceYears"]),

                str(row["ExpertiseLevel"]),

                int(row["MaxCapacity"]),

                int(row["CurrentWorkload"]),

                availability,

                1,

                "Synthetic"

            ))

            inserted_agents += cursor.rowcount

        # Record import activity

        if inserted_cases or inserted_agents:

            add_audit_log(

                conn,

                action="SEED_DATABASE",

                entity_type="Database",

                description=(
                    f"Imported {inserted_cases} cases "
                    f"and {inserted_agents} agents."
                )

            )

    print("\nData import completed successfully.")

    print("New cases inserted:", inserted_cases)

    print("New agents inserted:", inserted_agents)

    print(
        "Existing cases skipped:",
        len(cases) - inserted_cases
    )

    print(
        "Existing agents skipped:",
        len(agents) - inserted_agents
    )

def verify_seed_data():

    with database_session() as conn:

        print("\n" + "=" * 45)

        print("DATABASE IMPORT VERIFICATION")

        print("=" * 45)

        # Count records

        tables = [

            "recovery_cases",

            "agents",

            "recommendations",

            "assignments",

            "audit_logs"

        ]

        for table in tables:

            count = conn.execute(

                f"SELECT COUNT(*) FROM {table}"

            ).fetchone()[0]

            print(f"{table}: {count}")

        # Verify priority distribution

        priority_distribution = conn.execute("""

            SELECT
                priority_category,
                COUNT(*) AS total

            FROM recovery_cases

            GROUP BY priority_category

        """).fetchall()

        print("\nPriority distribution:")

        for row in priority_distribution:

            print(
                row["priority_category"],
                ":",
                row["total"]
            )

        # Verify agent capacity

        capacity = conn.execute("""

            SELECT

                SUM(max_capacity) AS total_capacity,

                SUM(existing_workload) AS existing_workload,

                SUM(

                    CASE

                        WHEN availability = 1
                             AND is_active = 1

                        THEN max_capacity - existing_workload

                        ELSE 0

                    END

                ) AS available_capacity

            FROM agents

        """).fetchone()

        print("\nAgent capacity summary:")

        print(
            "Maximum capacity:",
            capacity["total_capacity"]
        )

        print(
            "Existing workload:",
            capacity["existing_workload"]
        )

        print(
            "Available capacity:",
            capacity["available_capacity"]
        )

        # Verify stored model features

        model_information = joblib.load(
            MODEL_INFO_PATH
        )

        expected_features = set(
            model_information["original_features"]
        )

        records = conn.execute("""

            SELECT case_id, model_features

            FROM recovery_cases

            WHERE data_source =
                'Historical Bondora + Synthetic Operations'

        """).fetchall()

        invalid_records = []

        for row in records:

            try:

                features = json.loads(
                    row["model_features"]
                )

                if not isinstance(features, dict):

                    invalid_records.append(
                        row["case_id"]
                    )

                elif set(features.keys()) != expected_features:

                    invalid_records.append(
                        row["case_id"]
                    )

            except (TypeError, ValueError):

                invalid_records.append(
                    row["case_id"]
                )

        print(
            "\nInvalid model feature records:",
            len(invalid_records)
        )

        if invalid_records:

            raise ValueError(
                f"Invalid model features: {invalid_records}"
            )

        # Verify database integrity

        integrity = conn.execute(

            "PRAGMA integrity_check"

        ).fetchone()[0]

        foreign_key_errors = conn.execute(

            "PRAGMA foreign_key_check"

        ).fetchall()

        print("Database integrity:", integrity)

        print(
            "Foreign key violations:",
            len(foreign_key_errors)
        )

        if integrity != "ok" or foreign_key_errors:

            raise RuntimeError(
                "Database integrity verification failed."
            )

        print("\nAll import verification checks passed.")

if __name__ == "__main__":

    initialize_database()

    initialize_settings()

    seed_database()

    verify_seed_data()