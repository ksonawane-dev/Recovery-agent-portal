import time
from pathlib import Path

import streamlit as st

import pandas as pd

from src.database import database_session
from src.authentication import require_role

from src.authentication import (
    authenticate_user,
    get_user_by_id,
    record_logout
)

import pandas as pd

from src.case_management import (
    get_cases,
    get_case_by_id,
    add_case,
    update_case,
    update_case_model_features
)

from src.prediction import load_model_artifacts

from src.agent_management import (
    get_agents,
    get_agent_by_id,
    add_agent,
    update_agent,
    set_agent_availability,
    set_agent_active_status
)
from src.assignment_management import (
    get_assignments,
    update_case_progress,
    complete_assignment,
    cancel_assignment
)
from src.assignment_management import (
    generate_and_save_recommendations,
    get_recommendations,
    approve_recommendation,
    reject_recommendation
)

from src.agent_assignment import (
    generate_assignment_explanation
)
from src.explainability import (
    explain_database_case,
    create_shap_chart,
    get_top_factors
)

from src.prioritization import (
    calculate_database_case_priority
)

from src.settings_management import (
    get_settings,
    update_settings,
    reset_settings
)


# Application configuration

st.set_page_config(
    page_title="Recovery Intelligence Portal",
    page_icon="📋",
    layout="wide",
    initial_sidebar_state="expanded"
)


BASE_DIR = Path(__file__).resolve().parent

SESSION_TIMEOUT = 1800
def load_css():

    css_path = BASE_DIR / "assets" / "style.css"

    if css_path.exists():

        st.markdown(
            f"<style>{css_path.read_text()}</style>",
            unsafe_allow_html=True
        )


load_css()

def initialize_session():

    defaults = {
        "authenticated": False,
        "user": None,
        "last_activity": None,
        "login_attempts": 0,
        "locked_until": 0
    }

    for key, value in defaults.items():

        if key not in st.session_state:

            st.session_state[key] = value


initialize_session()

def login_page():

    st.markdown(
        """
        <div class="login-heading">
            Recovery Intelligence Portal
        </div>

        <div class="login-subtitle">
            AI-Based Case Prioritization & Agent Assignment
        </div>
        """,
        unsafe_allow_html=True
    )

    left, center, right = st.columns([1, 1.3, 1])

    with center:

        with st.form(
            "login_form",
            clear_on_submit=True
        ):

            st.subheader("Welcome back")

            st.caption(
                "Sign in to access your recovery workspace."
            )

            username = st.text_input(
                "Username",
                placeholder="Enter your username"
            )

            password = st.text_input(
                "Password",
                type="password",
                placeholder="Enter your password"
            )

            submitted = st.form_submit_button(
                "Sign In",
                type="primary",
                use_container_width=True
            )

        if submitted:

            current_time = time.time()

            if current_time < st.session_state["locked_until"]:

                remaining = int(
                    st.session_state["locked_until"]
                    - current_time
                )

                st.error(
                    f"Too many login attempts. "
                    f"Try again in {remaining + 1} seconds."
                )

                return

            if not username.strip() or not password:

                st.warning(
                    "Please enter your username and password."
                )

                return

            try:

                user = authenticate_user(
                    username,
                    password
                )

            except Exception:

                st.error(
                    "Unable to sign in. Please try again."
                )

                return

            if user is not None:

                st.session_state["authenticated"] = True

                st.session_state["user"] = user

                st.session_state["last_activity"] = time.time()

                st.session_state["login_attempts"] = 0

                st.session_state["locked_until"] = 0

                st.rerun()

            else:

                st.session_state["login_attempts"] += 1

                if st.session_state["login_attempts"] >= 5:

                    st.session_state["locked_until"] = (
                        time.time() + 60
                    )

                    st.session_state["login_attempts"] = 0

                    st.error(
                        "Too many failed attempts. "
                        "Try again after 60 seconds."
                    )

                else:

                    st.error(
                        "Invalid username or password."
                    )

        st.markdown(
            """
            <div class="portal-footer">
                Recovery Decision Support System<br>
                Authorized personnel only
            </div>
            """,
            unsafe_allow_html=True
        )

def logout():

    user = st.session_state.get("user")

    if user:

        try:

            record_logout(user["user_id"])

        except Exception:

            pass

    st.session_state.clear()

    st.rerun()

def validate_session():

    if not st.session_state["authenticated"]:

        return False

    user = st.session_state["user"]

    last_activity = st.session_state["last_activity"]

    if user is None or last_activity is None:

        logout()

    if time.time() - last_activity >= SESSION_TIMEOUT:

        logout()

    current_user = get_user_by_id(
        user["user_id"]
    )

    if current_user is None:

        logout()

    if not current_user["is_active"]:

        logout()

    st.session_state["user"] = current_user

    st.session_state["last_activity"] = time.time()

    return True

def sidebar_navigation():

    user = st.session_state["user"]

    pages = [
        "Dashboard",
        "Recovery Cases",
        "Case Analysis",
        "Agent Management",
        "Recommendations",
        "Assignments",
        "Settings",
        "Audit Logs"
    ]

    if user["role"] == "Admin":

        pages.append("User Management")

    if st.session_state.get("selected_page") not in pages:

        st.session_state["selected_page"] = "Dashboard"

    with st.sidebar:

        st.markdown(
            """
            <div class="sidebar-brand">
                Recovery AI
            </div>

            <div class="sidebar-subtitle">
                Recovery Management Portal
            </div>
            """,
            unsafe_allow_html=True
        )

        st.divider()

        st.markdown(f"**{user['full_name']}**")

        st.caption(f"{user['role']} Account")

        st.divider()

        st.caption("WORKSPACE")

        for page in pages:

            is_selected = (
                st.session_state["selected_page"] == page
            )

            if st.button(
                page,
                key=f"nav_{page}",
                type="primary" if is_selected else "secondary",
                width="stretch"
            ):

                st.session_state["selected_page"] = page

                st.rerun()

        st.divider()

        if st.button(
            "Logout",
            width="stretch"
        ):

            logout()

        st.caption("Recovery AI | Version 1.0")

    return st.session_state["selected_page"]

def dashboard_page():

    user = st.session_state["user"]

    user_id = user["user_id"]

    st.title("Dashboard")

    st.caption("Recovery operations overview")

    st.write(f"Welcome, **{user['full_name']}**")

    # Retrieve current database information

    try:

        cases = get_cases(user_id)

        agents = get_agents(user_id)

        assignments = get_assignments(user_id)

    except Exception:

        st.error("Unable to load dashboard information.")

        return

    # Calculate summary values

    pending_cases = cases[
        cases["case_status"] == "Pending"
    ]

    open_cases = cases[
        cases["case_status"] != "Closed"
    ]

    active_assignments = assignments[
        assignments["assignment_status"] == "Active"
    ]

    active_agents = agents[
        agents["is_active"] == 1
    ]

    available_agents = active_agents[
        (active_agents["availability"] == 1)
        & (active_agents["available_capacity"] > 0)
    ]

    # Section 1: Summary cards

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Total Cases",
        len(cases)
    )

    col2.metric(
        "Pending Cases",
        len(pending_cases)
    )

    col3.metric(
        "Active Assignments",
        len(active_assignments)
    )

    col4.metric(
        "Available Agents",
        len(available_agents)
    )

    st.divider()

    # Section 2 and 3

    left, right = st.columns([1, 1.2])

    with left:

        st.subheader("Priority Distribution")

        st.caption("Priority levels of non-closed cases")

        priority_counts = (
            open_cases["priority_category"]
            .value_counts()
            .reindex(
                ["High", "Medium", "Low"],
                fill_value=0
            )
        )

        priority_data = pd.DataFrame({
            "Priority": priority_counts.index,
            "Cases": priority_counts.values
        })

        st.bar_chart(
            priority_data,
            x="Priority",
            y="Cases",
            color="#0F766E",
            sort=False,
            height=300
        )

        p1, p2, p3 = st.columns(3)

        p1.metric(
            "High",
            int(priority_counts["High"])
        )

        p2.metric(
            "Medium",
            int(priority_counts["Medium"])
        )

        p3.metric(
            "Low",
            int(priority_counts["Low"])
        )

    with right:

        st.subheader("Agent Workload")

        st.caption("Current workload against maximum capacity")

        if active_agents.empty:

            st.info("No active agents available.")

        else:

            workload_data = active_agents[[
                "agent_name",
                "current_workload",
                "max_capacity",
                "utilization_percentage"
            ]].copy()

            workload_data = workload_data.sort_values(
                "utilization_percentage",
                ascending=False
            )

            st.dataframe(

                workload_data,

                column_config={

                    "agent_name": "Agent",

                    "current_workload": "Workload",

                    "max_capacity": "Capacity",

                    "utilization_percentage":
                        st.column_config.ProgressColumn(
                            "Utilization",
                            format="%.1f%%",
                            min_value=0,
                            max_value=100
                        )

                },

                hide_index=True,

                width="stretch",

                height=410
            )

    st.divider()

    # Section 4: Top pending cases

    st.subheader("Cases Requiring Attention")

    st.caption(
        "Top 10 pending cases ranked by priority score"
    )

    if pending_cases.empty:

        st.success("No pending recovery cases.")

    else:

        top_cases = pending_cases.sort_values(
            "priority_score",
            ascending=False
        ).head(10)

        display_cases = top_cases[[

            "case_id",
            "customer_name",
            "region",
            "complexity",
            "outstanding_balance",
            "priority_score",
            "priority_category"

        ]].copy()

        st.dataframe(

            display_cases,

            column_config={

                "case_id": "Case ID",

                "customer_name": "Customer",

                "region": "Region",

                "complexity": "Complexity",

                "outstanding_balance":
                    st.column_config.NumberColumn(
                        "Outstanding Balance",
                        format="%.2f"
                    ),

                "priority_score":
                    st.column_config.ProgressColumn(
                        "Priority Score",
                        format="%.2f",
                        min_value=0,
                        max_value=100
                    ),

                "priority_category": "Priority"

            },

            hide_index=True,

            width="stretch"
        )

    st.info(
    "Review prioritized cases and approve suitable agent recommendations."
)

