import sys
from pathlib import Path
import hashlib
import json
import pickle

import numpy as np
import pandas as pd
import joblib
import onnxruntime as ort

from catboost import CatBoostClassifier
from sklearn.pipeline import Pipeline


# -------------------------------------------------
# 1. MODEL DIRECTORIES
# -------------------------------------------------

MODEL_DIR = Path(
    r"F:\Fyp retinopathy\BRSET_LateFusion_V3_Integration_Package"
)

MODELS_DIR = MODEL_DIR / "models"

ARTIFACTS = {
    "best_model_stage2.pth": (
        MODELS_DIR / "best_model_stage2.pth",
        "8b74659948c6ce69b07bd8e0db35f17b97c256d1805347edccbc1b134574a68f",
    ),
    "best_clinical_model_v3.pkl": (
        MODELS_DIR / "best_clinical_model_v3.pkl",
        "b864584da4d049bfe150ecaffdcfae5c5d8bff14a6341ea4dfedb1ce368daad2",
    ),
    "clinical_preprocessor_v3.joblib": (
        MODELS_DIR / "clinical_preprocessor_v3.joblib",
        "028daf5ac001162308afb845a490b5ad22a12ce8464661112bcde3927ab07b8d",
    ),
    "calibration_config_v3.json": (
        MODELS_DIR / "calibration_config_v3.json",
        "aaf813cac7011b5c9e7525c1e56816bd8b6b6b8a8b0f9b1fabc6abf9be606fa4",
    ),
    "best_model_stage2.onnx": (
        MODELS_DIR / "best_model_stage2.onnx",
        "1f9d55e4c03a6418792e1db78405fcc462d4d0c82b03b5b35959ac4d0f24eb14",
    ),
}
sys.path.insert(0, str(MODEL_DIR))

from predict_dr import DRPredictor, FEATURE_COLS

# Point directly to the package's models folder.
predictor = DRPredictor(models_dir=str(MODELS_DIR))

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


# -------------------------------------------------
# 2. VERIFY ARTIFACT INTEGRITY
# -------------------------------------------------

print("=" * 68)
print("BRSET V3 — BACKEND MODEL ARTIFACT VALIDATION")
print("=" * 68)

for name, (path, expected_hash) in ARTIFACTS.items():

    if not path.is_file():
        raise FileNotFoundError(f"Missing artifact: {path}")

    actual_hash = sha256_file(path)

    if actual_hash != expected_hash:
        raise RuntimeError(
            f"SHA-256 mismatch for {name}\n"
            f"Expected: {expected_hash}\n"
            f"Actual:   {actual_hash}"
        )

    print(f"[PASS] {name}")
    print(f"       SHA-256 verified | {path.stat().st_size:,} bytes")


# -------------------------------------------------
# 3. LOAD ORIGINAL CLINICAL ASSETS
# -------------------------------------------------

print("\n[3] LOADING ORIGINAL CLINICAL MODEL")

clinical_model, clinical_preprocessor = (
    predictor._get_clinical_assets()
)

print("Clinical model:", type(clinical_model).__name__)
print("Preprocessor:", type(clinical_preprocessor).__name__)

if type(clinical_model).__name__ != "CatBoostClassifier":
    raise RuntimeError(
        "Expected the actual trained CatBoostClassifier. "
        "A fallback or unexpected model was loaded."
    )

if clinical_preprocessor is None:
    raise RuntimeError("Clinical preprocessing pipeline is missing.")

print("[PASS] Actual trained CatBoost model loaded")
print("[PASS] Original clinical preprocessing pipeline loaded")


# -------------------------------------------------
# 4. TEST ORIGINAL CLINICAL FEATURE ENCODING
# -------------------------------------------------

print("\n[4] TESTING ORIGINAL CLINICAL FEATURE ENCODER")

sample_clinical_data = {
    "patient_age": 58,
    "patient_sex": "female",
    "diabetes_time_y": 12.5,
    "insulin": "yes",
}

# Use the exact encoder from the supplied predict_dr.py.
feature_df = predictor.encode_clinical_features(
    sample_clinical_data
)

print("Encoded feature columns:", list(feature_df.columns))
print("Encoded feature values:", feature_df.iloc[0].to_dict())

if list(feature_df.columns) != FEATURE_COLS:
    raise RuntimeError(
        "Feature names/order do not match the original model schema."
    )

# Apply the actual saved preprocessing pipeline.
transformed = clinical_preprocessor.transform(
    feature_df[FEATURE_COLS]
)

if hasattr(transformed, "toarray"):
    transformed = transformed.toarray()

transformed = np.asarray(transformed, dtype=np.float64)

print("Transformed shape:", transformed.shape)

if transformed.shape != (1, 7):
    raise RuntimeError(
        f"Expected one sample with seven features; got {transformed.shape}"
    )

if not np.isfinite(transformed).all():
    raise RuntimeError("Preprocessed features contain NaN or infinity.")

# Run the actual trained CatBoost classifier.
clinical_probabilities = np.asarray(
    clinical_model.predict_proba(transformed)[0],
    dtype=np.float64,
)

print("Clinical probabilities:", clinical_probabilities)

if clinical_probabilities.shape != (5,):
    raise RuntimeError("Clinical branch did not return five probabilities.")

if not np.isfinite(clinical_probabilities).all():
    raise RuntimeError("Clinical probabilities contain invalid values.")

