
from pathlib import Path
import sys

import numpy as np
import onnxruntime as ort


# ============================================================
# 1. PATHS
# ============================================================

MODEL_DIR = Path(
    r"F:\Fyp retinopathy\BRSET_LateFusion_V3_Integration_Package"
)

MODELS_DIR = MODEL_DIR / "models"

TEST_DIR = MODEL_DIR / "Test images"

ONNX_PATH = MODELS_DIR / "best_model_stage2.onnx"


# Previously validated reference outputs.
# Values are probabilities, not percentages.

TEST_CASES = [
    {
        "image": "10_left.jpeg",
        "image_only": [
            0.3785, 0.1646, 0.3426, 0.0755, 0.0389
        ],
        "multimodal": [
            0.2456, 0.2095, 0.4315, 0.0818, 0.0316
        ],
        "image_grade": 0,
        "multimodal_grade": 2,
    },
    {
        "image": "10_right.jpeg",
        "image_only": [
            0.3079, 0.2079, 0.3108, 0.1077, 0.0657
        ],
        "multimodal": [
            0.1988, 0.2574, 0.3855, 0.1112, 0.0470
        ],
        "image_grade": 2,
        "multimodal_grade": 2,
    },
    {
        "image": "20051020_43808_0100_PP.png",
        "image_only": [
            0.7058, 0.1261, 0.0506, 0.0680, 0.0494
        ],
        "multimodal": [
            0.5595, 0.2043, 0.0948, 0.0937, 0.0478
        ],
        "image_grade": 0,
        "multimodal_grade": 0,
    },
]

CLINICAL_DATA = {
    "patient_age": 58,
    "patient_sex": "female",
    "diabetes_time_y": 12.5,
    "insulin": "yes",
}

REFERENCE_TOLERANCE = 0.0015


# ============================================================
# 2. CHECK PATHS AND LOAD ORIGINAL PREDICTOR
# ============================================================

print("=" * 72)
print("BRSET V3 — REAL IMAGE ONNX AND MULTIMODAL VALIDATION")
print("=" * 72)

for path in [MODELS_DIR, TEST_DIR, ONNX_PATH]:
    if not path.exists():
        raise FileNotFoundError(f"Required path not found: {path}")

sys.path.insert(0, str(MODEL_DIR))

from predict_dr import DRPredictor, FEATURE_COLS, CLASS_NAMES

predictor = DRPredictor(models_dir=str(MODELS_DIR))

print("[PASS] Original predictor configuration loaded")


# ============================================================
# 3. LOAD ONNX MODEL USING CPU
# ============================================================

session = ort.InferenceSession(
    str(ONNX_PATH),
    providers=["CPUExecutionProvider"],
)

input_name = session.get_inputs()[0].name
output_name = session.get_outputs()[0].name

print("\nONNX input:", session.get_inputs()[0].shape)
print("ONNX output:", session.get_outputs()[0].shape)
print("Execution providers:", session.get_providers())

if session.get_providers() != ["CPUExecutionProvider"]:
    raise RuntimeError("ONNX session is not using CPU exclusively.")

# Confirm expected ONNX tensor interface.
if session.get_inputs()[0].shape != [1, 3, 224, 224]:
    raise RuntimeError("Unexpected ONNX input shape.")

if session.get_outputs()[0].shape != [1, 5]:
    raise RuntimeError("Unexpected ONNX output shape.")


# ============================================================
# 4. LOAD ACTUAL CLINICAL MODEL AND PREPROCESSOR
# ============================================================

clinical_model, clinical_preprocessor = (
    predictor._get_clinical_assets()
)

if type(clinical_model).__name__ != "CatBoostClassifier":
    raise RuntimeError("Actual CatBoost classifier was not loaded.")

if clinical_preprocessor is None:
    raise RuntimeError("Clinical preprocessing pipeline is missing.")

clinical_features = predictor.encode_clinical_features(
    CLINICAL_DATA
)

if list(clinical_features.columns) != FEATURE_COLS:
    raise RuntimeError("Clinical feature schema mismatch.")

X_clinical = clinical_preprocessor.transform(
    clinical_features[FEATURE_COLS]
)

if hasattr(X_clinical, "toarray"):
    X_clinical = X_clinical.toarray()

X_clinical = np.asarray(X_clinical, dtype=np.float64)

P_clinical = np.asarray(
    clinical_model.predict_proba(X_clinical)[0],
    dtype=np.float64,
)

if P_clinical.shape != (5,):
    raise RuntimeError("Unexpected clinical output shape.")

if not np.isfinite(P_clinical).all():
    raise RuntimeError("Invalid clinical probabilities.")

print("\n[PASS] Original clinical encoder executed")
print("[PASS] Actual CatBoost clinical inference executed")

print(
    "Clinical probabilities:",
    np.round(P_clinical * 100, 2),
)


# ============================================================
# 5. LOAD ORIGINAL CALIBRATION PARAMETERS
# ============================================================

config = predictor.config

if config["version"] != "V3":
    raise RuntimeError("Expected V3 calibration configuration.")

ec_weights = np.asarray(
    config["step1_ec_calibration"]["weights"],
    dtype=np.float64,
)

alpha = float(
    config["step2_fusion"]["alpha_fuse"]
)

post_weights = np.asarray(
    config["step3_post_boost"]["post_weights"],
    dtype=np.float64,
)

if ec_weights.shape != (5,) or post_weights.shape != (5,):
    raise RuntimeError("Calibration parameter shape mismatch.")