def view_cases_tab(user_id):

    cases = get_cases(user_id)

    if cases.empty:

        st.info("No recovery cases found.")

        return

    # Search and filters

    col1, col2 = st.columns([2, 1])

    with col1:

        search = st.text_input(
            "Search Cases",
            placeholder="Enter case ID, loan ID or customer name"
        )

    with col2:

        priority = st.selectbox(
            "Priority",
            ["All", "High", "Medium", "Low"]
        )

    col3, col4, col5 = st.columns(3)

    with col3:

        region = st.selectbox(
            "Region",
            ["All"] + sorted(
                cases["region"].dropna().unique().tolist()
            )
        )

    with col4:

        status = st.selectbox(
            "Case Status",
            [
                "All",
                "Pending",
                "Assigned",
                "In Progress",
                "On Hold",
                "Closed"
            ]
        )

    with col5:

        complexity = st.selectbox(
            "Complexity",
            ["All", "Simple", "Moderate", "Complex"]
        )

    # Apply filters

    filtered = cases.copy()

    if search.strip():

        search = search.strip()

        mask = (

            filtered["case_id"].astype(str).str.contains(
                search, case=False, regex=False, na=False
            )

            | filtered["loan_id"].astype(str).str.contains(
                search, case=False, regex=False, na=False
            )

            | filtered["customer_name"].fillna("").str.contains(
                search, case=False, regex=False, na=False
            )

        )

        filtered = filtered[mask]

    if priority != "All":

        filtered = filtered[
            filtered["priority_category"] == priority
        ]

    if region != "All":

        filtered = filtered[
            filtered["region"] == region
        ]

    if status != "All":

        filtered = filtered[
            filtered["case_status"] == status
        ]

    if complexity != "All":

        filtered = filtered[
            filtered["complexity"] == complexity
        ]

    filtered = filtered.sort_values(
        "priority_score",
        ascending=False
    )

    st.caption(
        f"Showing {len(filtered)} of {len(cases)} cases"
    )

    if filtered.empty:

        st.warning("No cases match the selected filters.")

        return

    display_cases = filtered[[
        "case_id",
        "customer_name",
        "region",
        "complexity",
        "outstanding_balance",
        "days_since_last_contact",
        "priority_score",
        "priority_category",
        "case_status"
    ]].copy()

    display_cases["customer_name"] = (
        display_cases["customer_name"]
        .fillna("Not provided")
        .replace("", "Not provided")
    )

    st.dataframe(

        display_cases,

        column_config={

            "case_id": "Case ID",

            "customer_name": "Customer",

            "region": "Region",

            "complexity": "Complexity",

            "outstanding_balance":
                st.column_config.NumberColumn(
                    "Outstanding Balance",
                    format="%.2f"
                ),

            "days_since_last_contact": "Contact Gap (Days)",

            "priority_score":
                st.column_config.ProgressColumn(
                    "Priority Score",
                    min_value=0,
                    max_value=100,
                    format="%.2f"
                ),

            "priority_category": "Priority",

            "case_status": "Status"

        },

        hide_index=True,

        width="stretch",

        height=450

    )

    st.download_button(
        "Download Filtered Cases",
        data=filtered.to_csv(index=False).encode("utf-8"),
        file_name="recovery_cases.csv",
        mime="text/csv"
    )

def model_input_fields(prefix, existing=None):

    if existing is None:

        existing = {}

    _, _, metadata = load_model_artifacts()

    feature_names = metadata["original_features"]

    groups = {

        "Loan Information": {

            "AppliedAmount": "Applied Amount",
            "Amount": "Approved Loan Amount",
            "Interest": "Interest Rate (%)",
            "LoanDuration": "Loan Duration (Months)",
            "MonthlyPayment": "Monthly Payment"

        },

        "Customer Profile": {

            "Age": "Age",
            "Education": "Education Code",
            "EmploymentStatus": "Employment Status Code",
            "EmploymentDurationCurrentEmployer":
                "Employment Duration",
            "OccupationArea": "Occupation Area Code",
            "HomeOwnershipType": "Home Ownership Code"

        },

        "Financial Information": {

            "IncomeFromPrincipalEmployer": "Principal Employer Income",
            "IncomeFromPension": "Pension Income",
            "IncomeOther": "Other Income",
            "IncomeTotal": "Total Income",
            "ExistingLiabilities": "Existing Liabilities",
            "LiabilitiesTotal": "Total Liabilities",
            "RefinanceLiabilities": "Refinance Liabilities",
            "DebtToIncome": "Debt-to-Income Ratio",
            "FreeCash": "Free Cash"

        },

        "Previous Loan History": {

            "NoOfPreviousLoansBeforeLoan": "Previous Loan Count",
            "AmountOfPreviousLoansBeforeLoan":
                "Previous Loan Amount",
            "PreviousRepaymentsBeforeLoan":
                "Previous Repayments",
            "PreviousEarlyRepaymentsCountBeforeLoan":
                "Previous Early Repayment Count"

        }

    }

    categorical_features = {

        "Education",
        "EmploymentStatus",
        "EmploymentDurationCurrentEmployer",
        "OccupationArea",
        "HomeOwnershipType"

    }

    features = {}

    for group_name, fields in groups.items():

        with st.expander(group_name):

            columns = st.columns(2)

            for index, (feature, label) in enumerate(
                fields.items()
            ):

                value = existing.get(feature)

                if pd.isna(value):

                    value = None

                with columns[index % 2]:

                    if feature in categorical_features:

                        entered = st.text_input(
                            label,
                            value="" if value is None else str(value),
                            key=f"{prefix}_{feature}",
                            placeholder="Enter dataset category"
                        )

                        features[feature] = (
                            entered.strip()
                            if entered.strip()
                            else None
                        )

                    else:

                        features[feature] = st.number_input(
                            label,
                            value=(
                                None if value is None
                                else float(value)
                            ),
                            step=1.0,
                            key=f"{prefix}_{feature}",
                            placeholder="Enter value"
                        )

    if set(features) != set(feature_names):

        raise ValueError(
            "Model input fields do not match trained features."
        )

    return features

def add_case_tab(user_id):

    st.subheader("Register New Recovery Case")

    st.caption(
        "Enter operational details and historical loan information."
    )

    with st.form("add_recovery_case"):

        st.markdown("#### Case Details")

        col1, col2 = st.columns(2)

        with col1:

            loan_id = st.text_input("Loan ID *")

            customer_name = st.text_input("Customer Name")

            region = st.text_input(
                "Region *",
                placeholder="e.g. Pune"
            )

        with col2:

            complexity = st.selectbox(
                "Complexity",
                ["Simple", "Moderate", "Complex"]
            )

            outstanding_balance = st.number_input(
                "Outstanding Balance *",
                min_value=0.0,
                value=None,
                step=100.0
            )

            contact_days = st.number_input(
                "Days Since Last Contact",
                min_value=0,
                value=0,
                step=1
            )

        st.divider()

        st.markdown("#### Historical Loan Information")

        st.caption(
            "Use values and category codes consistent with "
            "the model's training dataset. "
            "Leave unknown information blank."
        )

        features = model_input_fields("new_case")

        submitted = st.form_submit_button(
            "Register and Analyze Case",
            type="primary",
            width="stretch"
        )

    if submitted:

        if not loan_id.strip() or not region.strip():

            st.warning(
                "Loan ID and region are required."
            )

            return

        if outstanding_balance is None:

            st.warning(
                "Please enter the outstanding balance."
            )

            return

        if all(
            value is None for value in features.values()
        ):

            st.warning(
                "Please provide historical loan information."
            )

            return

        try:

            with st.spinner("Analyzing recovery case..."):

                case_id = add_case(
                    user_id=user_id,
                    loan_id=loan_id,
                    customer_name=customer_name,
                    region=region,
                    complexity=complexity,
                    outstanding_balance=outstanding_balance,
                    days_since_last_contact=contact_days,
                    model_features=features
                )

                case = get_case_by_id(
                    user_id,
                    case_id
                )

            st.success(
                f"Case {case_id} registered successfully."
            )

            c1, c2, c3 = st.columns(3)

            c1.metric(
                "Model Score",
                f"{case['model_score']:.4f}"
            )

            c2.metric(
                "Priority Score",
                f"{case['priority_score']:.2f}"
            )

            c3.metric(
                "Priority Category",
                case["priority_category"]
            )

            st.caption(
                "The case is now pending agent assignment."
            )

        except (ValueError, PermissionError) as error:

            st.error(str(error))

        except Exception:

            st.error(
                "Unable to register the case. "
                "Please check the input details."
            )

def edit_case_tab(user_id):

    cases = get_cases(user_id)

    editable_cases = cases[
        cases["case_status"] != "Closed"
    ]

    if editable_cases.empty:

        st.info("No editable recovery cases available.")

        return

    case_ids = editable_cases["case_id"].tolist()

    selected_id = st.selectbox(
        "Select Recovery Case",
        case_ids,
        key="edit_case_selection"
    )

    case = get_case_by_id(
        user_id,
        selected_id
    )

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Current Priority",
        f"{case['priority_score']:.2f}"
    )

    c2.metric(
        "Priority Category",
        case["priority_category"]
    )

    c3.metric(
        "Case Status",
        case["case_status"]
    )

    st.markdown("#### Update Operational Details")

    with st.form(f"edit_case_{selected_id}"):

        col1, col2 = st.columns(2)

        with col1:

            st.text_input(
                "Loan ID",
                value=case["loan_id"],
                disabled=True
            )

            customer_name = st.text_input(
                "Customer Name",
                value=case["customer_name"] or ""
            )

            region = st.text_input(
                "Region",
                value=case["region"]
            )

        with col2:

            complexity_options = [
                "Simple",
                "Moderate",
                "Complex"
            ]

            complexity = st.selectbox(
                "Complexity",
                complexity_options,
                index=complexity_options.index(
                    case["complexity"]
                )
            )

            outstanding_balance = st.number_input(
                "Outstanding Balance",
                min_value=0.0,
                value=float(case["outstanding_balance"]),
                step=100.0
            )

            contact_days = st.number_input(
                "Days Since Last Contact",
                min_value=0,
                value=int(case["days_since_last_contact"]),
                step=1
            )

        submitted = st.form_submit_button(
            "Save Changes",
            type="primary"
        )

    if submitted:

        try:

            update_case(
                user_id=user_id,
                case_id=selected_id,
                customer_name=customer_name,
                region=region,
                complexity=complexity,
                outstanding_balance=outstanding_balance,
                days_since_last_contact=contact_days
            )

            updated = get_case_by_id(
                user_id,
                selected_id
            )

            st.success(
                "Case updated successfully. "
                f"New priority: {updated['priority_score']:.2f}"
            )

        except (ValueError, PermissionError) as error:

            st.error(str(error))

        except Exception:

            st.error("Unable to update the case.")

    st.divider()

    st.markdown("#### Correct Historical Loan Information")

    st.caption(
        "Only modify these values if the original "
        "historical information was incorrect."
    )

    with st.form(f"edit_features_{selected_id}"):

        features = model_input_fields(
            prefix=f"edit_{selected_id}",
            existing=case["model_features"]
        )

        confirmed = st.checkbox(
            "I confirm that the corrected information is accurate."
        )

        submitted_features = st.form_submit_button(
            "Update and Reanalyze",
            type="primary"
        )

    if submitted_features:

        if not confirmed:

            st.warning(
                "Please confirm the corrected information."
            )

        else:

            try:

                with st.spinner("Reanalyzing case..."):

                    update_case_model_features(
                        user_id=user_id,
                        case_id=selected_id,
                        model_features=features
                    )

                updated = get_case_by_id(
                    user_id,
                    selected_id
                )

                st.success(
                    "Model inputs updated successfully. "
                    f"New priority: {updated['priority_score']:.2f}"
                )

            except (ValueError, PermissionError) as error:

                st.error(str(error))

            except Exception:

                st.error("Unable to reanalyze the case.")

