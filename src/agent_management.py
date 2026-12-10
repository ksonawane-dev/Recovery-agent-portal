import math
import uuid
import pandas as pd

from src.database import (
    database_session,
    add_audit_log
)

from src.authentication import require_role
def determine_expertise(experience_years):

    if experience_years >= 5:
        return "Senior"

    elif experience_years >= 3:
        return "Intermediate"

    else:
        return "Junior"
def validate_agent_details(
    agent_name,
    region,
    experience_years,
    max_capacity,
    existing_workload,
    availability
):

    agent_name = str(agent_name or "").strip()
    region = str(region or "").strip().title()

    if not 2 <= len(agent_name) <= 100:
        raise ValueError("Invalid agent name.")

    if not region or len(region) > 100:
        raise ValueError("Invalid region.")

    values = {
        "Experience years": experience_years,
        "Maximum capacity": max_capacity,
        "Existing workload": existing_workload
    }

    for name, value in values.items():

        number = float(value)

        if (
            not math.isfinite(number)
            or number < 0
            or not number.is_integer()
        ):
            raise ValueError(
                f"{name} must be a non-negative integer."
            )

    experience_years = int(float(experience_years))
    max_capacity = int(float(max_capacity))
    existing_workload = int(float(existing_workload))

    if max_capacity <= 0:
        raise ValueError(
            "Maximum capacity must be positive."
        )

    if existing_workload > max_capacity:
        raise ValueError(
            "Existing workload exceeds maximum capacity."
        )

    if not isinstance(availability, bool):
        raise ValueError("Invalid availability value.")

    return {
        "agent_name": agent_name,
        "region": region,
        "experience_years": experience_years,
        "expertise_level": determine_expertise(
            experience_years
        ),
        "max_capacity": max_capacity,
        "existing_workload": existing_workload,
        "availability": int(availability)
    }

def add_agent(
    user_id,
    agent_name,
    region,
    experience_years,
    max_capacity,
    existing_workload=0,
    availability=True
):

    details = validate_agent_details(
        agent_name,
        region,
        experience_years,
        max_capacity,
        existing_workload,
        availability
    )

    agent_id = "A-" + uuid.uuid4().hex[:12].upper()

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        conn.execute("""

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

            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

        """, (

            agent_id,
            details["agent_name"],
            details["region"],
            details["experience_years"],
            details["expertise_level"],
            details["max_capacity"],
            details["existing_workload"],
            details["availability"],
            1,
            "Manual"

        ))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'New recovery agent added.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="CREATE_AGENT",
            user_id=user_id,
            entity_type="Agent",
            entity_id=agent_id,
            description="New recovery agent registered."
        )

    return agent_id

def get_agents(user_id):

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        agents = pd.read_sql_query("""

            SELECT

                ag.*,

                (

                    SELECT COUNT(*)

                    FROM assignments AS a

                    WHERE a.agent_id = ag.agent_id

                    AND a.assignment_status = 'Active'

                ) AS active_assignments

            FROM agents AS ag

            ORDER BY ag.agent_id

        """, conn)

    agents["current_workload"] = (

        agents["existing_workload"]

        + agents["active_assignments"]

    )

    agents["available_capacity"] = (

        agents["max_capacity"]

        - agents["current_workload"]

    ).clip(lower=0)

    agents.loc[

        (agents["availability"] == 0)

        | (agents["is_active"] == 0),

        "available_capacity"

    ] = 0

    agents["utilization_percentage"] = (

        agents["current_workload"]

        / agents["max_capacity"]

        * 100

    ).round(2)

    return agents

def get_agent_by_id(user_id, agent_id):

    agents = get_agents(user_id)

    record = agents[
        agents["agent_id"] == agent_id
    ]

    if record.empty:
        raise ValueError("Agent not found.")

    return record.iloc[0].to_dict()

def update_agent(
    user_id,
    agent_id,
    agent_name,
    region,
    experience_years,
    max_capacity,
    existing_workload,
    availability
):

    details = validate_agent_details(
        agent_name,
        region,
        experience_years,
        max_capacity,
        existing_workload,
        availability
    )

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        record = conn.execute("""

            SELECT *
            FROM agents
            WHERE agent_id = ?

        """, (agent_id,)).fetchone()

        if record is None:
            raise ValueError("Agent not found.")

        active_assignments = conn.execute("""

            SELECT COUNT(*)

            FROM assignments

            WHERE agent_id = ?

            AND assignment_status = 'Active'

        """, (agent_id,)).fetchone()[0]

        new_workload = (

            details["existing_workload"]

            + active_assignments

        )

        if new_workload > details["max_capacity"]:

            raise ValueError(
                "New capacity cannot be less than "
                "the agent's total current workload."
            )

        if active_assignments > 0:

            if details["region"] != record["region"]:

                raise ValueError(
                    "Region cannot be changed while "
                    "active assignments exist."
                )

            if details["expertise_level"] != record["expertise_level"]:

                raise ValueError(
                    "Expertise cannot be changed while "
                    "active assignments exist."
                )

        conn.execute("""

            UPDATE agents

            SET

                agent_name = ?,
                region = ?,
                experience_years = ?,
                expertise_level = ?,
                max_capacity = ?,
                existing_workload = ?,
                availability = ?,
                updated_at = CURRENT_TIMESTAMP

            WHERE agent_id = ?

        """, (

            details["agent_name"],
            details["region"],
            details["experience_years"],
            details["expertise_level"],
            details["max_capacity"],
            details["existing_workload"],
            details["availability"],
            agent_id

        ))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Agent details updated.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="UPDATE_AGENT",
            user_id=user_id,
            entity_type="Agent",
            entity_id=agent_id,
            description="Recovery agent details updated."
        )

    return True

