import json
import shap
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from functools import lru_cache

from src.database import database_session

from src.prediction import (
    load_model_artifacts,
    prepare_input_data,
    preprocess_features,
    predict_single_case
)

@lru_cache(maxsize=1)
def load_shap_explainer():

    model, _, _ = load_model_artifacts()

    best_tree_count = model.best_iteration + 1

    explanation_model = (
        model.get_booster()[:best_tree_count]
    )

    explainer = shap.TreeExplainer(

        explanation_model,

        feature_perturbation="tree_path_dependent",

        model_output="raw"

    )

    return explainer

@lru_cache(maxsize=1)
def get_feature_mapping():

    _, preprocessor, information = (
        load_model_artifacts()
    )

    original_features = list(
        information["original_features"]
    )

    processed_features = list(
        information["processed_features"]
    )

    feature_mapping = {}

    for processed_feature in processed_features:

        matches = []

        for original_feature in original_features:

            numerical_name = (
                f"numerical__{original_feature}"
            )

            categorical_prefix = (
                f"categorical__{original_feature}_"
            )

            if processed_feature == numerical_name:

                matches.append(original_feature)

            elif processed_feature.startswith(
                categorical_prefix
            ):

                matches.append(original_feature)

        if len(matches) != 1:

            raise ValueError(
                f"Invalid feature mapping: "
                f"{processed_feature}"
            )

        feature_mapping[processed_feature] = matches[0]

    if set(feature_mapping.values()) != set(
        original_features
    ):

        raise ValueError(
            "Incomplete original feature mapping."
        )

    return feature_mapping

def explain_case(features):

    model, _, information = (
        load_model_artifacts()
    )

    explainer = load_shap_explainer()

    feature_mapping = get_feature_mapping()

    # Prepare original and processed features

    original_data = prepare_input_data(
        features
    )

    if len(original_data) != 1:

        raise ValueError(
            "Explain exactly one case at a time."
        )

    processed_data = preprocess_features(
        original_data
    )

    # Generate SHAP values

    explanation = explainer(
        processed_data
    )

    shap_values = explanation.values[0]

    base_value = float(
        np.asarray(
            explanation.base_values
        ).reshape(-1)[0]
    )

    # Retrieve model's raw prediction

    raw_prediction = float(

        model.predict(

            processed_data,

            output_margin=True

        )[0]

    )

    # Verify SHAP reconstruction

    reconstructed_prediction = (

        base_value + shap_values.sum()

    )

    if not np.isclose(

        raw_prediction,

        reconstructed_prediction,

        atol=1e-4,

        rtol=0

    ):

        raise ValueError(
            "SHAP reconstruction verification failed."
        )

    # Initialize original feature contributions

    grouped_values = {

        feature: 0.0

        for feature in information["original_features"]

    }

    # Combine encoded SHAP contributions

    for feature, value in zip(

        processed_data.columns,

        shap_values

    ):

        original_feature = feature_mapping[feature]

        grouped_values[original_feature] += float(value)

    # Create explanation records

    records = []

    for feature, contribution in grouped_values.items():

        feature_value = original_data.iloc[0][feature]

        if pd.isna(feature_value):

            feature_value = "Missing"

        if contribution > 0:

            direction = "Increases score"

        elif contribution < 0:

            direction = "Decreases score"

        else:

            direction = "No contribution"

        records.append({

            "Feature": feature,

            "FeatureValue": feature_value,

            "SHAPValue": contribution,

            "AbsoluteSHAP": abs(contribution),

            "Direction": direction

        })

    explanation_df = pd.DataFrame(
        records
    )

    explanation_df = (

        explanation_df

        .sort_values(
            "AbsoluteSHAP",
            ascending=False
        )

        .reset_index(drop=True)

    )

    # Verify grouped contributions

    grouped_reconstruction = (

        base_value

        + explanation_df["SHAPValue"].sum()

    )

    if not np.isclose(

        raw_prediction,

        grouped_reconstruction,

        atol=1e-4,

        rtol=0

    ):

        raise ValueError(
            "Grouped SHAP verification failed."
        )

    prediction = predict_single_case(
        features
    )

    # Convert raw margin to model score

    reconstructed_score = float(

        1 / (1 + np.exp(-raw_prediction))

    )

    if not np.isclose(

        reconstructed_score,

        prediction["model_score"],

        atol=1e-6,

        rtol=0

    ):

        raise ValueError(
            "SHAP and model score mismatch."
        )

    return {

        "model_score": prediction["model_score"],

        "model_rank_score":
            prediction["model_rank_score"],

        "base_value": base_value,

        "raw_prediction": raw_prediction,

        "reconstruction_error": float(
            abs(
                raw_prediction
                - grouped_reconstruction
            )
        ),

        "explanation": explanation_df

    }

def get_top_factors(explanation_df, top_n=5):

    positive_factors = (

        explanation_df[

            explanation_df["SHAPValue"] > 0

        ]

        .sort_values(
            "SHAPValue",
            ascending=False
        )

        .head(top_n)

        .reset_index(drop=True)

    )

    negative_factors = (

        explanation_df[

            explanation_df["SHAPValue"] < 0

        ]

        .sort_values(
            "SHAPValue",
            ascending=True
        )

        .head(top_n)

        .reset_index(drop=True)

    )

    return positive_factors, negative_factors

