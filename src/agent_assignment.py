import math
import pandas as pd

from ortools.sat.python import cp_model

from src.database import database_session


COMPATIBILITY_MATRIX = {

    "Simple": {
        "Junior": 100,
        "Intermediate": 85,
        "Senior": 70
    },

    "Moderate": {
        "Junior": 60,
        "Intermediate": 100,
        "Senior": 90
    },

    "Complex": {
        "Junior": 0,
        "Intermediate": 0,
        "Senior": 100
    }

}

def load_assignment_data(conn=None):

    if conn is None:

        with database_session() as connection:

            return load_assignment_data(connection)

    # Retrieve pending recovery cases

    cases = pd.read_sql_query("""

        SELECT

            case_id AS CaseID,

            region AS Region,

            complexity AS Complexity,

            priority_score AS PriorityScore

        FROM recovery_cases AS c

        WHERE case_status = 'Pending'

        AND priority_score IS NOT NULL

        AND NOT EXISTS (

            SELECT 1

            FROM assignments AS a

            WHERE a.case_id = c.case_id

            AND a.assignment_status = 'Active'

        )

        ORDER BY priority_score DESC, case_id

    """, conn)

    # Retrieve active recovery agents

    agents = pd.read_sql_query("""

        SELECT

            ag.agent_id AS AgentID,

            ag.agent_name AS AgentName,

            ag.region AS Region,

            ag.experience_years AS ExperienceYears,

            ag.expertise_level AS ExpertiseLevel,

            ag.max_capacity AS MaxCapacity,

            ag.existing_workload AS ExistingWorkload,

            ag.availability AS Availability,

            (

                SELECT COUNT(*)

                FROM assignments AS a

                WHERE a.agent_id = ag.agent_id

                AND a.assignment_status = 'Active'

            ) AS ActiveAssignments

        FROM agents AS ag

        WHERE ag.is_active = 1

        ORDER BY ag.agent_id

    """, conn)

    agents["Availability"] = (
        agents["Availability"].astype(bool)
    )

    agents["CurrentWorkload"] = (

        agents["ExistingWorkload"]

        + agents["ActiveAssignments"]

    )

    agents["AvailableCapacity"] = (

        agents["MaxCapacity"]

        - agents["CurrentWorkload"]

    ).clip(lower=0)

    agents.loc[

        ~agents["Availability"],

        "AvailableCapacity"

    ] = 0

    return cases, agents

def validate_assignment_inputs(cases, agents):

    required_case_columns = [

        "CaseID",
        "Region",
        "Complexity",
        "PriorityScore"

    ]

    required_agent_columns = [

        "AgentID",
        "Region",
        "ExpertiseLevel",
        "MaxCapacity",
        "CurrentWorkload",
        "AvailableCapacity",
        "Availability"

    ]

    for column in required_case_columns:

        if column not in cases.columns:

            raise ValueError(
                f"Missing case column: {column}"
            )

    for column in required_agent_columns:

        if column not in agents.columns:

            raise ValueError(
                f"Missing agent column: {column}"
            )

    if cases[required_case_columns].isna().any().any():

        raise ValueError(
            "Missing values in recovery cases."
        )

    if agents[required_agent_columns].isna().any().any():

        raise ValueError(
            "Missing values in agent information."
        )

    if cases["CaseID"].duplicated().any():

        raise ValueError("Duplicate case IDs.")

    if agents["AgentID"].duplicated().any():

        raise ValueError("Duplicate agent IDs.")

    if not cases["PriorityScore"].between(0, 100).all():

        raise ValueError("Invalid priority scores.")

    if not cases["Complexity"].isin(
        ["Simple", "Moderate", "Complex"]
    ).all():

        raise ValueError("Invalid case complexity.")

    if not agents["ExpertiseLevel"].isin(
        ["Junior", "Intermediate", "Senior"]
    ).all():

        raise ValueError("Invalid expertise level.")

    for column in [

        "MaxCapacity",

        "CurrentWorkload",

        "AvailableCapacity"

    ]:

        for value in agents[column]:

            number = float(value)

            if (

                not math.isfinite(number)

                or number < 0

                or not number.is_integer()

            ):

                raise ValueError(
                    f"Invalid value in {column}"
                )

    if (agents["MaxCapacity"] <= 0).any():

        raise ValueError(
            "Maximum capacity must be positive."
        )

    if (

        agents["CurrentWorkload"]

        > agents["MaxCapacity"]

    ).any():

        raise ValueError(
            "An agent's workload exceeds maximum capacity."
        )

    if not agents["Availability"].isin(
        [True, False]
    ).all():

        raise ValueError("Invalid availability.")

    expected_capacity = (

        agents["MaxCapacity"]

        - agents["CurrentWorkload"]

    ).where(

        agents["Availability"].astype(bool),

        0

    )

    if not (

        agents["AvailableCapacity"]

        == expected_capacity

    ).all():

        raise ValueError(
            "Incorrect available capacity."
        )

    for dataframe, columns in [

        (cases, ["CaseID", "Region"]),

        (agents, ["AgentID", "Region"])

    ]:

        for column in columns:

            if dataframe[column].astype(
                str
            ).str.strip().eq("").any():

                raise ValueError(
                    f"Empty value in {column}"
                )

    return True