# ============================================================
# 6. REAL IMAGE PREPROCESSING AND ONNX INFERENCE
# ============================================================

mean = np.asarray(
    [0.485, 0.456, 0.406],
    dtype=np.float32,
).reshape(1, 1, 3)

std = np.asarray(
    [0.229, 0.224, 0.225],
    dtype=np.float32,
).reshape(1, 1, 3)


def softmax(logits):
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exp_values = np.exp(shifted)
    return exp_values / exp_values.sum(axis=1, keepdims=True)


def normalize_probabilities(values):
    values = np.asarray(values, dtype=np.float64)

    if not np.isfinite(values).all():
        raise RuntimeError("Non-finite probability encountered.")

    total = values.sum()

    if total <= 0:
        raise RuntimeError("Probability sum is not positive.")

    return values / total


print("\n" + "=" * 72)
print("RUNNING REAL RETINAL IMAGE TESTS")
print("=" * 72)

for case in TEST_CASES:

    image_path = TEST_DIR / case["image"]

    if not image_path.is_file():
        raise FileNotFoundError(image_path)

    print(f"\nIMAGE: {case['image']}")

    # Original package's exact RGB + LAB + CLAHE + resize.
    processed_rgb = predictor.preprocess_image(
        str(image_path)
    )

    if processed_rgb.shape != (224, 224, 3):
        raise RuntimeError(
            f"Unexpected preprocessed image shape: {processed_rgb.shape}"
        )

    # Equivalent to ToTensor() followed by ImageNet Normalize().
    image_float = processed_rgb.astype(np.float32) / 255.0

    image_normalized = (image_float - mean) / std

    tensor = np.transpose(
        image_normalized,
        (2, 0, 1),
    )[None, ...].astype(np.float32)

    if tensor.shape != (1, 3, 224, 224):
        raise RuntimeError("Invalid ONNX input tensor.")

    # ONNX image inference.
    logits = session.run(
        [output_name],
        {input_name: tensor},
    )[0]

    if logits.shape != (1, 5):
        raise RuntimeError("ONNX returned an unexpected output shape.")

    if not np.isfinite(logits).all():
        raise RuntimeError("ONNX produced invalid logits.")

    raw_image_probabilities = softmax(logits)[0]

    # V3 empirical calibration.
    image_calibrated = normalize_probabilities(
        raw_image_probabilities * ec_weights
    )

    # Image-only result.
    image_grade = int(np.argmax(image_calibrated))

    # V3 late fusion: image + clinical.
    fused = (
        alpha * image_calibrated
        + (1.0 - alpha) * P_clinical
    )

    final_probabilities = normalize_probabilities(
        fused * post_weights
    )

    multimodal_grade = int(np.argmax(final_probabilities))

    # --------------------------------------------------------
    # OUTPUT
    # --------------------------------------------------------

    print("\nImage-only prediction:")
    print("Grade:", image_grade)
    print("Class:", CLASS_NAMES[image_grade])
    print("Confidence:", f"{image_calibrated[image_grade] * 100:.2f}%")
    print("Probabilities:", np.round(image_calibrated * 100, 2))

    print("\nMultimodal prediction:")
    print("Grade:", multimodal_grade)
    print("Class:", CLASS_NAMES[multimodal_grade])
    print("Confidence:", f"{final_probabilities[multimodal_grade] * 100:.2f}%")
    print("Probabilities:", np.round(final_probabilities * 100, 2))

    # --------------------------------------------------------
    # REFERENCE COMPARISON
    # --------------------------------------------------------

    expected_image = np.asarray(
        case["image_only"], dtype=np.float64
    )

    expected_multimodal = np.asarray(
        case["multimodal"], dtype=np.float64
    )

    image_error = float(
        np.max(np.abs(image_calibrated - expected_image))
    )

    multimodal_error = float(
        np.max(np.abs(final_probabilities - expected_multimodal))
    )

    print("\nReference comparison:")
    print(f"Image-only maximum absolute difference: {image_error:.8f}")
    print(f"Multimodal maximum absolute difference: {multimodal_error:.8f}")

    if image_grade != case["image_grade"]:
        raise AssertionError("Image-only predicted grade differs from reference.")

    if multimodal_grade != case["multimodal_grade"]:
        raise AssertionError("Multimodal predicted grade differs from reference.")

    if image_error > REFERENCE_TOLERANCE:
        raise AssertionError("Image-only probabilities differ from reference.")

    if multimodal_error > REFERENCE_TOLERANCE:
        raise AssertionError("Multimodal probabilities differ from reference.")

    if not np.isclose(image_calibrated.sum(), 1.0, atol=1e-6):
        raise AssertionError("Image-only probabilities are not normalized.")

    if not np.isclose(final_probabilities.sum(), 1.0, atol=1e-6):
        raise AssertionError("Multimodal probabilities are not normalized.")

    print("[PASS] Image-only reference matched")
    print("[PASS] Multimodal reference matched")


# ============================================================
# 7. FINAL STATUS
# ============================================================

print("\n" + "=" * 72)
print("REAL IMAGE ONNX + MULTIMODAL VALIDATION PASSED")
print("=" * 72)

print("[PASS] Three actual retinal images processed")
print("[PASS] Original image preprocessing used")
print("[PASS] ONNX CPU inference used")
print("[PASS] V3 calibration applied")
print("[PASS] Actual CatBoost clinical branch used")
print("[PASS] V3 late fusion and post-boost applied")
print("[PASS] All reference predictions matched within tolerance")

print("\nNo application source files or MongoDB records were modified.")