if not np.isclose(
    clinical_probabilities.sum(), 1.0, atol=1e-5
):
    raise RuntimeError("Clinical probabilities do not sum to one.")

print("[PASS] Seven clinical features encoded correctly")
print("[PASS] Saved preprocessing pipeline executed")
print("[PASS] CatBoost returned five valid probabilities")


# -------------------------------------------------
# 5. TEST ORIGINAL MULTIMODAL FUSION INTERFACE
# -------------------------------------------------

print("\n[5] TESTING ORIGINAL MULTIMODAL PREDICTION")

# This is a synthetic five-class image probability vector.
# It deliberately avoids loading PyTorch: this test isolates
# the clinical branch and original late-fusion implementation.

sample_image_probabilities = [
    0.10, 0.15, 0.60, 0.10, 0.05
]

multimodal_result = predictor.predict(
    image_input=sample_image_probabilities,
    clinical_data=sample_clinical_data,
)

print("Mode:", multimodal_result["mode"])
print("Predicted grade:", multimodal_result["predicted_grade"])
print("Class:", multimodal_result["class_name"])
print("Confidence:", multimodal_result["confidence"])
print("Final probabilities:", multimodal_result["probabilities"])

if multimodal_result["mode"] != "multimodal":
    raise RuntimeError("Original predictor did not enter multimodal mode.")

if len(multimodal_result["probabilities"]) != 5:
    raise RuntimeError("Final output does not contain five DR classes.")

final_probability_sum = sum(
    multimodal_result["probabilities"].values()
)

if not np.isclose(final_probability_sum, 1.0, atol=1e-3):
    raise RuntimeError("Final probabilities do not sum to one.")

print("[PASS] Original multimodal prediction interface works")


# -------------------------------------------------
# 6. TEST PARTIALLY MISSING CLINICAL INFORMATION
# -------------------------------------------------

print("\n[6] TESTING MISSING CLINICAL FEATURES")

partial_missing_data = {
    "patient_age": 58,
    "patient_sex": None,
    "diabetes_time_y": 12.5,
    "insulin": None,
}

missing_result = predictor.predict(
    image_input=sample_image_probabilities,
    clinical_data=partial_missing_data,
)

if missing_result["mode"] != "multimodal":
    raise RuntimeError(
        "Expected multimodal mode with partial clinical information."
    )

print("Mode:", missing_result["mode"])
print("Predicted class:", missing_result["class_name"])
print("[PASS] Missing clinical values handled by original pipeline")


# -------------------------------------------------
# 7. TEST IMAGE-ONLY MODE
# -------------------------------------------------

print("\n[7] TESTING IMAGE-ONLY CALIBRATION MODE")

image_only_result = predictor.predict(
    image_input=sample_image_probabilities,
    clinical_data=None,
)

if image_only_result["mode"] != "image_only_calibrated":
    raise RuntimeError("Image-only mode did not execute correctly.")

if image_only_result["clinical_probabilities"] is not None:
    raise RuntimeError("Image-only mode unexpectedly returned clinical probabilities.")

print("Mode:", image_only_result["mode"])
print("Predicted class:", image_only_result["class_name"])
print("[PASS] Image-only calibration mode works")


# -------------------------------------------------
# 5. LOAD CALIBRATION CONFIGURATION
# -------------------------------------------------

print("\n[5] LOADING CALIBRATION CONFIGURATION")

calibration_path = ARTIFACTS["calibration_config_v3.json"][0]

with calibration_path.open("r", encoding="utf-8") as file:
    calibration = json.load(file)

print("Calibration configuration loaded.")
print("Configuration keys:", list(calibration.keys()))


# -------------------------------------------------
# 6. TEST ONNX IMAGE BRANCH
# -------------------------------------------------

print("\n[6] TESTING ONNX IMAGE INFERENCE")

onnx_path = ARTIFACTS["best_model_stage2.onnx"][0]

session = ort.InferenceSession(
    str(onnx_path),
    providers=["CPUExecutionProvider"],
)

input_info = session.get_inputs()[0]
output_info = session.get_outputs()[0]

print("Input name:", input_info.name)
print("Input shape:", input_info.shape)
print("Output name:", output_info.name)
print("Output shape:", output_info.shape)
print("Execution providers:", session.get_providers())

dummy_image = np.zeros((1, 3, 224, 224), dtype=np.float32)

logits = session.run(
    [output_info.name],
    {input_info.name: dummy_image},
)[0]

if logits.shape != (1, 5):
    raise RuntimeError(f"Unexpected ONNX output shape: {logits.shape}")

if not np.isfinite(logits).all():
    raise RuntimeError("ONNX output contains NaN or infinity.")

print("[PASS] ONNX CPU inference successful")
print("Dummy logits:", logits[0])


# -------------------------------------------------
# 7. FINAL RESULT
# -------------------------------------------------

print("\n" + "=" * 68)
print("BACKEND MODEL ARTIFACT VALIDATION COMPLETED")
print("=" * 68)

print("[PASS] All five artifact hashes verified")
print("[PASS] Actual CatBoost classifier loaded")
print("[PASS] Actual clinical preprocessing pipeline loaded")
print("[PASS] Clinical inference passed")
print("[PASS] Calibration configuration loaded")
print("[PASS] ONNX CPU inference passed")

print("\nNo application source files or MongoDB records were modified.")
