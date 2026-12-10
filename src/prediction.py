import json
import joblib
import numpy as np
import pandas as pd

from functools import lru_cache
from xgboost import XGBClassifier

from src.database import (
    PROJECT_DIR,
    database_session
)


MODELS_DIR = PROJECT_DIR / "models"

MODEL_PATH = MODELS_DIR / "xgboost_final.json"

PREPROCESSOR_PATH = MODELS_DIR / "preprocessor.joblib"

MODEL_INFO_PATH = MODELS_DIR / "model_information.joblib"

REFERENCE_PATH = MODELS_DIR / "reference_scores.npy"

PROCESSED_DATA_PATH = (
    PROJECT_DIR /
    "data/processed/preprocessed_data.joblib"
)

@lru_cache(maxsize=1)
def load_model_artifacts():

    required_files = [
        MODEL_PATH,
        PREPROCESSOR_PATH,
        MODEL_INFO_PATH
    ]

    for path in required_files:

        if not path.exists():

            raise FileNotFoundError(
                f"Required model file not found: {path}"
            )

    # Load trained XGBoost model

    model = XGBClassifier()

    model.load_model(MODEL_PATH)

    # Load fitted preprocessing pipeline

    preprocessor = joblib.load(
        PREPROCESSOR_PATH
    )

    # Load model information

    model_information = joblib.load(
        MODEL_INFO_PATH
    )

    original_features = list(
        model_information["original_features"]
    )

    processed_features = list(
        model_information["processed_features"]
    )

    # Verify preprocessing feature names

    actual_features = list(
        preprocessor.get_feature_names_out()
    )

    if actual_features != processed_features:

        raise ValueError(
            "Preprocessor and model feature mismatch."
        )

    if model.n_features_in_ != len(processed_features):

        raise ValueError(
            "Incorrect model feature count."
        )

    if model.get_booster().feature_names != processed_features:

        raise ValueError(
            "Incorrect model feature ordering."
        )

    return model, preprocessor, model_information

def create_reference_scores():

    model, _, model_information = (
        load_model_artifacts()
    )

    if not PROCESSED_DATA_PATH.exists():

        raise FileNotFoundError(
            "Preprocessed training data not found."
        )

    processed_data = joblib.load(
        PROCESSED_DATA_PATH
    )

    X_train = processed_data["X_train"]

    expected_features = list(
        model_information["processed_features"]
    )

    if list(X_train.columns) != expected_features:

        raise ValueError(
            "Training reference feature mismatch."
        )

    # Generate scores using trained model

    train_scores = model.predict_proba(
        X_train
    )[:, 1]

    # Sort scores for percentile calculation

    reference_scores = np.sort(
        train_scores
    )

    if not np.isfinite(reference_scores).all():

        raise ValueError(
            "Invalid training reference scores."
        )

    np.save(
        REFERENCE_PATH,
        reference_scores
    )

    load_reference_scores.cache_clear()

    print(
        "Training reference scores saved:",
        len(reference_scores)
    )

    return reference_scores


@lru_cache(maxsize=1)
def load_reference_scores():

    if not REFERENCE_PATH.exists():

        raise FileNotFoundError(
            "Training reference scores not found. "
            "Run python3 -m src.prediction first."
        )

    reference_scores = np.load(
        REFERENCE_PATH,
        allow_pickle=False
    )

    if (
        reference_scores.ndim != 1
        or len(reference_scores) == 0
        or not np.isfinite(reference_scores).all()
        or np.any(reference_scores < 0)
        or np.any(reference_scores > 1)
        or np.any(np.diff(reference_scores) < 0)
    ):

        raise ValueError(
            "Invalid reference score file."
        )

    return reference_scores

def prepare_input_data(features):

    _, preprocessor, model_information = (
        load_model_artifacts()
    )

    original_features = list(
        model_information["original_features"]
    )

    # Accept a single dictionary or multiple records

    if isinstance(features, dict):

        features = [features]

    if isinstance(features, list):

        for record in features:

            if not isinstance(record, dict):

                raise TypeError(
                    "Each case must be a dictionary."
                )

            if set(record.keys()) != set(original_features):

                raise ValueError(
                    "Each case must contain all "
                    "24 expected feature names."
                )

    elif not isinstance(features, pd.DataFrame):

        raise TypeError(
            "Input must be a dictionary, "
            "list of dictionaries or DataFrame."
        )

    df = pd.DataFrame(features).copy()

    if df.empty:

        raise ValueError(
            "No case features provided."
        )

    if df.columns.duplicated().any():

        raise ValueError(
            "Duplicate feature columns found."
        )

    # Check missing and unexpected columns

    missing_features = (
        set(original_features) - set(df.columns)
    )

    unexpected_features = (
        set(df.columns) - set(original_features)
    )

    if missing_features:

        raise ValueError(
            f"Missing features: {missing_features}"
        )

    if unexpected_features:

        raise ValueError(
            f"Unexpected features: {unexpected_features}"
        )

    # Restore original feature order

    df = df[original_features]

    # Retrieve feature groups from fitted preprocessor

    numerical_features = []

    categorical_features = []

    for name, transformer, columns in preprocessor.transformers_:

        if name == "numerical":

            numerical_features = list(columns)

        elif name == "categorical":

            categorical_features = list(columns)

    # Prepare numerical features

    for column in numerical_features:

        df[column] = pd.to_numeric(
            df[column],
            errors="raise"
        ).astype(float)

        if np.isinf(df[column]).any():

            raise ValueError(
                f"Infinite value in {column}"
            )

    # Prepare categorical features

    encoder = (
        preprocessor
        .named_transformers_["categorical"]
        .named_steps["encoder"]
    )

    for column, known_categories in zip(
        categorical_features,
        encoder.categories_
    ):

        df[column] = (
            df[column]
            .astype("string")
            .astype(object)
        )

        df[column] = df[column].where(
            df[column].notna(),
            np.nan
        )

        # Match equivalent numeric category codes

        category_map = {}

        for category in known_categories:

            try:

                key = float(category)

                category_map.setdefault(
                    key, []
                ).append(category)

            except (ValueError, TypeError):

                continue

        def normalize_category(value):

            if pd.isna(value):

                return np.nan

            if value in known_categories:

                return value

            try:

                matches = category_map.get(
                    float(value), []
                )

                if len(matches) == 1:

                    return matches[0]

            except (ValueError, TypeError):

                pass

            return value

        df[column] = df[column].map(
            normalize_category
        )

    # Reject completely empty case records

    if df.isna().all(axis=1).any():

        raise ValueError(
            "A case cannot have all features missing."
        )

    return df