def recovery_cases_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Recovery Cases")

    st.caption(
        "Manage recovery cases and their priority information."
    )

    tab1, tab2, tab3 = st.tabs([
        "View Cases",
        "Add New Case",
        "Edit Case"
    ])

    with tab1:

        view_cases_tab(user_id)

    with tab2:

        add_case_tab(user_id)

    with tab3:

        edit_case_tab(user_id)

def display_case_overview(case):

    st.subheader("Case Overview")

    col1, col2, col3 = st.columns(3)

    with col1:

        st.markdown("**Case ID**")
        st.write(case["case_id"])

        st.markdown("**Customer**")
        st.write(
            case["customer_name"] or "Not provided"
        )

    with col2:

        st.markdown("**Region**")
        st.write(case["region"])

        st.markdown("**Complexity**")
        st.write(case["complexity"])

    with col3:

        st.markdown("**Outstanding Balance**")
        st.write(
            f"{case['outstanding_balance']:,.2f}"
        )

        st.markdown("**Case Status**")
        st.write(case["case_status"])

    st.divider()

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Recovery Model Score",
        f"{case['model_score']:.4f}"
    )

    col2.metric(
        "Model Ranking Score",
        f"{case['model_rank_score']:.2f}"
    )

    col3.metric(
        "Priority Score",
        f"{case['priority_score']:.2f}"
    )

    col4.metric(
        "Priority Category",
        case["priority_category"]
    )

    st.caption(
        "The recovery model score is an uncalibrated "
        "model output, not a guaranteed recovery probability."
    )

def display_priority_breakdown(case_id):

    st.subheader("Priority Breakdown")

    st.caption(
        "Understand how the final priority score "
        "is calculated."
    )

    result = calculate_database_case_priority(case_id)

    breakdown = result["breakdown"].copy()

    st.dataframe(

        breakdown,

        column_config={

            "Component": "Priority Component",

            "ComponentScore":
                st.column_config.NumberColumn(
                    "Component Score",
                    format="%.2f"
                ),

            "WeightPercentage":
                st.column_config.NumberColumn(
                    "Weight (%)",
                    format="%.2f"
                ),

            "Contribution":
                st.column_config.ProgressColumn(
                    "Contribution",
                    min_value=0,
                    max_value=100,
                    format="%.2f"
                )

        },

        hide_index=True,

        width="stretch"

    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Model Contribution",
        f"{result['model_contribution']:.2f}"
    )

    col2.metric(
        "Balance Contribution",
        f"{result['balance_contribution']:.2f}"
    )

    col3.metric(
        "Urgency Contribution",
        f"{result['urgency_contribution']:.2f}"
    )

    st.markdown(
        f"**Final Priority Score:** "
        f"{result['priority_score']:.2f} / 100"
    )

    st.info(result["summary"])

def display_shap_analysis(case_id):

    st.subheader("Recovery Score Explanation")

    st.caption(
        "Identify the historical loan features "
        "that influenced the XGBoost model score."
    )

    with st.spinner("Generating model explanation..."):

        result = explain_database_case(case_id)

    explanation = result["explanation"]

    # Display SHAP chart

    figure = create_shap_chart(
        explanation,
        top_n=10
    )

    st.plotly_chart(
        figure,
        width="stretch",
        config={
            "displayModeBar": False
        }
    )

    st.caption(
        "Positive SHAP values increase the model score. "
        "Negative SHAP values decrease the model score."
    )

    st.divider()

    st.subheader("Key Influencing Factors")

    positive = explanation[
        explanation["SHAPValue"] > 0
    ].sort_values(
        "SHAPValue",
        ascending=False
    ).head(5)

    negative = explanation[
        explanation["SHAPValue"] < 0
    ].sort_values(
        "SHAPValue",
        ascending=True
    ).head(5)

    col1, col2 = st.columns(2)

    with col1:

        st.markdown("#### Factors Increasing Score")

        if positive.empty:

            st.info("No positive contributions found.")

        else:

            st.dataframe(

                positive[[
                    "Feature",
                    "FeatureValue",
                    "SHAPValue"
                ]].assign(
                    FeatureValue=lambda df:
                        df["FeatureValue"].astype(str)
                ),

                column_config={

                    "Feature": "Feature",

                    "FeatureValue": "Value",

                    "SHAPValue":
                        st.column_config.NumberColumn(
                            "Contribution",
                            format="%.4f"
                        )

                },

                hide_index=True,

                width="stretch"

            )

    with col2:

        st.markdown("#### Factors Decreasing Score")

        if negative.empty:

            st.info("No negative contributions found.")

        else:

            st.dataframe(

                negative[[
                    "Feature",
                    "FeatureValue",
                    "SHAPValue"
                ]].assign(
                    FeatureValue=lambda df:
                        df["FeatureValue"].astype(str)
                ),

                column_config={

                    "Feature": "Feature",

                    "FeatureValue": "Value",

                    "SHAPValue":
                        st.column_config.NumberColumn(
                            "Contribution",
                            format="%.4f"
                        )

                },

                hide_index=True,

                width="stretch"

            )

    with st.expander("View Complete Feature Explanation"):

        details = explanation[[
            "Feature",
            "FeatureValue",
            "SHAPValue",
            "Direction"
        ]].copy()

        details["FeatureValue"] = (
            details["FeatureValue"].astype(str)
        )

        st.dataframe(

            details,

            column_config={

                "Feature": "Feature",

                "FeatureValue": "Value",

                "SHAPValue":
                    st.column_config.NumberColumn(
                        "SHAP Contribution",
                        format="%.4f"
                    ),

                "Direction": "Influence"

            },

            hide_index=True,

            width="stretch"

        )

    st.caption(
        "SHAP explains the model's behavior. "
        "These contributions do not establish "
        "cause-and-effect relationships."
    )

def case_analysis_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Case Analysis")

    st.caption(
        "Explore recovery scores, priority calculations "
        "and model explanations."
    )

    cases = get_cases(user_id)

    if cases.empty:

        st.info("No recovery cases available for analysis.")

        return

    selected_id = st.selectbox(

        "Select Recovery Case",

        cases["case_id"].tolist(),

        key="analysis_case_selection"

    )

    try:

        case = get_case_by_id(
            user_id,
            selected_id
        )

        display_case_overview(case)

        tab1, tab2 = st.tabs([

            "Priority Breakdown",

            "AI Explanation"

        ])

        with tab1:

            if case["case_status"] == "Closed":

                st.info(
                    "This case is closed. Its stored priority "
                    "has been preserved."
                )

            else:

                display_priority_breakdown(selected_id)

        with tab2:

            st.caption(
                "Generate a case-specific explanation "
                "of the recovery model score."
            )

            if st.button(
                "Generate AI Explanation",
                type="primary",
                key=f"explain_{selected_id}"
            ):

                st.session_state[
                    "explained_case_id"
                ] = selected_id

            if st.session_state.get(
                "explained_case_id"
            ) == selected_id:

                display_shap_analysis(selected_id)

    except (ValueError, PermissionError) as error:

        st.error(str(error))

    except Exception as error:

        print("Case analysis error:", error)

        st.error(
            "Unable to analyze the selected case. "
            "Please check the case information."
        )

def view_agents_tab(user_id):

    agents = get_agents(user_id)

    if agents.empty:
        st.info("No recovery agents registered.")
        return

    active_agents = agents[
        agents["is_active"] == 1
    ]

    available_agents = active_agents[
        active_agents["availability"] == 1
    ]

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Total Agents",
        len(agents)
    )

    col2.metric(
        "Active Agents",
        len(active_agents)
    )

    col3.metric(
        "Available Agents",
        len(available_agents)
    )

    col4.metric(
        "Available Capacity",
        int(available_agents["available_capacity"].sum())
    )

    st.divider()

    # Search and filters

    col1, col2 = st.columns([2, 1])

    with col1:

        search = st.text_input(
            "Search Agents",
            placeholder="Enter agent ID or name",
            key="agent_search"
        )

    with col2:

        region = st.selectbox(
            "Region",
            ["All"] + sorted(
                agents["region"].unique().tolist()
            ),
            key="agent_region_filter"
        )

    col1, col2, col3 = st.columns(3)

    with col1:

        expertise = st.selectbox(
            "Expertise",
            [
                "All",
                "Junior",
                "Intermediate",
                "Senior"
            ],
            key="agent_expertise_filter"
        )

    with col2:

        availability = st.selectbox(
            "Availability",
            [
                "All",
                "Available",
                "Unavailable"
            ],
            key="agent_availability_filter"
        )

    with col3:

        status = st.selectbox(
            "Account Status",
            [
                "All",
                "Active",
                "Inactive"
            ],
            key="agent_status_filter"
        )

    filtered = agents.copy()

    # Apply search

    if search.strip():

        search = search.strip()

        filtered = filtered[

            filtered["agent_id"].str.contains(
                search,
                case=False,
                regex=False,
                na=False
            )

            |

            filtered["agent_name"].str.contains(
                search,
                case=False,
                regex=False,
                na=False
            )

        ]

    # Apply filters

    if region != "All":

        filtered = filtered[
            filtered["region"] == region
        ]

    if expertise != "All":

        filtered = filtered[
            filtered["expertise_level"] == expertise
        ]

    if availability == "Available":

        filtered = filtered[
            (filtered["availability"] == 1)
            &
            (filtered["is_active"] == 1)
        ]

    elif availability == "Unavailable":

        filtered = filtered[
            (filtered["availability"] == 0)
            |
            (filtered["is_active"] == 0)
        ]

    if status == "Active":

        filtered = filtered[
            filtered["is_active"] == 1
        ]

    elif status == "Inactive":

        filtered = filtered[
            filtered["is_active"] == 0
        ]

    st.caption(
        f"Showing {len(filtered)} of {len(agents)} agents"
    )

    display = filtered.copy()

    display["availability"] = (
        (
            (display["availability"] == 1)
            &
            (display["is_active"] == 1)
        ).map({
            True: "Available",
            False: "Unavailable"
        })
    )

    display["is_active"] = (
        display["is_active"].map({
            1: "Active",
            0: "Inactive"
        })
    )

    st.dataframe(

        display[[
            "agent_id",
            "agent_name",
            "region",
            "experience_years",
            "expertise_level",
            "current_workload",
            "max_capacity",
            "available_capacity",
            "utilization_percentage",
            "availability",
            "is_active"
        ]],

        column_config={

            "agent_id": "Agent ID",

            "agent_name": "Agent Name",

            "region": "Region",

            "experience_years": "Experience (Years)",

            "expertise_level": "Expertise",

            "current_workload": "Workload",

            "max_capacity": "Capacity",

            "available_capacity": "Free Slots",

            "utilization_percentage":
                st.column_config.ProgressColumn(
                    "Utilization",
                    min_value=0,
                    max_value=100,
                    format="%.1f%%"
                ),

            "availability": "Availability",

            "is_active": "Status"

        },

        hide_index=True,

        width="stretch"

    )

    st.download_button(

        "Download Agent List",

        data=display.to_csv(index=False),

        file_name="recovery_agents.csv",

        mime="text/csv",

        key="download_agents"

    )

