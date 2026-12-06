"""Local smoke/parity test for backend/dr_model_service.py.

Run from the active backend virtual environment:
    python .\test_dr_model_service_local.py
"""

from pathlib import Path
import numpy as np

from dr_model_service import predict_retinal_image

MODEL_DIR = Path(
    r"F:\Fyp retinopathy\BRSET_LateFusion_V3_Integration_Package"
)
TEST_DIR = MODEL_DIR / "Test images"

CASES = [
    {
        "name": "10_left.jpeg",
        "image_grade": 0,
        "multimodal_grade": 2,
        "image": [0.3785, 0.1646, 0.3426, 0.0755, 0.0389],
        "multimodal": [0.2456, 0.2095, 0.4315, 0.0818, 0.0316],
    },
    {
        "name": "10_right.jpeg",
        "image_grade": 2,
        "multimodal_grade": 2,
        "image": [0.3079, 0.2079, 0.3108, 0.1077, 0.0657],
        "multimodal": [0.1988, 0.2574, 0.3855, 0.1112, 0.0470],
    },
    {
        "name": "20051020_43808_0100_PP.png",
        "image_grade": 0,
        "multimodal_grade": 0,
        "image": [0.7058, 0.1261, 0.0506, 0.0680, 0.0494],
        "multimodal": [0.5595, 0.2043, 0.0948, 0.0937, 0.0478],
    },
]

CLINICAL_DATA = {
    "patient_age": 58,
    "patient_sex": "female",
    "diabetes_time_y": 12.5,
    "insulin": "yes",
}
LABELS = ["No DR", "Mild DR", "Moderate DR", "Severe DR", "Proliferative DR"]
TOLERANCE = 0.0015


def result_vector(result: dict) -> np.ndarray:
    return np.asarray([result["probabilities"][label] for label in LABELS], dtype=float)


def main() -> None:
    print("=" * 72)
    print("EYECARE AI — BACKEND MODEL SERVICE REAL-IMAGE TEST")
    print("=" * 72)

    for case in CASES:
        image_path = TEST_DIR / case["name"]
        if not image_path.is_file():
            raise FileNotFoundError(image_path)

        image_bytes = image_path.read_bytes()
        print(f"\nImage: {case['name']} ({len(image_bytes):,} bytes)")

        image_result = predict_retinal_image(image_bytes, clinical_data=None)
        multimodal_result = predict_retinal_image(
            image_bytes,
            clinical_data=CLINICAL_DATA,
        )

        image_vector = result_vector(image_result)
        multimodal_vector = result_vector(multimodal_result)

        image_error = float(np.max(np.abs(image_vector - np.asarray(case["image"]))))
        multimodal_error = float(
            np.max(np.abs(multimodal_vector - np.asarray(case["multimodal"])))
        )

        print(
            "Image-only:",
            image_result["class_name"],
            image_result["confidence_percent"],
            "mode=", image_result["mode"],
        )
        print("Image-only probabilities:", np.round(image_vector * 100, 2))

        print(
            "Multimodal:",
            multimodal_result["class_name"],
            multimodal_result["confidence_percent"],
            "mode=", multimodal_result["mode"],
        )
        print("Multimodal probabilities:", np.round(multimodal_vector * 100, 2))

        print(f"Image-only max difference: {image_error:.8f}")
        print(f"Multimodal max difference: {multimodal_error:.8f}")

        assert image_result["mode"] == "image_only_calibrated"
        assert multimodal_result["mode"] == "multimodal"
        assert image_result["predicted_grade"] == case["image_grade"]
        assert multimodal_result["predicted_grade"] == case["multimodal_grade"]
        assert image_error <= TOLERANCE
        assert multimodal_error <= TOLERANCE
        assert np.isclose(image_vector.sum(), 1.0, atol=1e-6)
        assert np.isclose(multimodal_vector.sum(), 1.0, atol=1e-6)

        print("[PASS] Image-only and multimodal reference parity")

    print("\n" + "=" * 72)
    print("ALL BACKEND MODEL SERVICE TESTS PASSED")
    print("=" * 72)


if __name__ == "__main__":
    main()
