import uuid
import pandas as pd

from src.database import (
    database_session,
    add_audit_log
)

from src.authentication import require_role

from src.agent_assignment import (
    generate_recommendations,
    is_agent_eligible,
    calculate_compatibility
)

def generate_and_save_recommendations(user_id):

    run_id = "RUN-" + uuid.uuid4().hex[:12].upper()

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        result = generate_recommendations(conn)

        recommendations = result["recommendations"]

        # Expire previous pending recommendations

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'New optimization run generated.'

            WHERE status = 'Recommended'

        """)

        # Store new recommendations

        for _, row in recommendations.iterrows():

            conn.execute("""

                INSERT INTO recommendations (

                    run_id,
                    case_id,
                    agent_id,
                    priority_score,
                    compatibility_score,
                    status

                )

                VALUES (?, ?, ?, ?, ?, ?)

            """, (

                run_id,
                row["CaseID"],
                row["AgentID"],
                float(row["PriorityScore"]),
                int(row["CompatibilityScore"]),
                "Recommended"

            ))

        add_audit_log(
            conn,
            action="GENERATE_RECOMMENDATIONS",
            user_id=user_id,
            entity_type="OptimizationRun",
            entity_id=run_id,
            description=(
                f"Generated {len(recommendations)} "
                f"recommendations. "
                f"{len(result['unassigned_cases'])} "
                f"cases remained unassigned."
            )
        )

    result["run_id"] = run_id

    return result

def get_recommendations(
    user_id,
    status=None,
    run_id=None
):

    query = """

        SELECT

            r.recommendation_id,
            r.run_id,
            r.case_id,
            c.customer_name,
            c.region,
            c.complexity,
            r.agent_id,
            ag.agent_name,
            ag.expertise_level,
            r.priority_score,
            r.compatibility_score,
            r.status,
            r.review_reason,
            r.created_at,
            r.reviewed_at,
            u.full_name AS reviewed_by_name

        FROM recommendations AS r

        JOIN recovery_cases AS c
            ON r.case_id = c.case_id

        JOIN agents AS ag
            ON r.agent_id = ag.agent_id

        LEFT JOIN users AS u
            ON r.reviewed_by = u.user_id

        WHERE 1 = 1

    """

    parameters = []

    if status is not None:

        query += " AND r.status = ?"

        parameters.append(status)

    if run_id is not None:

        query += " AND r.run_id = ?"

        parameters.append(run_id)

    query += """

        ORDER BY r.created_at DESC,
                 r.priority_score DESC,
                 r.recommendation_id

    """

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        recommendations = pd.read_sql_query(
            query,
            conn,
            params=parameters
        )

    return recommendations

def validate_recommendation_for_approval(
    conn,
    recommendation_id
):

    recommendation = conn.execute("""

        SELECT *

        FROM recommendations

        WHERE recommendation_id = ?

    """, (recommendation_id,)).fetchone()

    if recommendation is None:

        raise ValueError(
            "Recommendation not found."
        )

    if recommendation["status"] != "Recommended":

        raise ValueError(
            "This recommendation is no longer pending."
        )

    case = conn.execute("""

        SELECT *

        FROM recovery_cases

        WHERE case_id = ?

    """, (recommendation["case_id"],)).fetchone()

    agent = conn.execute("""

        SELECT *

        FROM agents

        WHERE agent_id = ?

    """, (recommendation["agent_id"],)).fetchone()

    if case is None or agent is None:

        raise ValueError(
            "Case or agent information is missing."
        )

    if case["case_status"] != "Pending":

        raise ValueError(
            "The case is no longer pending."
        )

    if not agent["is_active"]:

        raise ValueError(
            "The selected agent is inactive."
        )

    existing_assignment = conn.execute("""

        SELECT assignment_id

        FROM assignments

        WHERE case_id = ?

        AND assignment_status = 'Active'

    """, (case["case_id"],)).fetchone()

    if existing_assignment:

        raise ValueError(
            "The case already has an active assignment."
        )

    active_assignments = conn.execute("""

        SELECT COUNT(*)

        FROM assignments

        WHERE agent_id = ?

        AND assignment_status = 'Active'

    """, (agent["agent_id"],)).fetchone()[0]

    current_workload = (

        agent["existing_workload"]

        + active_assignments

    )

    available_capacity = max(

        agent["max_capacity"] - current_workload,

        0

    )

    case_data = {

        "CaseID": case["case_id"],
        "Region": case["region"],
        "Complexity": case["complexity"],
        "PriorityScore": case["priority_score"]

    }

    agent_data = {

        "AgentID": agent["agent_id"],
        "Region": agent["region"],
        "ExpertiseLevel": agent["expertise_level"],
        "Availability": bool(agent["availability"]),
        "AvailableCapacity": available_capacity

    }

    if not is_agent_eligible(
        case_data,
        agent_data
    ):

        raise ValueError(
            "The agent is no longer eligible for this case."
        )

    compatibility = calculate_compatibility(
        case_data,
        agent_data
    )

    if compatibility != recommendation["compatibility_score"]:

        raise ValueError(
            "Compatibility has changed. "
            "Generate fresh recommendations."
        )

    if case["priority_score"] != recommendation["priority_score"]:

        raise ValueError(
            "Case priority has changed. "
            "Generate fresh recommendations."
        )

    return recommendation

def approve_recommendation(
    user_id,
    recommendation_id
):

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager"]
        )

        recommendation = (
            validate_recommendation_for_approval(
                conn,
                recommendation_id
            )
        )

        cursor = conn.execute("""

            INSERT INTO assignments (

                recommendation_id,
                case_id,
                agent_id,
                assigned_by,
                assignment_status

            )

            VALUES (?, ?, ?, ?, ?)

        """, (

            recommendation_id,
            recommendation["case_id"],
            recommendation["agent_id"],
            user_id,
            "Active"

        ))

        assignment_id = cursor.lastrowid

        conn.execute("""

            UPDATE recommendations

            SET

                status = 'Approved',
                reviewed_by = ?,
                reviewed_at = CURRENT_TIMESTAMP,
                review_reason = 'Approved by manager.'

            WHERE recommendation_id = ?

        """, (

            user_id,
            recommendation_id

        ))

        conn.execute("""

            UPDATE recovery_cases

            SET

                case_status = 'Assigned',
                updated_at = CURRENT_TIMESTAMP

            WHERE case_id = ?

        """, (recommendation["case_id"],))

        add_audit_log(
            conn,
            action="APPROVE_RECOMMENDATION",
            user_id=user_id,
            entity_type="Recommendation",
            entity_id=str(recommendation_id),
            description=(
                f"Case {recommendation['case_id']} "
                f"assigned to agent "
                f"{recommendation['agent_id']}. "
                f"Assignment ID: {assignment_id}."
            )
        )

    return assignment_id

def reject_recommendation(
    user_id,
    recommendation_id,
    reason
):

    reason = str(reason or "").strip()

    if not 3 <= len(reason) <= 500:

        raise ValueError(
            "Rejection reason must contain "
            "3–500 characters."
        )

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager"]
        )

        recommendation = conn.execute("""

            SELECT *

            FROM recommendations

            WHERE recommendation_id = ?

        """, (recommendation_id,)).fetchone()

        if recommendation is None:

            raise ValueError(
                "Recommendation not found."
            )

        if recommendation["status"] != "Recommended":

            raise ValueError(
                "This recommendation cannot be rejected."
            )

        conn.execute("""

            UPDATE recommendations

            SET

                status = 'Rejected',
                reviewed_by = ?,
                review_reason = ?,
                reviewed_at = CURRENT_TIMESTAMP

            WHERE recommendation_id = ?

        """, (

            user_id,
            reason,
            recommendation_id

        ))

        add_audit_log(
            conn,
            action="REJECT_RECOMMENDATION",
            user_id=user_id,
            entity_type="Recommendation",
            entity_id=str(recommendation_id),
            description=reason
        )

    return True

def get_assignments(
    user_id,
    status=None
):

    query = """

        SELECT

            a.assignment_id,
            a.recommendation_id,
            a.case_id,
            c.customer_name,
            c.region,
            c.complexity,
            c.priority_score,
            c.case_status,
            a.agent_id,
            ag.agent_name,
            ag.expertise_level,
            u.full_name AS assigned_by_name,
            a.assignment_status,
            a.assigned_at,
            a.completed_at

        FROM assignments AS a

        JOIN recovery_cases AS c
            ON a.case_id = c.case_id

        JOIN agents AS ag
            ON a.agent_id = ag.agent_id

        JOIN users AS u
            ON a.assigned_by = u.user_id

        WHERE 1 = 1

    """

    parameters = []

    if status is not None:

        query += " AND a.assignment_status = ?"

        parameters.append(status)

    query += """

        ORDER BY a.assigned_at DESC,
                 a.assignment_id DESC

    """

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        assignments = pd.read_sql_query(
            query,
            conn,
            params=parameters
        )

    return assignments

def get_active_assignment(conn, assignment_id):

    assignment = conn.execute("""

        SELECT

            a.*,
            c.case_status

        FROM assignments AS a

        JOIN recovery_cases AS c
            ON a.case_id = c.case_id

        WHERE a.assignment_id = ?

    """, (assignment_id,)).fetchone()

    if assignment is None:
        raise ValueError("Assignment not found.")

    if assignment["assignment_status"] != "Active":
        raise ValueError(
            "This assignment is no longer active."
        )

    return assignment

def update_case_progress(
    user_id,
    assignment_id,
    new_status
):

    allowed_transitions = {
        "Assigned": ["In Progress", "On Hold"],
        "In Progress": ["On Hold"],
        "On Hold": ["In Progress"]
    }

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager"]
        )

        assignment = get_active_assignment(
            conn,
            assignment_id
        )

        current_status = assignment["case_status"]

        if new_status not in allowed_transitions.get(
            current_status, []
        ):

            raise ValueError(
                f"Cannot change case status from "
                f"{current_status} to {new_status}."
            )

        conn.execute("""

            UPDATE recovery_cases

            SET case_status = ?,
                updated_at = CURRENT_TIMESTAMP

            WHERE case_id = ?

        """, (

            new_status,
            assignment["case_id"]

        ))

        add_audit_log(
            conn,
            action="UPDATE_CASE_PROGRESS",
            user_id=user_id,
            entity_type="RecoveryCase",
            entity_id=assignment["case_id"],
            description=(
                f"Case status changed from "
                f"{current_status} to {new_status}."
            )
        )

    return True

def complete_assignment(
    user_id,
    assignment_id,
    reason
):

    reason = str(reason or "").strip()

    if not 3 <= len(reason) <= 500:
        raise ValueError(
            "Closure reason must contain "
            "3–500 characters."
        )

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager"]
        )

        assignment = get_active_assignment(
            conn,
            assignment_id
        )

        if assignment["case_status"] not in [
            "Assigned",
            "In Progress",
            "On Hold"
        ]:

            raise ValueError(
                "Invalid case status for completion."
            )

        conn.execute("""

            UPDATE assignments

            SET assignment_status = 'Completed',
                completed_at = CURRENT_TIMESTAMP

            WHERE assignment_id = ?

        """, (assignment_id,))

        conn.execute("""

            UPDATE recovery_cases

            SET case_status = 'Closed',
                updated_at = CURRENT_TIMESTAMP

            WHERE case_id = ?

        """, (assignment["case_id"],))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Agent capacity changed.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="COMPLETE_ASSIGNMENT",
            user_id=user_id,
            entity_type="Assignment",
            entity_id=str(assignment_id),
            description=(
                f"Case {assignment['case_id']} closed. "
                f"Reason: {reason}"
            )
        )

    return True

def cancel_assignment(
    user_id,
    assignment_id,
    reason
):

    reason = str(reason or "").strip()

    if not 3 <= len(reason) <= 500:
        raise ValueError(
            "Cancellation reason must contain "
            "3–500 characters."
        )

    with database_session() as conn:

        conn.execute("BEGIN IMMEDIATE")

        require_role(
            conn,
            user_id,
            ["Manager"]
        )

        assignment = get_active_assignment(
            conn,
            assignment_id
        )

        if assignment["case_status"] not in [
            "Assigned",
            "In Progress",
            "On Hold"
        ]:

            raise ValueError(
                "Invalid case status for cancellation."
            )

        conn.execute("""

            UPDATE assignments

            SET assignment_status = 'Cancelled',
                completed_at = CURRENT_TIMESTAMP

            WHERE assignment_id = ?

        """, (assignment_id,))

        conn.execute("""

            UPDATE recovery_cases

            SET case_status = 'Pending',
                updated_at = CURRENT_TIMESTAMP

            WHERE case_id = ?

        """, (assignment["case_id"],))

        conn.execute("""

            UPDATE recommendations

            SET status = 'Expired',
                review_reason = 'Assignment cancelled.'

            WHERE status = 'Recommended'

        """)

        add_audit_log(
            conn,
            action="CANCEL_ASSIGNMENT",
            user_id=user_id,
            entity_type="Assignment",
            entity_id=str(assignment_id),
            description=(
                f"Case {assignment['case_id']} "
                f"returned to Pending. Reason: {reason}"
            )
        )

    return True

def verify_assignment_management():

    import tempfile
    import sqlite3

    from pathlib import Path

    import src.database as database

    from src.agent_management import (
        get_agent_by_id,
        set_agent_availability
    )

    from src.case_management import (
        get_case_by_id
    )

    original_db_path = database.DB_PATH

    with tempfile.TemporaryDirectory() as temp_dir:

        test_db_path = (
            Path(temp_dir) / "test_recovery.db"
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

                admin = conn.execute("""

                    SELECT user_id

                    FROM users

                    WHERE role = 'Admin'

                    AND is_active = 1

                    LIMIT 1

                """).fetchone()

            if manager is None or admin is None:

                raise ValueError(
                    "Active Manager and Admin accounts required."
                )

            manager_id = manager["user_id"]

            admin_id = admin["user_id"]

            # Test recommendation generation

            result = generate_and_save_recommendations(
                manager_id
            )

            pending = get_recommendations(
                manager_id,
                status="Recommended",
                run_id=result["run_id"]
            )

            assert len(pending) == 98

            print("Recommendation generation: PASSED")

            print("Run ID:", result["run_id"])

            print("Saved recommendations:", len(pending))

            assert len(
                get_assignments(manager_id)
            ) == 0

            print("No automatic assignment: PASSED")

            # Select recommendations for testing

            first = pending.iloc[0]

            second = pending.iloc[1]

            first_id = int(
                first["recommendation_id"]
            )

            second_id = int(
                second["recommendation_id"]
            )

            agent_id = first["agent_id"]

            case_id = first["case_id"]

            before = get_agent_by_id(
                manager_id,
                agent_id
            )

            # Test Admin approval restriction

            try:

                approve_recommendation(
                    admin_id,
                    first_id
                )

            except PermissionError:

                print(
                    "Admin approval restriction: PASSED"
                )

            else:

                raise AssertionError(
                    "Admin was allowed to approve."
                )

            # Test Manager approval

            assignment_id = approve_recommendation(
                manager_id,
                first_id
            )

            print("Manager approval: PASSED")

            print("Assignment ID:", assignment_id)

            case = get_case_by_id(
                manager_id,
                case_id
            )

            assert case["case_status"] == "Assigned"

            print("Case status update: PASSED")

            after = get_agent_by_id(
                manager_id,
                agent_id
            )

            assert (

                after["current_workload"]

                == before["current_workload"] + 1

            )

            assert (

                after["available_capacity"]

                == before["available_capacity"] - 1

            )

            print("Dynamic workload update: PASSED")

            # Test duplicate approval

            try:

                approve_recommendation(
                    manager_id,
                    first_id
                )

            except ValueError:

                print(
                    "Duplicate approval rejection: PASSED"
                )

            else:

                raise AssertionError(
                    "Duplicate approval was accepted."
                )

            # Test recommendation rejection

            reject_recommendation(
                manager_id,
                second_id,
                "Additional case verification required."
            )

            rejected = get_recommendations(
                manager_id,
                status="Rejected"
            )

            assert second_id in (
                rejected["recommendation_id"].values
            )

            case = get_case_by_id(
                manager_id,
                second["case_id"]
            )

            assert case["case_status"] == "Pending"

            assert len(
                get_assignments(manager_id)
            ) == 1

            print("Manager rejection: PASSED")

            # Test stale recommendation prevention

            remaining = get_recommendations(
                manager_id,
                status="Recommended"
            )

            stale = remaining.iloc[0]

            stale_id = int(
                stale["recommendation_id"]
            )

            set_agent_availability(
                manager_id,
                stale["agent_id"],
                False
            )

            expired = get_recommendations(
                manager_id,
                status="Expired"
            )

            assert stale_id in (
                expired["recommendation_id"].values
            )

            try:

                approve_recommendation(
                    manager_id,
                    stale_id
                )

            except ValueError:

                print(
                    "Expired recommendation rejection: PASSED"
                )

            else:

                raise AssertionError(
                    "Expired recommendation was approved."
                )

            # Test regeneration

            new_result = generate_and_save_recommendations(
                manager_id
            )

            new_recommendations = (
                new_result["recommendations"]
            )

            assert case_id not in (
                new_recommendations["CaseID"].values
            )

            assert stale["agent_id"] not in (
                new_recommendations["AgentID"].values
            )

            assert len(
                get_assignments(manager_id)
            ) == 1

            print("Dynamic regeneration: PASSED")

            print("Existing assignment preserved: PASSED")

            # Database consistency

            with database_session() as conn:

                integrity = conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()[0]

                violations = conn.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall()

                assert integrity == "ok"

                assert len(violations) == 0

                logs = conn.execute("""

                    SELECT COUNT(*)

                    FROM audit_logs

                    WHERE action = 'APPROVE_RECOMMENDATION'

                    AND entity_id = ?

                """, (str(first_id),)).fetchone()[0]

                assert logs == 1

            print("Database integrity: PASSED")

            print("Approval audit logging: PASSED")

            print(
                "\nAll assignment management tests passed."
            )

        finally:

            database.DB_PATH = original_db_path

    print("Temporary test database removed.")

    print("Original database remains unchanged.")

def verify_assignment_lifecycle():

    import tempfile
    import sqlite3

    from pathlib import Path

    import src.database as database

    from src.agent_management import (
        get_agent_by_id,
        update_agent,
        set_agent_active_status
    )

    from src.case_management import (
        get_case_by_id
    )

    original_db_path = database.DB_PATH

    with tempfile.TemporaryDirectory() as temp_dir:

        test_db_path = (
            Path(temp_dir) / "test_lifecycle.db"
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

            result = generate_and_save_recommendations(
                user_id
            )

            pending = get_recommendations(
                user_id,
                status="Recommended",
                run_id=result["run_id"]
            )

            first = pending.iloc[0]

            recommendation_id = int(
                first["recommendation_id"]
            )

            case_id = first["case_id"]

            agent_id = first["agent_id"]

            original_agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assignment_id = approve_recommendation(
                user_id,
                recommendation_id
            )

            print("\nASSIGNMENT LIFECYCLE TESTS")

            # Test progress update

            update_case_progress(
                user_id,
                assignment_id,
                "In Progress"
            )

            case = get_case_by_id(
                user_id,
                case_id
            )

            assert case["case_status"] == "In Progress"

            print("Case progress update: PASSED")

            # Test On Hold

            update_case_progress(
                user_id,
                assignment_id,
                "On Hold"
            )

            case = get_case_by_id(
                user_id,
                case_id
            )

            assert case["case_status"] == "On Hold"

            print("On Hold status: PASSED")

            # Test resuming case

            update_case_progress(
                user_id,
                assignment_id,
                "In Progress"
            )

            case = get_case_by_id(
                user_id,
                case_id
            )

            assert case["case_status"] == "In Progress"

            print("Resume case: PASSED")

            # Test invalid transition

            try:

                update_case_progress(
                    user_id,
                    assignment_id,
                    "Pending"
                )

            except ValueError:

                print(
                    "Invalid status transition rejection: PASSED"
                )

            else:

                raise AssertionError(
                    "Invalid transition was accepted."
                )

            # Test agent capacity restriction

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            try:

                update_agent(
                    user_id=user_id,
                    agent_id=agent_id,
                    agent_name=agent["agent_name"],
                    region=agent["region"],
                    experience_years=agent["experience_years"],
                    max_capacity=agent["current_workload"] - 1,
                    existing_workload=agent["existing_workload"],
                    availability=True
                )

            except ValueError:

                print(
                    "Active workload capacity protection: PASSED"
                )

            else:

                raise AssertionError(
                    "Invalid capacity reduction was accepted."
                )

            # Test agent deactivation restriction

            try:

                set_agent_active_status(
                    user_id,
                    agent_id,
                    False
                )

            except ValueError:

                print(
                    "Active agent deactivation protection: PASSED"
                )

            else:

                raise AssertionError(
                    "Agent with active cases was deactivated."
                )

            # Test assignment completion

            complete_assignment(
                user_id,
                assignment_id,
                "Test case handling completed."
            )

            case = get_case_by_id(
                user_id,
                case_id
            )

            assert case["case_status"] == "Closed"

            completed = get_assignments(
                user_id,
                status="Completed"
            )

            assert assignment_id in (
                completed["assignment_id"].values
            )

            print("Assignment completion: PASSED")

            # Verify released capacity

            agent = get_agent_by_id(
                user_id,
                agent_id
            )

            assert (
                agent["current_workload"]
                == original_agent["current_workload"]
            )

            assert (
                agent["available_capacity"]
                == original_agent["available_capacity"]
            )

            print("Capacity release after completion: PASSED")

            # Prevent repeated completion

            try:

                complete_assignment(
                    user_id,
                    assignment_id,
                    "Repeated completion test."
                )

            except ValueError:

                print(
                    "Repeated completion rejection: PASSED"
                )

            else:

                raise AssertionError(
                    "Completed assignment was completed again."
                )

            # Generate fresh recommendations

            result = generate_and_save_recommendations(
                user_id
            )

            assert case_id not in (
                result["recommendations"]["CaseID"].values
            )

            print(
                "Closed case excluded from optimization: PASSED"
            )

            pending = get_recommendations(
                user_id,
                status="Recommended",
                run_id=result["run_id"]
            )

            second = pending.iloc[0]

            second_case_id = second["case_id"]

            second_agent_id = second["agent_id"]

            second_agent_before = get_agent_by_id(
                user_id,
                second_agent_id
            )

            second_assignment_id = approve_recommendation(
                user_id,
                int(second["recommendation_id"])
            )

            # Test cancellation

            cancel_assignment(
                user_id,
                second_assignment_id,
                "Test assignment requires reassessment."
            )

            case = get_case_by_id(
                user_id,
                second_case_id
            )

            assert case["case_status"] == "Pending"

            cancelled = get_assignments(
                user_id,
                status="Cancelled"
            )

            assert second_assignment_id in (
                cancelled["assignment_id"].values
            )

            print("Assignment cancellation: PASSED")

            # Verify released capacity

            second_agent_after = get_agent_by_id(
                user_id,
                second_agent_id
            )

            assert (
                second_agent_after["current_workload"]
                == second_agent_before["current_workload"]
            )

            assert (
                second_agent_after["available_capacity"]
                == second_agent_before["available_capacity"]
            )

            print("Capacity release after cancellation: PASSED")

            # Verify eligibility for reassignment

            result = generate_and_save_recommendations(
                user_id
            )

            assert second_case_id in (
                result["cases"]["CaseID"].values
            )

            print(
                "Cancelled case eligible for reassignment: PASSED"
            )

            # Verify historical records

            assert len(
                get_assignments(user_id)
            ) == 2

            assert len(
                get_assignments(
                    user_id,
                    status="Active"
                )
            ) == 0

            print("Assignment history preserved: PASSED")

            # Verify database integrity and audit records

            with database_session() as conn:

                assert conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()[0] == "ok"

                assert len(
                    conn.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchall()
                ) == 0

                completion_logs = conn.execute("""

                    SELECT COUNT(*)
                    FROM audit_logs
                    WHERE action = 'COMPLETE_ASSIGNMENT'
                    AND entity_id = ?

                """, (str(assignment_id),)).fetchone()[0]

                cancellation_logs = conn.execute("""

                    SELECT COUNT(*)
                    FROM audit_logs
                    WHERE action = 'CANCEL_ASSIGNMENT'
                    AND entity_id = ?

                """, (
                    str(second_assignment_id),
                )).fetchone()[0]

                assert completion_logs == 1
                assert cancellation_logs == 1

            print("Database integrity: PASSED")
            print("Lifecycle audit logging: PASSED")

            print(
                "\nAll assignment lifecycle tests passed."
            )

        finally:

            database.DB_PATH = original_db_path

    print("Temporary test database removed.")
    print("Original database remains unchanged.")

if __name__ == "__main__":

    verify_assignment_management()

    verify_assignment_lifecycle()