def preprocess_features(features):

    _, preprocessor, model_information = (
        load_model_artifacts()
    )

    prepared_data = prepare_input_data(
        features
    )

    transformed_data = preprocessor.transform(
        prepared_data
    )

    processed_features = list(
        model_information["processed_features"]
    )

    processed_df = pd.DataFrame(

        transformed_data,

        columns=processed_features,

        index=prepared_data.index

    )

    if processed_df.shape[1] != len(processed_features):

        raise ValueError(
            "Incorrect processed feature count."
        )

    if np.isinf(
        processed_df.to_numpy()
    ).any():

        raise ValueError(
            "Infinite processed feature values found."
        )

    return processed_df

def predict_recovery_scores(features):

    model, _, _ = load_model_artifacts()

    reference_scores = load_reference_scores()

    processed_df = preprocess_features(
        features
    )

    # Generate model scores

    model_scores = model.predict_proba(
        processed_df
    )[:, 1]

    if not np.isfinite(model_scores).all():

        raise ValueError(
            "Invalid model predictions."
        )

    # Calculate percentile ranking

    model_rank_scores = (

        np.searchsorted(

            reference_scores,

            model_scores,

            side="right"

        )

        / len(reference_scores)

        * 100

    )

    results = pd.DataFrame({

        "ModelScore": model_scores,

        "ModelRankScore": model_rank_scores

    }, index=processed_df.index)

    return results

def predict_single_case(features):

    results = predict_recovery_scores(
        features
    )

    if len(results) != 1:

        raise ValueError(
            "Expected exactly one case."
        )

    result = results.iloc[0]

    return {

        "model_score": float(
            result["ModelScore"]
        ),

        "model_rank_score": float(
            result["ModelRankScore"]
        )

    }

def verify_predictions():

    with database_session() as conn:

        records = conn.execute("""

            SELECT

                case_id,

                model_features,

                model_score,

                model_rank_score

            FROM recovery_cases

            WHERE data_source =
                'Historical Bondora + Synthetic Operations'

            ORDER BY case_id

        """).fetchall()

    if not records:

        raise ValueError(
            "No seeded recovery cases found."
        )

    feature_records = []

    for row in records:

        features = json.loads(
            row["model_features"]
        )

        feature_records.append(features)

    # Generate fresh predictions

    predictions = predict_recovery_scores(
        feature_records
    )

    # Compare with stored notebook scores

    verification = pd.DataFrame({

        "CaseID": [
            row["case_id"]
            for row in records
        ],

        "StoredScore": [
            row["model_score"]
            for row in records
        ],

        "NewScore":
            predictions["ModelScore"].to_numpy(),

        "StoredRank": [
            row["model_rank_score"]
            for row in records
        ],

        "NewRank":
            predictions["ModelRankScore"].to_numpy()

    })

    verification["ScoreDifference"] = abs(

        verification["StoredScore"]

        - verification["NewScore"]

    )

    verification["RankDifference"] = abs(

        verification["StoredRank"]

        - verification["NewRank"]

    )

    print("\nSample prediction comparison:")

    print(
        verification.head(10).to_string(
            index=False
        )
    )

    maximum_score_error = (
        verification["ScoreDifference"].max()
    )

    maximum_rank_error = (
        verification["RankDifference"].max()
    )

    print("\nTotal cases tested:", len(records))

    print(
        "Maximum model score difference:",
        maximum_score_error
    )

    print(
        "Maximum model rank difference:",
        maximum_rank_error
    )

    if not np.allclose(

        verification["StoredScore"],

        verification["NewScore"],

        atol=1e-6,

        rtol=0

    ):

        raise ValueError(
            "Fresh predictions do not match stored scores."
        )

    if not np.allclose(

        verification["StoredRank"],

        verification["NewRank"],

        atol=1e-6,

        rtol=0

    ):

        raise ValueError(
            "Model ranking scores do not match."
        )

    print("\nAll prediction verification checks passed.")

if __name__ == "__main__":

    model, preprocessor, information = (
        load_model_artifacts()
    )

    print("XGBoost model loaded successfully.")

    print("Preprocessor loaded successfully.")

    print(
        "Original features:",
        len(information["original_features"])
    )

    print(
        "Processed features:",
        len(information["processed_features"])
    )

    print(
        "Best model iteration:",
        model.best_iteration
    )

    print(
        "Probability calibrated:",
        information["probability_calibrated"]
    )

    if not REFERENCE_PATH.exists():

        create_reference_scores()

    else:

        print(
            "Existing training reference scores loaded:",
            len(load_reference_scores())
        )

    verify_predictions()