def generate_explanation_text(result):

    positive, negative = get_top_factors(

        result["explanation"],

        top_n=3

    )

    positive_names = ", ".join(
        positive["Feature"].tolist()
    )

    negative_names = ", ".join(
        negative["Feature"].tolist()
    )

    if not positive_names:

        positive_names = "No positive factors identified"

    if not negative_names:

        negative_names = "No negative factors identified"

    return (

        f"The model assigned a recovery propensity "

        f"score of {result['model_score']:.3f}. "

        f"The case's relative model ranking score is "

        f"{result['model_rank_score']:.2f} out of 100. "

        f"The strongest factors increasing the "

        f"model score were: {positive_names}. "

        f"The strongest factors decreasing the "

        f"model score were: {negative_names}. "

        f"These contributions describe model behaviour "

        f"and do not establish causal relationships."

    )

def create_shap_chart(explanation_df, top_n=12):

    chart_data = (

        explanation_df

        .nlargest(
            top_n,
            "AbsoluteSHAP"
        )

        .sort_values(
            "AbsoluteSHAP",
            ascending=True
        )

        .copy()

    )

    colors = [

        "#0D9488" if value > 0

        else "#DC2626" if value < 0

        else "#94A3B8"

        for value in chart_data["SHAPValue"]

    ]

    fig = go.Figure()

    fig.add_trace(

        go.Bar(

            x=chart_data["SHAPValue"],

            y=chart_data["Feature"],

            orientation="h",

            marker_color=colors,

            customdata=chart_data[
                "FeatureValue"
            ].astype(str),

            hovertemplate=(

                "<b>%{y}</b><br>"

                "Feature value: %{customdata}<br>"

                "SHAP contribution: %{x:.4f}"

                "<extra></extra>"

            )

        )

    )

    fig.add_vline(

        x=0,

        line_width=1,

        line_color="#64748B"

    )

    fig.update_layout(

        title="Factors Influencing Recovery Score",

        xaxis_title="SHAP contribution (log-odds)",

        yaxis_title=None,

        template="plotly_white",

        height=500,

        margin=dict(
            l=20,
            r=30,
            t=60,
            b=40
        ),

        font=dict(

            family="Arial",

            size=13,

            color="#334155"

        ),

        paper_bgcolor="rgba(0,0,0,0)",

        plot_bgcolor="rgba(0,0,0,0)",

        showlegend=False

    )

    return fig

def explain_database_case(case_id):

    with database_session() as conn:

        record = conn.execute("""

            SELECT

                case_id,

                model_features

            FROM recovery_cases

            WHERE case_id = ?

        """, (case_id,)).fetchone()

    if record is None:

        raise ValueError(
            f"Case not found: {case_id}"
        )

    if not record["model_features"]:

        raise ValueError(
            "Model features are unavailable."
        )

    features = json.loads(
        record["model_features"]
    )

    result = explain_case(
        features
    )

    result["case_id"] = case_id

    result["summary"] = (
        generate_explanation_text(result)
    )

    return result

def verify_explainability():

    with database_session() as conn:

        records = conn.execute("""

            SELECT

                case_id,

                model_score,

                model_rank_score

            FROM recovery_cases

            WHERE model_features IS NOT NULL

            ORDER BY case_id

            LIMIT 10

        """).fetchall()

    if not records:

        raise ValueError(
            "No recovery cases available for testing."
        )

    maximum_error = 0.0

    print("SHAP verification started.\n")

    for row in records:

        result = explain_database_case(
            row["case_id"]
        )

        if len(result["explanation"]) != 24:

            raise ValueError(
                "Incorrect grouped feature count."
            )

        if not np.isclose(

            result["model_score"],

            row["model_score"],

            atol=1e-6,

            rtol=0

        ):

            raise ValueError(
                "Stored model score mismatch."
            )

        if not np.isclose(

            result["model_rank_score"],

            row["model_rank_score"],

            atol=1e-6,

            rtol=0

        ):

            raise ValueError(
                "Stored model rank mismatch."
            )

        maximum_error = max(

            maximum_error,

            result["reconstruction_error"]

        )

        print(

            row["case_id"],

            "| Score:", round(
                result["model_score"], 6
            ),

            "| Features:", len(
                result["explanation"]
            ),

            "| Reconstruction error:",

            result["reconstruction_error"]

        )

    print("\nCases tested:", len(records))

    print(
        "Maximum reconstruction error:",
        maximum_error
    )

    # Display sample explanation

    sample = explain_database_case(
        records[0]["case_id"]
    )

    print("\nSample case:", sample["case_id"])

    print(
        "Model score:",
        sample["model_score"]
    )

    print(
        "Model rank score:",
        sample["model_rank_score"]
    )

    print(
        "SHAP baseline:",
        sample["base_value"]
    )

    print("\nTop 10 feature contributions:")

    print(

        sample["explanation"]

        .head(10)

        .to_string(index=False)

    )

    print("\nGenerated explanation:")

    print(sample["summary"])

    # Generate sample interactive chart

    from src.database import PROJECT_DIR

    output_dir = PROJECT_DIR / "outputs" / "shap"

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    figure = create_shap_chart(
        sample["explanation"]
    )

    chart_path = output_dir / "sample_shap_chart.html"

    figure.write_html(
        chart_path
    )

    print("\nSample SHAP chart saved:")

    print(chart_path)

    print("\nAll explainability checks passed.")

if __name__ == "__main__":

    explainer = load_shap_explainer()

    mapping = get_feature_mapping()

    print("SHAP explainer loaded successfully.")

    print(
        "Encoded features mapped:",
        len(mapping)
    )

    print(
        "Original features:",
        len(set(mapping.values()))
    )

    print()

    verify_explainability()