def is_agent_eligible(case, agent):

    if not agent["Availability"]:

        return False

    if agent["AvailableCapacity"] <= 0:

        return False

    if case["Region"] != agent["Region"]:

        return False

    if (

        case["Complexity"] == "Complex"

        and agent["ExpertiseLevel"] != "Senior"

    ):

        return False

    return True

def calculate_compatibility(case, agent):

    if not is_agent_eligible(case, agent):

        return 0

    return COMPATIBILITY_MATRIX[

        case["Complexity"]

    ][

        agent["ExpertiseLevel"]

    ]

def build_eligible_pairs(cases, agents):

    eligible_pairs = {}

    for _, case in cases.iterrows():

        for _, agent in agents.iterrows():

            if is_agent_eligible(case, agent):

                pair = (

                    case["CaseID"],

                    agent["AgentID"]

                )

                eligible_pairs[pair] = (

                    calculate_compatibility(

                        case,

                        agent

                    )

                )

    return eligible_pairs

def optimize_assignments(cases, agents):

    validate_assignment_inputs(cases, agents)

    columns = [

        "CaseID",

        "AgentID",

        "Region",

        "Complexity",

        "PriorityScore",

        "ExpertiseLevel",

        "CompatibilityScore",

        "AssignmentStatus"

    ]

    eligible_pairs = build_eligible_pairs(

        cases,

        agents

    )

    # Handle situations with no eligible assignments

    if not eligible_pairs:

        return (

            pd.DataFrame(columns=columns),

            pd.DataFrame([{

                "Stage": "Eligibility",

                "Status": "NO_ELIGIBLE_PAIRS",

                "ObjectiveValue": 0

            }])

        )

    model = cp_model.CpModel()

    case_lookup = cases.set_index("CaseID")

    agent_lookup = agents.set_index("AgentID")

    case_ids = cases["CaseID"].tolist()

    agent_ids = agents["AgentID"].tolist()

    # Create binary decision variables

    x = {}

    for case_id, agent_id in eligible_pairs:

        x[case_id, agent_id] = model.NewBoolVar(

            f"assign_{case_id}_{agent_id}"

        )

    # Constraint 1:
    # Each case can be assigned at most once

    for case_id in case_ids:

        variables = [

            variable

            for (cid, aid), variable in x.items()

            if cid == case_id

        ]

        if variables:

            model.Add(sum(variables) <= 1)

    # Constraint 2:
    # Agent capacity must not be exceeded

    agent_loads = {}

    for agent_id in agent_ids:

        capacity = int(

            agent_lookup.loc[

                agent_id,

                "AvailableCapacity"

            ]

        )

        variables = [

            variable

            for (cid, aid), variable in x.items()

            if aid == agent_id

        ]

        agent_loads[agent_id] = model.NewIntVar(

            0,

            capacity,

            f"load_{agent_id}"

        )

        model.Add(

            agent_loads[agent_id] == sum(variables)

        )

    # Objective 1:
    # Maximize assigned cases

    total_assigned = sum(x.values())

    # Objective 2:
    # Maximize total priority

    priority_objective = sum(

        int(round(

            case_lookup.loc[

                case_id,

                "PriorityScore"

            ] * 100

        )) * variable

        for (case_id, agent_id), variable in x.items()

    )

    # Objective 3:
    # Maximize compatibility

    compatibility_objective = sum(

        eligible_pairs[case_id, agent_id]

        * variable

        for (case_id, agent_id), variable in x.items()

    )

    # Objective 4:
    # Minimize maximum agent utilization

    max_utilization = model.NewIntVar(

        0,

        10000,

        "max_utilization"

    )

    for agent_id in agent_ids:

        agent = agent_lookup.loc[agent_id]

        if not agent["Availability"]:

            continue

        maximum = int(agent["MaxCapacity"])

        current = int(agent["CurrentWorkload"])

        model.Add(

            10000 * (

                current + agent_loads[agent_id]

            )

            <= maximum * max_utilization

        )

    # Define optimization stages

    stages = [

        ("Assigned cases", total_assigned, "max"),

        ("Priority", priority_objective, "max"),

        ("Compatibility", compatibility_objective, "max"),

        ("Maximum utilization", max_utilization, "min")

    ]

    solver = cp_model.CpSolver()

    solver.parameters.max_time_in_seconds = 15.0

    solver.parameters.num_search_workers = 4

    stage_results = []

    selected_pairs = []

    feasible_solution_found = False

    # Sequential optimization

    for stage_name, objective, direction in stages:

        if direction == "max":

            model.Maximize(objective)

        else:

            model.Minimize(objective)

        status = solver.Solve(model)

        status_name = solver.StatusName(status)

        if status == cp_model.MODEL_INVALID:

            raise RuntimeError(
                "Invalid optimization model."
            )

        if status not in [

            cp_model.OPTIMAL,

            cp_model.FEASIBLE

        ]:

            stage_results.append({

                "Stage": stage_name,

                "Status": status_name,

                "ObjectiveValue": None

            })

            if not feasible_solution_found:

                raise RuntimeError(

                    f"No feasible solution returned: "

                    f"{status_name}"

                )

            break

        feasible_solution_found = True

        objective_value = int(

            round(solver.ObjectiveValue())

        )

        stage_results.append({

            "Stage": stage_name,

            "Status": status_name,

            "ObjectiveValue": objective_value

        })

        selected_pairs = [

            (case_id, agent_id)

            for (case_id, agent_id), variable in x.items()

            if solver.Value(variable) == 1

        ]

        # Do not claim optimality for a feasible-only result

        if status != cp_model.OPTIMAL:

            break

        # Preserve the previous optimal objective

        model.Add(objective == objective_value)

        # Reuse the solution in the next stage

        model.ClearHints()

        for variable in x.values():

            model.AddHint(

                variable,

                solver.Value(variable)

            )

    # Convert the solution into recommendations

    recommendations = []

    for case_id, agent_id in selected_pairs:

        case = case_lookup.loc[case_id]

        agent = agent_lookup.loc[agent_id]

        recommendations.append({

            "CaseID": case_id,

            "AgentID": agent_id,

            "Region": case["Region"],

            "Complexity": case["Complexity"],

            "PriorityScore": case["PriorityScore"],

            "ExpertiseLevel": agent["ExpertiseLevel"],

            "CompatibilityScore":

                eligible_pairs[case_id, agent_id],

            "AssignmentStatus": "Recommended"

        })

    recommendations_df = pd.DataFrame(

        recommendations,

        columns=columns

    )

    recommendations_df = (

        recommendations_df

        .sort_values(

            ["PriorityScore", "CaseID"],

            ascending=[False, True]

        )

        .reset_index(drop=True)

    )

    return recommendations_df, pd.DataFrame(stage_results)