def add_agent_tab(user_id):

    st.subheader("Register New Recovery Agent")

    st.caption(
        "Enter agent details, experience and "
        "assignment capacity."
    )

    with st.form(
        "add_agent_form",
        clear_on_submit=False
    ):

        col1, col2 = st.columns(2)

        with col1:

            agent_name = st.text_input(
                "Agent Name *",
                placeholder="Enter full name"
            )

            region = st.text_input(
                "Region *",
                placeholder="e.g. Nashik"
            )

            experience = st.number_input(
                "Experience (Years)",
                min_value=0,
                value=0,
                step=1
            )

        with col2:

            max_capacity = st.number_input(
                "Maximum Case Capacity",
                min_value=1,
                value=15,
                step=1
            )

            existing_workload = st.number_input(
                "Existing Workload",
                min_value=0,
                value=0,
                step=1
            )

            availability = st.checkbox(
                "Available for new assignments",
                value=True
            )

        st.caption(
            "Existing workload represents cases already "
            "handled outside this portal. Expertise is "
            "automatically determined from experience."
        )

        submitted = st.form_submit_button(

            "Register Agent",

            type="primary",

            width="stretch"

        )

    if submitted:

        try:

            agent_id = add_agent(

                user_id=user_id,

                agent_name=agent_name,

                region=region,

                experience_years=experience,

                max_capacity=max_capacity,

                existing_workload=existing_workload,

                availability=availability

            )

            st.session_state["agent_message"] = (
                f"Agent registered successfully. "
                f"Agent ID: {agent_id}"
            )

            st.rerun()

        except (ValueError, PermissionError) as error:

            st.error(str(error))

        except Exception as error:

            print("Agent registration error:", error)

            st.error(
                "Unable to register the agent."
            )

def manage_agents_tab(user_id):

    agents = get_agents(user_id)

    if agents.empty:

        st.info("No agents available to manage.")

        return

    agent_labels = {

        row["agent_id"]:
            f"{row['agent_id']} - {row['agent_name']}"

        for _, row in agents.iterrows()

    }

    selected_id = st.selectbox(

        "Select Recovery Agent",

        agents["agent_id"].tolist(),

        format_func=lambda agent_id:
            agent_labels[agent_id],

        key="manage_agent_selection"

    )

    agent = get_agent_by_id(
        user_id,
        selected_id
    )

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Expertise",
        agent["expertise_level"]
    )

    col2.metric(
        "Current Workload",
        int(agent["current_workload"])
    )

    col3.metric(
        "Available Capacity",
        int(agent["available_capacity"])
    )

    col4.metric(
        "Utilization",
        f"{agent['utilization_percentage']:.1f}%"
    )

    st.subheader("Update Agent Details")

    with st.form(
        f"edit_agent_form_{selected_id}"
    ):

        col1, col2 = st.columns(2)

        with col1:

            agent_name = st.text_input(

                "Agent Name",

                value=agent["agent_name"],

                key=f"edit_agent_name_{selected_id}"

            )

            region = st.text_input(

                "Region",

                value=agent["region"],

                key=f"edit_agent_region_{selected_id}"

            )

            experience = st.number_input(

                "Experience (Years)",

                min_value=0,

                value=int(agent["experience_years"]),

                step=1,

                key=f"edit_agent_exp_{selected_id}"

            )

        with col2:

            max_capacity = st.number_input(

                "Maximum Case Capacity",

                min_value=1,

                value=int(agent["max_capacity"]),

                step=1,

                key=f"edit_agent_capacity_{selected_id}"

            )

            existing_workload = st.number_input(

                "Existing Workload",

                min_value=0,

                value=int(agent["existing_workload"]),

                step=1,

                key=f"edit_agent_workload_{selected_id}"

            )

            st.number_input(

                "Portal Assignments",

                value=int(agent["active_assignments"]),

                disabled=True,

                key=f"portal_assignments_{selected_id}"

            )

        st.caption(
            "Current workload includes existing workload "
            "and active assignments created in this portal."
        )

        submitted = st.form_submit_button(

            "Save Changes",

            type="primary"

        )

    if submitted:

        try:

            update_agent(

                user_id=user_id,

                agent_id=selected_id,

                agent_name=agent_name,

                region=region,

                experience_years=experience,

                max_capacity=max_capacity,

                existing_workload=existing_workload,

                availability=(
                    bool(agent["availability"])
                    and bool(agent["is_active"])
                )

            )

            st.session_state["agent_message"] = (
                "Agent details updated successfully."
            )

            st.rerun()

        except (ValueError, PermissionError) as error:

            st.error(str(error))

        except Exception as error:

            print("Agent update error:", error)

            st.error("Unable to update agent details.")

    st.divider()

    st.subheader("Agent Availability and Status")

    col1, col2 = st.columns(2)

    with col1:

        with st.container(border=True):

            st.markdown("#### Assignment Availability")

            if not bool(agent["is_active"]):

                st.warning(
                    "Reactivate this agent before "
                    "changing availability."
                )

            elif bool(agent["availability"]):

                st.success("Available for assignments")

                if st.button(

                    "Mark Unavailable",

                    key=f"unavailable_{selected_id}",

                    width="stretch"

                ):

                    try:

                        set_agent_availability(

                            user_id,

                            selected_id,

                            False

                        )

                        st.session_state["agent_message"] = (
                            "Agent marked unavailable."
                        )

                        st.rerun()

                    except (ValueError, PermissionError) as error:

                        st.error(str(error))

            else:

                st.warning("Unavailable for assignments")

                if st.button(

                    "Mark Available",

                    key=f"available_{selected_id}",

                    type="primary",

                    width="stretch"

                ):

                    try:

                        set_agent_availability(

                            user_id,

                            selected_id,

                            True

                        )

                        st.session_state["agent_message"] = (
                            "Agent marked available."
                        )

                        st.rerun()

                    except (ValueError, PermissionError) as error:

                        st.error(str(error))

            st.caption(
                "Changing availability does not remove "
                "existing assignments."
            )

    with col2:

        with st.container(border=True):

            st.markdown("#### Agent Status")

            if bool(agent["is_active"]):

                st.success("Active Agent")

                confirmed = st.checkbox(

                    "Confirm agent deactivation",

                    key=f"confirm_deactivate_{selected_id}"

                )

                if st.button(

                    "Deactivate Agent",

                    disabled=(
                        not confirmed
                        or int(agent["active_assignments"]) > 0
                    ),

                    key=f"deactivate_{selected_id}",

                    width="stretch"

                ):

                    try:

                        set_agent_active_status(

                            user_id,

                            selected_id,

                            False

                        )

                        st.session_state["agent_message"] = (
                            "Agent deactivated successfully."
                        )

                        st.rerun()

                    except (ValueError, PermissionError) as error:

                        st.error(str(error))

                if int(agent["active_assignments"]) > 0:

                    st.warning(
                        "This agent has active assignments "
                        "and cannot be deactivated."
                    )

            else:

                st.warning("Inactive Agent")

                if st.button(

                    "Reactivate Agent",

                    key=f"reactivate_{selected_id}",

                    type="primary",

                    width="stretch"

                ):

                    try:

                        set_agent_active_status(

                            user_id,

                            selected_id,

                            True

                        )

                        st.session_state["agent_message"] = (
                            "Agent reactivated. "
                            "Set availability to accept "
                            "new assignments."
                        )

                        st.rerun()

                    except (ValueError, PermissionError) as error:

                        st.error(str(error))

            st.caption(
                "Deactivation preserves the agent's "
                "historical records."
            )

def agent_management_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Agent Management")

    st.caption(
        "Manage recovery agents, assignment capacity "
        "and operational availability."
    )

    if "agent_message" in st.session_state:

        st.success(
            st.session_state.pop("agent_message")
        )

    tab1, tab2, tab3 = st.tabs([

        "View Agents",

        "Add New Agent",

        "Manage Agents"

    ])

    with tab1:

        view_agents_tab(user_id)

    with tab2:

        add_agent_tab(user_id)

    with tab3:

        manage_agents_tab(user_id)