def set_agent_availability(
    user_id,
    agent_id,
    availability
):

    if not isinstance(availability, bool):
        raise ValueError("Invalid availability.")

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        agent = conn.execute("""

            SELECT *
            FROM agents
            WHERE agent_id = ?

        """, (agent_id,)).fetchone()

        if agent is None:
            raise ValueError("Agent not found.")

        if not agent["is_active"]:
            raise ValueError(
                "Inactive agents must be reactivated first."
            )

        conn.execute("""

            UPDATE agents

            SET availability = ?,
                updated_at = CURRENT_TIMESTAMP

            WHERE agent_id = ?

        """, (

            int(availability),
            agent_id

        ))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Agent availability changed.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="UPDATE_AGENT_AVAILABILITY",
            user_id=user_id,
            entity_type="Agent",
            entity_id=agent_id,
            description=f"Availability changed to {availability}."
        )

    return True

def set_agent_active_status(
    user_id,
    agent_id,
    is_active
):

    if not isinstance(is_active, bool):
        raise ValueError("Invalid active status.")

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        agent = conn.execute("""

            SELECT *
            FROM agents
            WHERE agent_id = ?

        """, (agent_id,)).fetchone()

        if agent is None:
            raise ValueError("Agent not found.")

        if not is_active:

            active_assignments = conn.execute("""

                SELECT COUNT(*)

                FROM assignments

                WHERE agent_id = ?

                AND assignment_status = 'Active'

            """, (agent_id,)).fetchone()[0]

            if active_assignments > 0:

                raise ValueError(
                    "Complete or reassign active cases "
                    "before deactivating this agent."
                )

        conn.execute("""

            UPDATE agents

            SET is_active = ?,
                availability = 0,
                updated_at = CURRENT_TIMESTAMP

            WHERE agent_id = ?

        """, (

            int(is_active),
            agent_id

        ))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Agent active status changed.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action=(
                "REACTIVATE_AGENT"
                if is_active
                else "DEACTIVATE_AGENT"
            ),
            user_id=user_id,
            entity_type="Agent",
            entity_id=agent_id,
            description=f"Agent active status: {is_active}."
        )

    return True

def verify_agent_management():

    import tempfile
    import sqlite3

    from pathlib import Path
    import src.database as database

    from src.agent_assignment import (
        generate_recommendations
    )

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

            original_count = len(get_agents(user_id))

            print("Initial agents:", original_count)

            # Original recommendation scenario

            before = generate_recommendations()

            before_count = len(
                before["recommendations"]
            )

            print(
                "Original recommended cases:",
                before_count
            )

            # Test adding a senior agent

            agent_id = add_agent(
                user_id=user_id,
                agent_name="Test Senior Agent",
                region="Nashik",
                experience_years=6,
                max_capacity=10,
                existing_workload=0,
                availability=True
            )

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assert agent["expertise_level"] == "Senior"

            assert agent["available_capacity"] == 10

            assert len(get_agents(user_id)) == original_count + 1

            print("\nAgent creation: PASSED")
            print("Generated AgentID:", agent_id)
            print("Expertise:", agent["expertise_level"])

            # Test dynamic optimization

            after = generate_recommendations()

            after_count = len(
                after["recommendations"]
            )

            assert before_count == 98
            assert after_count == 100

            print(
                "\nDynamic optimization: PASSED"
            )

            print(
                "Recommended cases after adding agent:",
                after_count
            )

            # Test updating agent

            update_agent(
                user_id=user_id,
                agent_id=agent_id,
                agent_name="Updated Test Agent",
                region="Nashik",
                experience_years=7,
                max_capacity=12,
                existing_workload=2,
                availability=True
            )

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assert agent["max_capacity"] == 12

            assert agent["current_workload"] == 2

            assert agent["available_capacity"] == 10

            print("Agent update: PASSED")

            # Test unavailable agent

            set_agent_availability(
                user_id,
                agent_id,
                False
            )

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assert agent["available_capacity"] == 0

            result = generate_recommendations()

            assert agent_id not in (
                result["recommendations"]["AgentID"].values
            )

            assert len(result["recommendations"]) == 98

            print("Availability update: PASSED")

            # Test deactivation

            set_agent_active_status(
                user_id,
                agent_id,
                False
            )

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assert agent["is_active"] == 0

            print("Agent deactivation: PASSED")

            # Test reactivation

            set_agent_active_status(
                user_id,
                agent_id,
                True
            )

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assert agent["is_active"] == 1
            assert agent["availability"] == 0

            set_agent_availability(
                user_id,
                agent_id,
                True
            )

            print("Agent reactivation: PASSED")

            # Test invalid capacity

            try:

                validate_agent_details(
                    "Test Agent",
                    "Pune",
                    3,
                    5,
                    10,
                    True
                )

            except ValueError:

                print("Invalid capacity rejection: PASSED")

            else:

                raise AssertionError(
                    "Invalid capacity was accepted."
                )

            # Test unauthorized access

            try:

                get_agents(-1)

            except PermissionError:

                print("Unauthorized access rejection: PASSED")

            else:

                raise AssertionError(
                    "Unauthorized access was allowed."
                )

            # Verify audit logs

            with database_session() as conn:

                logs = conn.execute("""

                    SELECT COUNT(*)

                    FROM audit_logs

                    WHERE entity_id = ?

                    AND entity_type = 'Agent'

                """, (agent_id,)).fetchone()[0]

            assert logs == 6

            print("Audit logging: PASSED")

            print("\nAll agent management tests passed.")

        finally:

            database.DB_PATH = original_db_path

    print("Temporary test database removed.")
    print("Original database remains unchanged.")

if __name__ == "__main__":

    verify_agent_management()