def generate_assignment_explanation(case, agent):

    if not is_agent_eligible(case, agent):

        raise ValueError(
            "Cannot explain an ineligible recommendation."
        )

    compatibility = calculate_compatibility(

        case,

        agent

    )

    explanation = (

        f"This agent was recommended as part of the "

        f"overall assignment solution. "

        f"Both the case and agent belong to "

        f"{case['Region']}. "

        f"The case complexity is "

        f"{case['Complexity']}, and the agent has "

        f"{agent['ExpertiseLevel']} expertise. "

        f"The agent is available and had "

        f"{agent['AvailableCapacity']} free assignment "

        f"slots before optimization. "

        f"The compatibility score is "

        f"{compatibility} out of 100. "

    )

    if case["Complexity"] == "Complex":

        explanation += (

            "The case requires a senior agent, "

            "and this agent satisfies that requirement. "

        )

    explanation += (

        "The recommendation considers case coverage, "

        "case priority, expertise compatibility "

        "and workload utilization. "

        "Final approval is required from the manager."

    )

    return explanation

def get_unassigned_reason(case, agents):

    if agents.empty:

        return "No active recovery agents available."

    regional_agents = agents[

        agents["Region"] == case["Region"]

    ]

    if regional_agents.empty:

        return "No active agent in the required region."

    available_agents = regional_agents[

        regional_agents["Availability"]

    ]

    if available_agents.empty:

        return "Agents in this region are unavailable."

    if case["Complexity"] == "Complex":

        available_agents = available_agents[

            available_agents["ExpertiseLevel"] == "Senior"

        ]

        if available_agents.empty:

            return "No available senior agent in this region."

    capacity_agents = available_agents[

        available_agents["AvailableCapacity"] > 0

    ]

    if capacity_agents.empty:

        return "Eligible agents have no remaining capacity."

    return (

        "Eligible agents exist, but this case was "

        "not selected in the returned optimization solution."

    )