def generate_recommendations_tab(user_id):

    st.subheader("Generate Assignment Recommendations")

    st.caption(
        "Find suitable recovery agents based on case priority, "
        "region, expertise and available capacity."
    )

    cases = get_cases(user_id)
    agents = get_agents(user_id)

    pending_cases = cases[
        cases["case_status"] == "Pending"
    ]

    available_agents = agents[
        (agents["is_active"] == 1)
        &
        (agents["availability"] == 1)
        &
        (agents["available_capacity"] > 0)
    ]

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Pending Cases",
        len(pending_cases)
    )

    col2.metric(
        "Eligible Available Agents",
        len(available_agents)
    )

    col3.metric(
        "Available Capacity",
        int(available_agents["available_capacity"].sum())
    )

    st.divider()

    with st.container(border=True):

        st.markdown("#### Assignment Criteria")

        st.write("• Case priority score")
        st.write("• Matching case and agent region")
        st.write("• Agent expertise and case complexity")
        st.write("• Available assignment capacity")
        st.write("• Workload distribution")

        st.caption(
            "Complex recovery cases require senior agents."
        )

    st.warning(
        "Generating a new recommendation run will expire "
        "previous unreviewed recommendations. "
        "Approved assignments will remain unchanged."
    )

    if st.button(

        "Generate Recommendations",

        type="primary",

        width="stretch",

        disabled=(
            pending_cases.empty
            or available_agents.empty
        )

    ):

        try:

            with st.spinner(
                "Finding suitable case-agent combinations..."
            ):

                result = generate_and_save_recommendations(
                    user_id
                )

            st.session_state["optimization_result"] = result

            st.session_state["recommendation_message"] = (
                "Recommendations generated successfully."
            )

            st.rerun()

        except (ValueError, PermissionError) as error:

            st.error(str(error))

        except Exception as error:

            print("Recommendation generation error:", error)

            st.error(
                "Unable to generate recommendations."
            )

    if "optimization_result" not in st.session_state:

        return

    result = st.session_state["optimization_result"]

    recommendations = result["recommendations"]
    unassigned = result["unassigned_cases"]
    workload = result["workload_summary"]

    st.divider()

    st.subheader("Optimization Results")

    st.caption(
        f"Run ID: {result['run_id']}"
    )

    st.caption(
        "Results shown below are a snapshot of the "
        "last optimization run in this session."
    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Cases Considered",
        len(result["cases"])
    )

    col2.metric(
        "Recommended Cases",
        len(recommendations)
    )

    col3.metric(
        "Unassigned Cases",
        len(unassigned)
    )

    st.subheader("Recommended Assignments")

    if recommendations.empty:

        st.info("No suitable assignments were found.")

    else:

        st.dataframe(

            recommendations[[
                "CaseID",
                "AgentID",
                "Region",
                "Complexity",
                "PriorityScore",
                "ExpertiseLevel",
                "CompatibilityScore"
            ]],

            column_config={

                "CaseID": "Case ID",

                "AgentID": "Agent ID",

                "PriorityScore":
                    st.column_config.ProgressColumn(
                        "Priority Score",
                        min_value=0,
                        max_value=100,
                        format="%.2f"
                    ),

                "ExpertiseLevel": "Expertise",

                "CompatibilityScore":
                    st.column_config.ProgressColumn(
                        "Compatibility",
                        min_value=0,
                        max_value=100,
                        format="%d"
                    )

            },

            hide_index=True,

            width="stretch"

        )

    st.subheader("Proposed Agent Workload")

    st.dataframe(

        workload[[
            "AgentID",
            "AgentName",
            "CurrentWorkload",
            "RecommendedNewCases",
            "ProposedWorkload",
            "MaxCapacity",
            "RemainingCapacity",
            "UtilizationPercentage"
        ]],

        column_config={

            "AgentID": "Agent ID",

            "AgentName": "Agent",

            "CurrentWorkload": "Current Workload",

            "RecommendedNewCases": "Recommended Cases",

            "ProposedWorkload": "Proposed Workload",

            "MaxCapacity": "Capacity",

            "RemainingCapacity": "Remaining Slots",

            "UtilizationPercentage":
                st.column_config.ProgressColumn(
                    "Proposed Utilization",
                    min_value=0,
                    max_value=100,
                    format="%.1f%%"
                )

        },

        hide_index=True,

        width="stretch"

    )

    st.subheader("Unassigned Cases")

    if unassigned.empty:

        st.success(
            "All considered cases received "
            "a suitable recommendation."
        )

    else:

        st.dataframe(

            unassigned[[
                "CaseID",
                "Region",
                "Complexity",
                "PriorityScore",
                "UnassignedReason"
            ]],

            column_config={

                "CaseID": "Case ID",

                "PriorityScore": "Priority Score",

                "UnassignedReason": "Reason"

            },

            hide_index=True,

            width="stretch"

        )

    with st.expander("View Optimization Details"):

        st.dataframe(

            result["optimization_results"],

            hide_index=True,

            width="stretch"

        )

    st.info(
        "Open Review Recommendations to review "
        "and approve suitable assignments."
    )

def review_recommendations_tab(user_id):

    st.subheader("Review Recommendations")

    st.caption(
        "Review suggested case-agent combinations "
        "before confirming assignments."
    )

    recommendations = get_recommendations(

        user_id,

        status="Recommended"

    )

    st.metric(
        "Awaiting Review",
        len(recommendations)
    )

    if recommendations.empty:

        st.info(
            "No recommendations awaiting review. "
            "Generate a new recommendation run."
        )

        return

    st.dataframe(

        recommendations[[
            "case_id",
            "region",
            "complexity",
            "agent_name",
            "expertise_level",
            "priority_score",
            "compatibility_score"
        ]],

        column_config={

            "case_id": "Case ID",

            "region": "Region",

            "complexity": "Complexity",

            "agent_name": "Recommended Agent",

            "expertise_level": "Expertise",

            "priority_score":
                st.column_config.ProgressColumn(
                    "Priority Score",
                    min_value=0,
                    max_value=100,
                    format="%.2f"
                ),

            "compatibility_score":
                st.column_config.ProgressColumn(
                    "Compatibility",
                    min_value=0,
                    max_value=100,
                    format="%d"
                )

        },

        hide_index=True,

        width="stretch",

        height=350

    )

    st.divider()

    st.subheader("Review Individual Recommendation")

    labels = {

        int(row["recommendation_id"]):

            f"{row['case_id']} - {row['agent_name']} "
            f"(Priority: {row['priority_score']:.2f})"

        for _, row in recommendations.iterrows()

    }

    selected_id = st.selectbox(

        "Select Recommendation",

        list(labels.keys()),

        format_func=lambda recommendation_id:
            labels[recommendation_id],

        key="review_recommendation_selection"

    )

    selected = recommendations[

        recommendations["recommendation_id"] == selected_id

    ].iloc[0]

    case = get_case_by_id(

        user_id,

        selected["case_id"]

    )

    agent = get_agent_by_id(

        user_id,

        selected["agent_id"]

    )

    col1, col2 = st.columns(2)

    with col1:

        with st.container(border=True):

            st.markdown("#### Recovery Case")

            st.write("**Case ID:**", case["case_id"])

            st.write("**Region:**", case["region"])

            st.write("**Complexity:**", case["complexity"])

            st.write(
                "**Outstanding Balance:**",
                f"{case['outstanding_balance']:,.2f}"
            )

            st.write(
                "**Priority Score:**",
                f"{case['priority_score']:.2f}"
            )

            st.write(
                "**Priority Category:**",
                case["priority_category"]
            )

    with col2:

        with st.container(border=True):

            st.markdown("#### Recommended Agent")

            st.write(
                "**Agent:**",
                agent["agent_name"]
            )

            st.write(
                "**Region:**",
                agent["region"]
            )

            st.write(
                "**Expertise:**",
                agent["expertise_level"]
            )

            st.write(
                "**Experience:**",
                f"{agent['experience_years']} years"
            )

            st.write(
                "**Current Workload:**",
                f"{agent['current_workload']} / "
                f"{agent['max_capacity']}"
            )

            st.write(
                "**Available Capacity:**",
                int(agent["available_capacity"])
            )

    st.subheader("Recommendation Explanation")

    case_input = {

        "CaseID": case["case_id"],

        "Region": case["region"],

        "Complexity": case["complexity"],

        "PriorityScore": case["priority_score"]

    }

    agent_input = {

        "AgentID": agent["agent_id"],

        "AgentName": agent["agent_name"],

        "Region": agent["region"],

        "ExpertiseLevel": agent["expertise_level"],

        "Availability": (
            bool(agent["availability"])
            and bool(agent["is_active"])
        ),

        "AvailableCapacity": int(
            agent["available_capacity"]
        )

    }

    try:

        explanation = generate_assignment_explanation(

            case_input,

            agent_input

        )

        st.info(explanation)

    except ValueError:

        st.warning(
            "This agent may no longer satisfy "
            "the current assignment requirements."
        )

    st.metric(

        "Compatibility Score",

        f"{selected['compatibility_score']} / 100"

    )

    st.divider()

    # Only managers can approve or reject

    if st.session_state["user"]["role"] != "Manager":

        st.info(
            "You have view-only access to recommendation review."
        )

        return

    st.subheader("Review Decision")

    col1, col2 = st.columns(2)

    with col1:

        with st.container(border=True):

            st.markdown("#### Approve Recommendation")

            st.caption(
                "Confirm the assignment and update "
                "the agent's workload."
            )

            confirmed = st.checkbox(

                "Confirm this assignment",

                key=f"confirm_rec_{selected_id}"

            )

            if st.button(

                "Approve Assignment",

                type="primary",

                disabled=not confirmed,

                key=f"approve_rec_{selected_id}",

                width="stretch"

            ):

                try:

                    assignment_id = approve_recommendation(

                        user_id,

                        selected_id

                    )

                    st.session_state[
                        "recommendation_message"
                    ] = (
                        "Assignment approved successfully. "
                        f"Assignment ID: {assignment_id}"
                    )

                    st.rerun()

                except (ValueError, PermissionError) as error:

                    st.error(str(error))

                except Exception as error:

                    print("Approval error:", error)

                    st.error(
                        "Unable to approve the recommendation."
                    )

    with col2:

        with st.container(border=True):

            st.markdown("#### Reject Recommendation")

            reason = st.text_area(

                "Reason for rejection",

                placeholder="Enter the reason",

                max_chars=500,

                key=f"reject_reason_{selected_id}"

            )

            if st.button(

                "Reject Recommendation",

                disabled=len(reason.strip()) < 3,

                key=f"reject_rec_{selected_id}",

                width="stretch"

            ):

                try:

                    reject_recommendation(

                        user_id,

                        selected_id,

                        reason

                    )

                    st.session_state[
                        "recommendation_message"
                    ] = (
                        "Recommendation rejected successfully."
                    )

                    st.rerun()

                except (ValueError, PermissionError) as error:

                    st.error(str(error))

                except Exception as error:

                    print("Rejection error:", error)

                    st.error(
                        "Unable to reject the recommendation."
                    )