def get_unassigned_cases(cases, agents, recommendations):

    assigned_ids = set(

        recommendations["CaseID"]

    )

    unassigned = cases[

        ~cases["CaseID"].isin(assigned_ids)

    ].copy()

    unassigned["UnassignedReason"] = [

        get_unassigned_reason(case, agents)

        for _, case in unassigned.iterrows()

    ]

    return unassigned

def generate_workload_summary(agents, recommendations):

    summary = agents.copy()

    assignment_counts = (

        recommendations

        .groupby("AgentID")

        .size()

    )

    summary["RecommendedNewCases"] = (

        summary["AgentID"]

        .map(assignment_counts)

        .fillna(0)

        .astype(int)

    )

    summary["ProposedWorkload"] = (

        summary["CurrentWorkload"]

        + summary["RecommendedNewCases"]

    )

    summary["RemainingCapacity"] = (

        summary["MaxCapacity"]

        - summary["ProposedWorkload"]

    )

    summary["UtilizationPercentage"] = (

        summary["ProposedWorkload"]

        / summary["MaxCapacity"]

        * 100

    ).round(2)

    return summary

def verify_assignment_solution(

    cases,

    agents,

    recommendations

):

    if recommendations["CaseID"].duplicated().any():

        raise ValueError(
            "Multiple recommendations for one case."
        )

    case_lookup = cases.set_index("CaseID")

    agent_lookup = agents.set_index("AgentID")

    for _, recommendation in recommendations.iterrows():

        case = case_lookup.loc[

            recommendation["CaseID"]

        ]

        agent = agent_lookup.loc[

            recommendation["AgentID"]

        ]

        if not is_agent_eligible(case, agent):

            raise ValueError(
                "Ineligible assignment generated."
            )

        expected_compatibility = (

            calculate_compatibility(case, agent)

        )

        if (

            recommendation["CompatibilityScore"]

            != expected_compatibility

        ):

            raise ValueError(
                "Incorrect compatibility score."
            )

        if recommendation["AssignmentStatus"] != "Recommended":

            raise ValueError(
                "Incorrect recommendation status."
            )

    workload = generate_workload_summary(

        agents,

        recommendations

    )

    if (

        workload["RecommendedNewCases"]

        > workload["AvailableCapacity"]

    ).any():

        raise ValueError(
            "Available agent capacity exceeded."
        )

    if (

        workload["ProposedWorkload"]

        > workload["MaxCapacity"]

    ).any():

        raise ValueError(
            "Maximum agent capacity exceeded."
        )

    unassigned = get_unassigned_cases(

        cases,

        agents,

        recommendations

    )

    if (

        len(recommendations) + len(unassigned)

        != len(cases)

    ):

        raise ValueError(
            "Case count mismatch."
        )

    return True

def generate_recommendations(conn=None):

    cases, agents = load_assignment_data(conn)

    recommendations, optimization_results = (

        optimize_assignments(cases, agents)

    )

    verify_assignment_solution(

        cases,

        agents,

        recommendations

    )

    unassigned = get_unassigned_cases(

        cases,

        agents,

        recommendations

    )

    workload = generate_workload_summary(

        agents,

        recommendations

    )

    return {

        "cases": cases,

        "agents": agents,

        "recommendations": recommendations,

        "unassigned_cases": unassigned,

        "workload_summary": workload,

        "optimization_results": optimization_results

    }

def verify_agent_assignment():

    result = generate_recommendations()

    cases = result["cases"]

    agents = result["agents"]

    recommendations = result["recommendations"]

    unassigned = result["unassigned_cases"]

    workload = result["workload_summary"]

    print("Agent assignment data loaded successfully.")

    print("\nPending cases:", len(cases))

    print("Active agents:", len(agents))

    print(

        "Total available capacity:",

        agents["AvailableCapacity"].sum()

    )

    print(

        "Eligible case-agent pairs:",

        len(build_eligible_pairs(cases, agents))

    )

    print("\nOptimization results:")

    print(

        result["optimization_results"]

        .to_string(index=False)

    )

    print(

        "\nRecommended cases:",

        len(recommendations)

    )

    print(

        "Unassigned cases:",

        len(unassigned)

    )

    print("\nTop 10 recommendations:")

    print(

        recommendations.head(10)

        .to_string(index=False)

    )

    print("\nUnassigned cases:")

    print(

        unassigned.to_string(index=False)

    )

    print("\nAgent workload summary:")

    print(

        workload[[

            "AgentID",

            "MaxCapacity",

            "CurrentWorkload",

            "RecommendedNewCases",

            "ProposedWorkload",

            "RemainingCapacity",

            "UtilizationPercentage"

        ]].to_string(index=False)

    )

    if not recommendations.empty:

        sample = recommendations.iloc[0]

        case = cases.set_index("CaseID").loc[

            sample["CaseID"]

        ]

        agent = agents.set_index("AgentID").loc[

            sample["AgentID"]

        ]

        print("\nSample recommendation explanation:")

        print("Case:", sample["CaseID"])

        print("Agent:", sample["AgentID"])

        print(

            generate_assignment_explanation(

                case,

                agent

            )

        )

    print("\nAll assignment verification checks passed.")

def test_dynamic_scenarios():

    cases, agents = load_assignment_data()

    # Scenario 1:
    # Add a senior agent in Nashik

    new_agent = pd.DataFrame([{

        "AgentID": "TEST_SENIOR",

        "AgentName": "Test Senior Agent",

        "Region": "Nashik",

        "ExperienceYears": 6,

        "ExpertiseLevel": "Senior",

        "MaxCapacity": 10,

        "ExistingWorkload": 0,

        "ActiveAssignments": 0,

        "CurrentWorkload": 0,

        "AvailableCapacity": 10,

        "Availability": True

    }])

    modified_agents = pd.concat(

        [agents, new_agent],

        ignore_index=True

    )

    recommendations, stages = optimize_assignments(

        cases,

        modified_agents

    )

    verify_assignment_solution(

        cases,

        modified_agents,

        recommendations

    )

    print(

        "\nScenario 1 - Add Nashik senior agent:",

        len(recommendations),

        "recommended cases"

    )

    # Scenario 2:
    # Make an agent unavailable

    unavailable_agents = agents.copy()

    unavailable_agents.loc[

        unavailable_agents["AgentID"] == "A001",

        ["Availability", "AvailableCapacity"]

    ] = [False, 0]

    recommendations, stages = optimize_assignments(

        cases,

        unavailable_agents

    )

    verify_assignment_solution(

        cases,

        unavailable_agents,

        recommendations

    )

    assert "A001" not in recommendations["AgentID"].values

    print(

        "Scenario 2 - Agent A001 unavailable:",

        len(recommendations),

        "recommended cases"

    )

    # Scenario 3:
    # Reduce available capacity

    limited_agents = agents.copy()

    limited_agents["MaxCapacity"] = (

        limited_agents["CurrentWorkload"] + 2

    )

    limited_agents["AvailableCapacity"] = (

        2 * limited_agents["Availability"].astype(int)

    )

    recommendations, stages = optimize_assignments(

        cases,

        limited_agents

    )

    verify_assignment_solution(

        cases,

        limited_agents,

        recommendations

    )

    assert len(recommendations) <= (

        limited_agents["AvailableCapacity"].sum()

    )

    print(

        "Scenario 3 - Limited capacity:",

        len(recommendations),

        "recommended cases"

    )

    # Scenario 4:
    # All agents unavailable

    inactive_agents = agents.copy()

    inactive_agents["Availability"] = False

    inactive_agents["AvailableCapacity"] = 0

    recommendations, stages = optimize_assignments(

        cases,

        inactive_agents

    )

    assert recommendations.empty

    print(

        "Scenario 4 - All agents unavailable:",

        len(recommendations),

        "recommended cases"

    )

    # Scenario 5:
    # No pending recovery cases

    empty_cases = cases.iloc[0:0].copy()

    recommendations, stages = optimize_assignments(

        empty_cases,

        agents

    )

    assert recommendations.empty

    print(

        "Scenario 5 - No pending cases:",

        len(recommendations),

        "recommended cases"

    )

    print("\nAll dynamic scenario tests passed.")

if __name__ == "__main__":

    verify_agent_assignment()

    test_dynamic_scenarios()