def recommendation_history_tab(user_id):

    st.subheader("Recommendation History")

    st.caption(
        "Track previous recommendations and review decisions."
    )

    recommendations = get_recommendations(user_id)

    if recommendations.empty:

        st.info("No recommendation history available.")

        return

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(

        "Awaiting Review",

        int(
            (recommendations["status"] == "Recommended").sum()
        )

    )

    col2.metric(

        "Approved",

        int(
            (recommendations["status"] == "Approved").sum()
        )

    )

    col3.metric(

        "Rejected",

        int(
            (recommendations["status"] == "Rejected").sum()
        )

    )

    col4.metric(

        "Expired",

        int(
            (recommendations["status"] == "Expired").sum()
        )

    )

    st.divider()

    col1, col2 = st.columns(2)

    with col1:

        status = st.selectbox(

            "Recommendation Status",

            [
                "All",
                "Recommended",
                "Approved",
                "Rejected",
                "Expired"
            ],

            key="recommendation_history_status"

        )

    with col2:

        run_id = st.selectbox(

            "Optimization Run",

            ["All"] + recommendations[
                "run_id"
            ].unique().tolist(),

            key="recommendation_history_run"

        )

    filtered = recommendations.copy()

    if status != "All":

        filtered = filtered[
            filtered["status"] == status
        ]

    if run_id != "All":

        filtered = filtered[
            filtered["run_id"] == run_id
        ]

    st.caption(
        f"Showing {len(filtered)} recommendation records"
    )

    st.dataframe(

        filtered[[
            "run_id",
            "case_id",
            "agent_name",
            "priority_score",
            "compatibility_score",
            "status",
            "review_reason",
            "reviewed_by_name",
            "created_at",
            "reviewed_at"
        ]],

        column_config={

            "run_id": "Run ID",

            "case_id": "Case ID",

            "agent_name": "Agent",

            "priority_score":
                st.column_config.NumberColumn(
                    "Priority Score",
                    format="%.2f"
                ),

            "compatibility_score": "Compatibility",

            "status": "Status",

            "review_reason": "Review Reason",

            "reviewed_by_name": "Reviewed By",

            "created_at": "Generated At",

            "reviewed_at": "Reviewed At"

        },

        hide_index=True,

        width="stretch",

        height=400

    )

    st.download_button(

        "Download Recommendation History",

        data=filtered.to_csv(index=False),

        file_name="recommendation_history.csv",

        mime="text/csv",

        key="download_recommendation_history"

    )

def recommendations_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Recommendations")

    st.caption(
        "Generate and review optimized recovery "
        "case-agent assignments."
    )

    if "recommendation_message" in st.session_state:

        st.success(

            st.session_state.pop(
                "recommendation_message"
            )

        )

    tab1, tab2, tab3 = st.tabs([

        "Generate Recommendations",

        "Review Recommendations",

        "Recommendation History"

    ])

    with tab1:

        generate_recommendations_tab(user_id)

    with tab2:

        review_recommendations_tab(user_id)

    with tab3:

        recommendation_history_tab(user_id)

def active_assignments_tab(user_id):

    st.subheader("Active Recovery Assignments")

    st.caption(
        "Monitor currently assigned recovery cases "
        "and their progress."
    )

    assignments = get_assignments(
        user_id,
        status="Active"
    )

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Active Assignments",
        len(assignments)
    )

    col2.metric(
        "Assigned",
        int(
            (assignments["case_status"] == "Assigned").sum()
        )
    )

    col3.metric(
        "In Progress",
        int(
            (assignments["case_status"] == "In Progress").sum()
        )
    )

    col4.metric(
        "On Hold",
        int(
            (assignments["case_status"] == "On Hold").sum()
        )
    )

    st.divider()

    if assignments.empty:

        st.info(
            "No active assignments. Approve recommendations "
            "to create recovery assignments."
        )

        return

    col1, col2 = st.columns([2, 1])

    with col1:

        search = st.text_input(
            "Search Assignments",
            placeholder="Enter case ID or agent name",
            key="assignment_search"
        )

    with col2:

        status = st.selectbox(
            "Case Status",
            ["All", "Assigned", "In Progress", "On Hold"],
            key="active_assignment_status"
        )

    col1, col2 = st.columns(2)

    with col1:

        region = st.selectbox(
            "Region",
            ["All"] + sorted(
                assignments["region"].unique().tolist()
            ),
            key="assignment_region"
        )

    with col2:

        agent = st.selectbox(
            "Recovery Agent",
            ["All"] + sorted(
                assignments["agent_name"].unique().tolist()
            ),
            key="assignment_agent"
        )

    filtered = assignments.copy()

    if search.strip():

        filtered = filtered[

            filtered["case_id"].str.contains(
                search.strip(),
                case=False,
                regex=False,
                na=False
            )

            |

            filtered["agent_name"].str.contains(
                search.strip(),
                case=False,
                regex=False,
                na=False
            )

        ]

    if status != "All":

        filtered = filtered[
            filtered["case_status"] == status
        ]

    if region != "All":

        filtered = filtered[
            filtered["region"] == region
        ]

    if agent != "All":

        filtered = filtered[
            filtered["agent_name"] == agent
        ]

    st.caption(
        f"Showing {len(filtered)} of "
        f"{len(assignments)} active assignments"
    )

    st.dataframe(

        filtered[[
            "assignment_id",
            "case_id",
            "agent_name",
            "region",
            "complexity",
            "priority_score",
            "case_status",
            "assigned_at"
        ]],

        column_config={

            "assignment_id": "Assignment ID",

            "case_id": "Case ID",

            "agent_name": "Recovery Agent",

            "region": "Region",

            "complexity": "Complexity",

            "priority_score":
                st.column_config.ProgressColumn(
                    "Priority Score",
                    min_value=0,
                    max_value=100,
                    format="%.2f"
                ),

            "case_status": "Case Status",

            "assigned_at": "Assigned At"

        },

        hide_index=True,

        width="stretch",

        height=400

    )

    st.download_button(

        "Download Active Assignments",

        data=filtered.to_csv(index=False),

        file_name="active_assignments.csv",

        mime="text/csv",

        key="download_active_assignments"

    )

def manage_assignments_tab(user_id):

    st.subheader("Manage Recovery Assignments")

    st.caption(
        "Update case progress, complete assignments "
        "or release cases for reassignment."
    )

    assignments = get_assignments(
        user_id,
        status="Active"
    )

    if assignments.empty:

        st.info("No active assignments available.")

        return

    labels = {

        int(row["assignment_id"]):

            f"{row['case_id']} - {row['agent_name']} "
            f"({row['case_status']})"

        for _, row in assignments.iterrows()

    }

    selected_id = st.selectbox(

        "Select Assignment",

        list(labels.keys()),

        format_func=lambda assignment_id:
            labels[assignment_id],

        key="manage_assignment_selection"

    )

    selected = assignments[

        assignments["assignment_id"] == selected_id

    ].iloc[0]

    case = get_case_by_id(
        user_id,
        selected["case_id"]
    )

    agent = get_agent_by_id(
        user_id,
        selected["agent_id"]
    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Case ID",
        case["case_id"]
    )

    col2.metric(
        "Current Status",
        case["case_status"]
    )

    col3.metric(
        "Priority Score",
        f"{case['priority_score']:.2f}"
    )

    st.divider()

    col1, col2 = st.columns(2)

    with col1:

        with st.container(border=True):

            st.markdown("#### Recovery Case Details")

            st.write(
                "**Customer:**",
                case["customer_name"] or "Not provided"
            )

            st.write(
                "**Region:**",
                case["region"]
            )

            st.write(
                "**Complexity:**",
                case["complexity"]
            )

            st.write(
                "**Outstanding Balance:**",
                f"{case['outstanding_balance']:,.2f}"
            )

            st.write(
                "**Priority Category:**",
                case["priority_category"]
            )

    with col2:

        with st.container(border=True):

            st.markdown("#### Assigned Agent Details")

            st.write(
                "**Agent:**",
                agent["agent_name"]
            )

            st.write(
                "**Region:**",
                agent["region"]
            )

            st.write(
                "**Expertise:**",
                agent["expertise_level"]
            )

            st.write(
                "**Current Workload:**",
                f"{agent['current_workload']} / "
                f"{agent['max_capacity']}"
            )

            st.write(
                "**Assigned At:**",
                selected["assigned_at"]
            )

    st.divider()

    # Only managers can modify assignments

    if st.session_state["user"]["role"] != "Manager":

        st.info(
            "You have view-only access to assignment management."
        )

        return

    st.subheader("Update Case Progress")

    current_status = case["case_status"]

    allowed_transitions = {

        "Assigned": ["In Progress"],

        "In Progress": ["On Hold"],

        "On Hold": ["In Progress"]

    }

    available_statuses = allowed_transitions.get(
        current_status,
        []
    )

    if available_statuses:

        with st.form(
            key=f"progress_form_{selected_id}_{current_status}"
        ):

            new_status = st.selectbox(

                "New Case Status",

                available_statuses

            )

            submitted = st.form_submit_button(

                "Update Progress",

                type="primary"

            )

            if submitted:

                try:

                    update_case_progress(

                        user_id,

                        selected_id,

                        new_status

                    )

                    st.session_state["assignment_message"] = (

                        f"Case {case['case_id']} status "
                        f"updated to {new_status}."

                    )

                    st.rerun()

                except (ValueError, PermissionError) as error:

                    st.error(str(error))

                except Exception as error:

                    print("Progress update error:", error)

                    st.error(
                        "Unable to update case progress."
                    )

    st.divider()

    st.subheader("Assignment Resolution")

    col1, col2 = st.columns(2)

    with col1:

        with st.container(border=True):

            st.markdown("#### Complete Assignment")

            st.caption(
                "Close the recovery case and release "
                "the agent's assignment capacity."
            )

            completion_reason = st.text_area(

                "Completion Remarks",

                placeholder="Enter the reason for closing the case",

                max_chars=500,

                key=f"completion_reason_{selected_id}"

            )

            confirmed = st.checkbox(

                "Confirm case closure",

                key=f"confirm_completion_{selected_id}"

            )

            if st.button(

                "Complete Assignment",

                type="primary",

                width="stretch",

                disabled=(

                    not confirmed

                    or len(completion_reason.strip()) < 3

                    or current_status != "In Progress"

                ),

                key=f"complete_assignment_{selected_id}"

            ):

                try:

                    complete_assignment(

                        user_id,

                        selected_id,

                        completion_reason

                    )

                    st.session_state["assignment_message"] = (

                        f"Assignment completed. "
                        f"Case {case['case_id']} is now closed."

                    )

                    st.rerun()

                except (ValueError, PermissionError) as error:

                    st.error(str(error))

                except Exception as error:

                    print("Completion error:", error)

                    st.error(
                        "Unable to complete the assignment."
                    )

            if current_status != "In Progress":

                st.caption(
                    "Move the case to In Progress "
                    "before completing the assignment."
                )

    with col2:

        with st.container(border=True):

            st.markdown("#### Cancel Assignment")

            st.caption(
                "Release the current agent and return "
                "the case to the pending recovery queue."
            )

            cancellation_reason = st.text_area(

                "Cancellation Reason",

                placeholder="Enter the reason for cancellation",

                max_chars=500,

                key=f"cancel_reason_{selected_id}"

            )

            confirmed = st.checkbox(

                "Confirm assignment cancellation",

                key=f"confirm_cancel_{selected_id}"

            )

            if st.button(

                "Cancel Assignment",

                width="stretch",

                disabled=(

                    not confirmed

                    or len(cancellation_reason.strip()) < 3

                ),

                key=f"cancel_assignment_{selected_id}"

            ):

                try:

                    cancel_assignment(

                        user_id,

                        selected_id,

                        cancellation_reason

                    )

                    st.session_state["assignment_message"] = (

                        f"Assignment cancelled. "
                        f"Case {case['case_id']} is now pending."

                    )

                    st.rerun()

                except (ValueError, PermissionError) as error:

                    st.error(str(error))

                except Exception as error:

                    print("Cancellation error:", error)

                    st.error(
                        "Unable to cancel the assignment."
                    )

    st.info(
        "To assign a cancelled case to another agent, "
        "generate a new recommendation run."
    )

def assignment_history_tab(user_id):

    st.subheader("Assignment History")

    st.caption(
        "Track completed and cancelled recovery assignments."
    )

    assignments = get_assignments(user_id)

    history = assignments[

        assignments["assignment_status"] != "Active"

    ].copy()

    col1, col2, col3 = st.columns(3)

    col1.metric(

        "Total Historical Assignments",

        len(history)

    )

    col2.metric(

        "Completed",

        int(
            (history["assignment_status"] == "Completed").sum()
        )

    )

    col3.metric(

        "Cancelled",

        int(
            (history["assignment_status"] == "Cancelled").sum()
        )

    )

    st.divider()

    if history.empty:

        st.info(
            "Completed and cancelled assignments "
            "will appear here."
        )

        return

    col1, col2 = st.columns(2)

    with col1:

        status = st.selectbox(

            "Assignment Status",

            [
                "All",
                "Completed",
                "Cancelled",
                "Reassigned"
            ],

            key="assignment_history_status"

        )

    with col2:

        agent = st.selectbox(

            "Recovery Agent",

            ["All"] + sorted(
                history["agent_name"].unique().tolist()
            ),

            key="assignment_history_agent"

        )

    filtered = history.copy()

    if status != "All":

        filtered = filtered[

            filtered["assignment_status"] == status

        ]

    if agent != "All":

        filtered = filtered[

            filtered["agent_name"] == agent

        ]

    st.caption(
        f"Showing {len(filtered)} historical assignments"
    )

    st.dataframe(

        filtered[[

            "assignment_id",

            "case_id",

            "agent_name",

            "region",

            "assignment_status",

            "assigned_by_name",

            "assigned_at",

            "completed_at"

        ]],

        column_config={

            "assignment_id": "Assignment ID",

            "case_id": "Case ID",

            "agent_name": "Recovery Agent",

            "region": "Region",

            "assignment_status": "Assignment Status",

            "assigned_by_name": "Assigned By",

            "assigned_at": "Assigned At",

            "completed_at": "Ended At"

        },

        hide_index=True,

        width="stretch",

        height=400

    )

    st.download_button(

        "Download Assignment History",

        data=filtered.to_csv(index=False),

        file_name="assignment_history.csv",

        mime="text/csv",

        key="download_assignment_history"

    )

def assignments_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Assignments")

    st.caption(
        "Monitor recovery assignments, manage case "
        "progress and track assignment history."
    )

    if "assignment_message" in st.session_state:

        st.success(

            st.session_state.pop(
                "assignment_message"
            )

        )

    tab1, tab2, tab3 = st.tabs([

        "Active Assignments",

        "Manage Assignments",

        "Assignment History"

    ])

    with tab1:

        active_assignments_tab(user_id)

    with tab2:

        manage_assignments_tab(user_id)

    with tab3:

        assignment_history_tab(user_id)

def settings_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Settings")

    st.caption(
        "Configure recovery prioritization rules "
        "and operational reference values."
    )

    if "settings_message" in st.session_state:

        st.success(
            st.session_state.pop("settings_message")
        )

    settings = get_settings(user_id)

    # -----------------------------------------
    # Current Configuration
    # -----------------------------------------

    st.subheader("Current Priority Configuration")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Model Ranking Weight",
        f"{float(settings['model_weight']) * 100:.0f}%"
    )

    col2.metric(
        "Outstanding Balance Weight",
        f"{float(settings['balance_weight']) * 100:.0f}%"
    )

    col3.metric(
        "Contact Urgency Weight",
        f"{float(settings['urgency_weight']) * 100:.0f}%"
    )

    st.divider()

    # -----------------------------------------
    # Priority Formula
    # -----------------------------------------

    st.subheader("Priority Calculation")

    st.caption(
        "The final priority score combines model ranking, "
        "outstanding balance and contact urgency."
    )

    st.latex(
        r"P = w_m R + w_b B + w_u U"
    )

    st.markdown(
        f"""
        **Current Formula**

        Priority Score =
        ({float(settings['model_weight']):.2f} × Model Ranking Score)
        + ({float(settings['balance_weight']):.2f} × Balance Score)
        + ({float(settings['urgency_weight']):.2f} × Urgency Score)
        """
    )

    st.divider()

    # -----------------------------------------
    # Configuration Form
    # -----------------------------------------

    st.subheader("Configure Prioritization")

    with st.form("priority_settings_form"):

        st.markdown("#### Priority Weights")

        st.caption(
            "The combined weight of all three components "
            "must equal 100%."
        )

        col1, col2, col3 = st.columns(3)

        with col1:

            model_weight = st.number_input(

                "Model Ranking Weight (%)",

                min_value=0.0,

                max_value=100.0,

                value=float(
                    settings["model_weight"]
                ) * 100,

                step=5.0,

                format="%.2f"

            )

        with col2:

            balance_weight = st.number_input(

                "Outstanding Balance Weight (%)",

                min_value=0.0,

                max_value=100.0,

                value=float(
                    settings["balance_weight"]
                ) * 100,

                step=5.0,

                format="%.2f"

            )

        with col3:

            urgency_weight = st.number_input(

                "Contact Urgency Weight (%)",

                min_value=0.0,

                max_value=100.0,

                value=float(
                    settings["urgency_weight"]
                ) * 100,

                step=5.0,

                format="%.2f"

            )

        st.divider()

        # -----------------------------------------
        # Priority Thresholds
        # -----------------------------------------

        st.markdown("#### Priority Classification")

        st.caption(
            "Define the score thresholds used to classify "
            "recovery cases into priority categories."
        )

        col1, col2 = st.columns(2)

        with col1:

            high_threshold = st.number_input(

                "High Priority Threshold",

                min_value=0.0,

                max_value=100.0,

                value=float(
                    settings["high_priority_threshold"]
                ),

                step=5.0

            )

        with col2:

            medium_threshold = st.number_input(

                "Medium Priority Threshold",

                min_value=0.0,

                max_value=100.0,

                value=float(
                    settings["medium_priority_threshold"]
                ),

                step=5.0

            )

        st.divider()

        # -----------------------------------------
        # Reference Values
        # -----------------------------------------

        st.markdown("#### Operational Reference Values")

        col1, col2 = st.columns(2)

        with col1:

            balance_reference = st.number_input(

                "Outstanding Balance Reference",

                min_value=0.01,

                value=float(
                    settings["balance_reference"]
                ),

                step=5000.0,

                help=(
                    "An outstanding balance equal to or above "
                    "this value receives the maximum balance score."
                )

            )

        with col2:

            urgency_reference = st.number_input(

                "Contact Urgency Reference (Days)",

                min_value=0.01,

                value=float(
                    settings["urgency_reference"]
                ),

                step=1.0,

                help=(
                    "A contact gap equal to or above this "
                    "value receives the maximum urgency score."
                )

            )

        st.divider()

        st.warning(
            "Saving these settings recalculates non-closed "
            "case priorities and invalidates pending "
            "assignment recommendations."
        )

        confirmed = st.checkbox(
            "I confirm the prioritization configuration changes."
        )

        submitted = st.form_submit_button(

            "Save Settings and Recalculate",

            type="primary",

            width="stretch"

        )

        if submitted:

            total_weight = (
                model_weight
                + balance_weight
                + urgency_weight
            )

            if not confirmed:

                st.error(
                    "Please confirm the configuration changes."
                )

            elif abs(total_weight - 100.0) > 0.000001:

                st.error(
                    f"Total weight must equal 100%. "
                    f"Current total: {total_weight:.2f}%."
                )

            elif medium_threshold >= high_threshold:

                st.error(
                    "The High Priority Threshold must be "
                    "greater than the Medium Priority Threshold."
                )

            else:

                new_settings = {

                    "model_weight":
                        model_weight / 100,

                    "balance_weight":
                        balance_weight / 100,

                    "urgency_weight":
                        urgency_weight / 100,

                    "high_priority_threshold":
                        high_threshold,

                    "medium_priority_threshold":
                        medium_threshold,

                    "balance_reference":
                        balance_reference,

                    "urgency_reference":
                        urgency_reference

                }

                try:

                    update_settings(
                        user_id,
                        new_settings
                    )

                    st.session_state["settings_message"] = (
                        "Settings updated successfully. "
                        "Recovery case priorities recalculated."
                    )

                    st.rerun()

                except (ValueError, PermissionError) as error:

                    st.error(str(error))

                except Exception as error:

                    print("Settings update error:", error)

                    st.error(
                        "Unable to update settings."
                    )

    st.divider()

    # -----------------------------------------
    # Current Priority Classification
    # -----------------------------------------

    st.subheader("Current Priority Classification")

    high = float(
        settings["high_priority_threshold"]
    )

    medium = float(
        settings["medium_priority_threshold"]
    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "High Priority",
        f"≥ {high:g}"
    )

    col2.metric(
        "Medium Priority",
        f"{medium:g} to < {high:g}"
    )

    col3.metric(
        "Low Priority",
        f"< {medium:g}"
    )

    st.divider()

    # -----------------------------------------
    # Restore Default Settings
    # -----------------------------------------

    st.subheader("Restore Default Configuration")

    with st.container(border=True):

        st.caption(
            "Restore the original prioritization weights, "
            "classification thresholds and reference values."
        )

        st.markdown(
            """
            **Default Configuration**

            - Model Ranking Weight: 50%
            - Outstanding Balance Weight: 30%
            - Contact Urgency Weight: 20%
            - High Priority Threshold: 70
            - Medium Priority Threshold: 40
            - Balance Reference: 100,000
            - Urgency Reference: 90 days
            """
        )

        reset_confirmed = st.checkbox(

            "I confirm that I want to restore default settings.",

            key="confirm_settings_reset"

        )

        if st.button(

            "Restore Default Settings",

            disabled=not reset_confirmed,

            key="restore_default_settings"

        ):

            try:

                reset_settings(user_id)

                st.session_state["settings_message"] = (
                    "Default settings restored successfully. "
                    "Recovery case priorities recalculated."
                )

                st.rerun()

            except (ValueError, PermissionError) as error:

                st.error(str(error))

            except Exception as error:

                print("Settings reset error:", error)

                st.error(
                    "Unable to restore default settings."
                )

    st.info(
        "Configuration changes affect case prioritization "
        "without modifying the trained XGBoost model "
        "or existing approved assignments."
    )

def get_audit_logs(user_id):

    with database_session() as conn:

        require_role(
            conn,
            user_id,
            ["Manager", "Admin"]
        )

        query = """
            SELECT
                a.log_id,
                a.created_at,
                u.username,
                u.full_name,
                u.role,
                a.action,
                a.entity_type,
                a.entity_id,
                a.description

            FROM audit_logs AS a

            LEFT JOIN users AS u
                ON a.user_id = u.user_id

            ORDER BY
                a.created_at DESC,
                a.log_id DESC
        """

        logs = pd.read_sql_query(
            query,
            conn
        )

    logs["username"] = logs["username"].fillna("System")

    logs["full_name"] = logs["full_name"].fillna("System")

    logs["role"] = logs["role"].fillna("System")

    logs["entity_type"] = logs["entity_type"].fillna("-")

    logs["entity_id"] = logs["entity_id"].fillna("-")

    logs["description"] = logs["description"].fillna("-")

    logs["created_at"] = pd.to_datetime(
        logs["created_at"],
        errors="coerce"
    )

    return logs

def audit_logs_page():

    user_id = st.session_state["user"]["user_id"]

    st.title("Audit Logs")

    st.caption(
        "Monitor system activities, operational changes "
        "and user decisions."
    )

    try:

        logs = get_audit_logs(user_id)

    except PermissionError as error:

        st.error(str(error))

        return

    except Exception as error:

        print("Audit log error:", error)

        st.error("Unable to retrieve audit logs.")

        return

    if logs.empty:

        st.info("No audit records are available.")

        return

    # -----------------------------------------
    # Summary Metrics
    # -----------------------------------------

    successful_logins = int(
        (logs["action"] == "LOGIN_SUCCESS").sum()
    )

    failed_logins = int(
        (logs["action"] == "LOGIN_FAILED").sum()
    )

    approvals = int(
        (
            logs["action"]
            == "APPROVE_RECOMMENDATION"
        ).sum()
    )

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Total Activities",
        len(logs)
    )

    col2.metric(
        "Successful Logins",
        successful_logins
    )

    col3.metric(
        "Failed Logins",
        failed_logins
    )

    col4.metric(
        "Approved Recommendations",
        approvals
    )

    st.divider()

    # -----------------------------------------
    # Search and Filters
    # -----------------------------------------

    st.subheader("Activity History")

    st.caption(
        "Search and filter recorded system activities."
    )

    col1, col2 = st.columns([2, 1])

    with col1:

        search = st.text_input(

            "Search Activities",

            placeholder=(
                "Enter user, action, case ID or description"
            ),

            key="audit_search"

        )

    with col2:

        action = st.selectbox(

            "Action",

            ["All"] + sorted(
                logs["action"].dropna().unique().tolist()
            ),

            format_func=lambda value:
                value.replace("_", " ").title(),

            key="audit_action"

        )

    col1, col2, col3 = st.columns(3)

    with col1:

        selected_user = st.selectbox(

            "User",

            ["All"] + sorted(
                logs["username"].unique().tolist()
            ),

            key="audit_user"

        )

    with col2:

        entity_type = st.selectbox(

            "Entity Type",

            ["All"] + sorted(
                logs["entity_type"].unique().tolist()
            ),

            key="audit_entity"

        )

    with col3:

        role = st.selectbox(

            "User Role",

            ["All", "Manager", "Admin", "System"],

            key="audit_role"

        )

    # -----------------------------------------
    # Date Filter
    # -----------------------------------------

    valid_dates = logs["created_at"].dropna()

    date_range = None

    if not valid_dates.empty:

        minimum_date = valid_dates.min().date()

        maximum_date = valid_dates.max().date()

        date_range = st.date_input(

            "Activity Date Range (UTC)",

            value=(minimum_date, maximum_date),

            min_value=minimum_date,

            max_value=maximum_date,

            key="audit_date_range"

        )

    # -----------------------------------------
    # Apply Filters
    # -----------------------------------------

    filtered = logs.copy()

    if search.strip():

        search_value = search.strip()

        search_columns = [

            "username",

            "full_name",

            "action",

            "entity_type",

            "entity_id",

            "description"

        ]

        mask = pd.Series(
            False,
            index=filtered.index
        )

        for column in search_columns:

            mask = mask | filtered[column].astype(
                str
            ).str.contains(

                search_value,

                case=False,

                regex=False,

                na=False

            )

        filtered = filtered[mask]

    if action != "All":

        filtered = filtered[
            filtered["action"] == action
        ]

    if selected_user != "All":

        filtered = filtered[
            filtered["username"] == selected_user
        ]

    if entity_type != "All":

        filtered = filtered[
            filtered["entity_type"] == entity_type
        ]

    if role != "All":

        filtered = filtered[
            filtered["role"] == role
        ]

    if date_range is not None:

        if len(date_range) == 2:

            start_date, end_date = date_range

            filtered = filtered[

                (
                    filtered["created_at"].dt.date
                    >= start_date
                )

                &

                (
                    filtered["created_at"].dt.date
                    <= end_date
                )

            ]

        else:

            st.caption(
                "Select both a start and an end date "
                "to apply the date filter."
            )

    st.caption(
        f"Showing {len(filtered)} of "
        f"{len(logs)} recorded activities"
    )

    # -----------------------------------------
    # Audit Logs Table
    # -----------------------------------------

    if filtered.empty:

        st.info(
            "No activities match the selected filters."
        )

        return

    display_logs = filtered.copy()

    display_logs["action"] = (

        display_logs["action"]

        .str.replace("_", " ", regex=False)

        .str.title()

    )

    st.dataframe(

        display_logs[[

            "log_id",

            "created_at",

            "full_name",

            "role",

            "action",

            "entity_type",

            "entity_id",

            "description"

        ]],

        column_config={

            "log_id": "Log ID",

            "created_at":
                st.column_config.DatetimeColumn(
                    "Date and Time (UTC)",
                    format="DD MMM YYYY, HH:mm:ss"
                ),

            "full_name": "Performed By",

            "role": "Role",

            "action": "Activity",

            "entity_type": "Entity",

            "entity_id": "Entity ID",

            "description":
                st.column_config.TextColumn(
                    "Description",
                    width="large"
                )

        },

        hide_index=True,

        width="stretch",

        height=450

    )

    st.download_button(

        "Download Audit Logs",

        data=filtered.to_csv(index=False),

        file_name="recovery_audit_logs.csv",

        mime="text/csv",

        key="download_audit_logs"

    )

    st.divider()

    # -----------------------------------------
    # Individual Activity Details
    # -----------------------------------------

    st.subheader("Activity Details")

    st.caption(
        "Select an activity to view its complete record."
    )

    labels = {

        int(row["log_id"]):

            f"#{row['log_id']} - "
            f"{row['action'].replace('_', ' ').title()} "
            f"- {row['full_name']}"

        for _, row in filtered.iterrows()

    }

    selected_log_id = st.selectbox(

        "Select Activity",

        list(labels.keys()),

        format_func=lambda log_id:
            labels[log_id],

        key="audit_log_selection"

    )

    selected = filtered[

        filtered["log_id"] == selected_log_id

    ].iloc[0]

    with st.container(border=True):

        col1, col2 = st.columns(2)

        with col1:

            st.write(
                "**Log ID:**",
                selected["log_id"]
            )

            st.write(
                "**Performed By:**",
                selected["full_name"]
            )

            st.write(
                "**Username:**",
                selected["username"]
            )

            st.write(
                "**Role:**",
                selected["role"]
            )

        with col2:

            st.write(
                "**Activity:**",
                selected["action"]
                .replace("_", " ")
                .title()
            )

            st.write(
                "**Entity Type:**",
                selected["entity_type"]
            )

            st.write(
                "**Entity ID:**",
                selected["entity_id"]
            )

            st.write(
                "**Timestamp (UTC):**",
                str(selected["created_at"])
            )

        st.divider()

        st.markdown("#### Activity Description")

        st.write(
            selected["description"]
        )

    st.caption(
        "Audit records are read-only within this portal."
    )




def main():

    if not validate_session():

        login_page()

        return

    selected_page = sidebar_navigation()

    if selected_page == "Dashboard":

        dashboard_page()

    elif selected_page == "Recovery Cases":

        recovery_cases_page()

    elif selected_page == "Case Analysis":

        case_analysis_page()

    elif selected_page == "Agent Management":

        agent_management_page()

    elif selected_page == "Recommendations":

        recommendations_page()

    elif selected_page == "Assignments":

        assignments_page()

    elif selected_page == "Settings":

        settings_page()

    elif selected_page == "Audit Logs":

        audit_logs_page()
 
    
    else:

        st.title(selected_page)

        st.info(
            "This page will be implemented "
            "in the upcoming UI stage."
        )


if __name__ == "__main__":

    main()