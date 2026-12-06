"""ONNX + CatBoost inference service for EyeCare AI / BRSET Late Fusion V3.

This module reuses the supplied package's original DRPredictor for image
preprocessing, clinical feature encoding, and calibration configuration. The
image network itself is executed with ONNX Runtime (CPU), not PyTorch.

Expected default layout:
    project_root/
      backend/
        dr_model_service.py
      BRSET_LateFusion_V3_Integration_Package/
        predict_dr.py
        models/
          best_model_stage2.onnx
          best_clinical_model_v3.pkl
          clinical_preprocessor_v3.joblib
          calibration_config_v3.json

Set DR_MODEL_PACKAGE_DIR to override the model package directory.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
import sys
import threading
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

import numpy as np
import onnxruntime as ort
from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)

_DEFAULT_PACKAGE_DIR = (
    Path(__file__).resolve().parent.parent
    / "BRSET_LateFusion_V3_Integration_Package"
)
MODEL_PACKAGE_DIR = Path(
    os.getenv("DR_MODEL_PACKAGE_DIR", str(_DEFAULT_PACKAGE_DIR))
).expanduser().resolve()
MODELS_DIR = MODEL_PACKAGE_DIR / "models"

EXPECTED_SHA256 = {
    "best_model_stage2.onnx": "1f9d55e4c03a6418792e1db78405fcc462d4d0c82b03b5b35959ac4d0f24eb14",
    "best_clinical_model_v3.pkl": "b864584da4d049bfe150ecaffdcfae5c5d8bff14a6341ea4dfedb1ce368daad2",
    "clinical_preprocessor_v3.joblib": "028daf5ac001162308afb845a490b5ad22a12ce8464661112bcde3927ab07b8d",
    "calibration_config_v3.json": "aaf813cac7011b5c9e7525c1e56816bd8b6b6b8a8b0f9b1fabc6abf9be606fa4",
}

CLASS_NAMES = [
    "No DR",
    "Mild DR",
    "Moderate DR",
    "Severe DR",
    "Proliferative DR",
]

IMAGENET_MEAN = np.asarray(
    [0.485, 0.456, 0.406], dtype=np.float32
).reshape(1, 1, 3)
IMAGENET_STD = np.asarray(
    [0.229, 0.224, 0.225], dtype=np.float32
).reshape(1, 1, 3)


class DRModelServiceError(RuntimeError):
    """Raised when model assets or inference cannot be used safely."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_artifact_hashes() -> None:
    for filename, expected in EXPECTED_SHA256.items():
        path = MODELS_DIR / filename
        if not path.is_file():
            raise DRModelServiceError(f"Required model artifact is missing: {filename}")
        actual = _sha256(path)
        if actual != expected:
            raise DRModelServiceError(
                f"SHA-256 verification failed for model artifact: {filename}"
            )
        logger.info("Verified BRSET V3 artifact: %s", filename)


def _softmax(logits: np.ndarray) -> np.ndarray:
    logits = np.asarray(logits, dtype=np.float64)
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exp_values = np.exp(shifted)
    return exp_values / exp_values.sum(axis=1, keepdims=True)


def _normalize_probabilities(values: np.ndarray, name: str) -> np.ndarray:
    probabilities = np.asarray(values, dtype=np.float64)
    if probabilities.shape != (5,):
        raise DRModelServiceError(f"{name} did not return five class probabilities")
    if not np.isfinite(probabilities).all():
        raise DRModelServiceError(f"{name} returned non-finite probabilities")
    total = float(probabilities.sum())
    if total <= 0:
        raise DRModelServiceError(f"{name} returned an invalid probability sum")
    return probabilities / total


@dataclass
class _Runtime:
    predictor: Any
    clinical_model: Any
    clinical_preprocessor: Any
    onnx_session: ort.InferenceSession
    input_name: str
    output_name: str
    ec_weights: np.ndarray
    fusion_alpha: float
    post_weights: np.ndarray
    lock: threading.RLock


class DRModelService:
    """Loads verified BRSET V3 assets once and performs calibrated inference."""

    def __init__(self) -> None:
        if not MODEL_PACKAGE_DIR.is_dir():
            raise DRModelServiceError(
                f"Model package directory not found: {MODEL_PACKAGE_DIR}"
            )
        predictor_file = MODEL_PACKAGE_DIR / "predict_dr.py"
        if not predictor_file.is_file():
            raise DRModelServiceError("Original predict_dr.py was not found")

        _verify_artifact_hashes()

        package_path = str(MODEL_PACKAGE_DIR)
        if package_path not in sys.path:
            sys.path.insert(0, package_path)

        # The original module imports PyTorch lazily. We use only its verified
        # preprocessing, clinical encoder, asset loader, and V3 config here.
        predictor_module = importlib.import_module("predict_dr")
        self._predictor = predictor_module.DRPredictor(
            models_dir=str(MODELS_DIR)
        )
        self._feature_columns = list(predictor_module.FEATURE_COLS)

        self._clinical_model, self._clinical_preprocessor = (
            self._predictor._get_clinical_assets()
        )
        if type(self._clinical_model).__name__ != "CatBoostClassifier":
            raise DRModelServiceError(
                "The trained CatBoostClassifier was not loaded; refusing fallback inference"
            )
        if self._clinical_preprocessor is None:
            raise DRModelServiceError("Clinical preprocessing pipeline is missing")

        self._session = ort.InferenceSession(
            str(MODELS_DIR / "best_model_stage2.onnx"),
            providers=["CPUExecutionProvider"],
        )
        if self._session.get_providers() != ["CPUExecutionProvider"]:
            raise DRModelServiceError("ONNX Runtime did not initialize CPU-only inference")

        inputs = self._session.get_inputs()
        outputs = self._session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise DRModelServiceError("Unexpected ONNX graph input/output count")
        if inputs[0].shape != [1, 3, 224, 224]:
            raise DRModelServiceError(f"Unexpected ONNX input shape: {inputs[0].shape}")
        if outputs[0].shape != [1, 5]:
            raise DRModelServiceError(f"Unexpected ONNX output shape: {outputs[0].shape}")

        config = self._predictor.config
        if config.get("version") != "V3":
            raise DRModelServiceError("Expected the BRSET V3 calibration configuration")
        configured_classes = config.get("class_names")
        if configured_classes != CLASS_NAMES:
            raise DRModelServiceError("Calibration class labels do not match the service")

        self._ec_weights = np.asarray(
            config["step1_ec_calibration"]["weights"], dtype=np.float64
        )
        self._fusion_alpha = float(config["step2_fusion"]["alpha_fuse"])
        self._post_weights = np.asarray(
            config["step3_post_boost"]["post_weights"], dtype=np.float64
        )
        if self._ec_weights.shape != (5,) or self._post_weights.shape != (5,):
            raise DRModelServiceError("Invalid V3 calibration parameter dimensions")
        if not 0.0 <= self._fusion_alpha <= 1.0:
            raise DRModelServiceError("Invalid V3 late-fusion coefficient")

        self._input_name = inputs[0].name
        self._output_name = outputs[0].name
        self._lock = threading.RLock()

        logger.info(
            "BRSET V3 model service ready (CPU ONNX, clinical CatBoost, package=%s)",
            MODEL_PACKAGE_DIR,
        )

    def predict(
        self,
        image_bytes: bytes,
        clinical_data: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Predict one JPEG/PNG retinal image with optional supported clinical data."""
        if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
            raise ValueError("Retinal image content is empty")

        try:
            with Image.open(BytesIO(bytes(image_bytes))) as source_image:
                if source_image.format not in {"JPEG", "PNG"}:
                    raise ValueError("Retinal screening accepts JPEG or PNG images only")
                width, height = source_image.size
                if min(width, height) < 256:
                    raise ValueError("Retinal image must be at least 256 pixels on each side")
                if width * height > 25_000_000:
                    raise ValueError("Retinal image exceeds the 25-megapixel limit")
                source_image.load()
                rgb_image = source_image.convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError("Uploaded retinal image is invalid or could not be decoded") from exc

        # Use the original package's exact RGB -> LAB -> CLAHE -> 224x224 logic.
        processed_rgb = self._predictor.preprocess_image(rgb_image)
        if processed_rgb.shape != (224, 224, 3):
            raise DRModelServiceError(
                f"Original preprocessor returned an unexpected shape: {processed_rgb.shape}"
            )

        image_float = processed_rgb.astype(np.float32) / 255.0
        normalized = (image_float - IMAGENET_MEAN) / IMAGENET_STD
        input_tensor = np.transpose(normalized, (2, 0, 1))[None, ...].astype(np.float32)
        if input_tensor.shape != (1, 3, 224, 224) or not np.isfinite(input_tensor).all():
            raise DRModelServiceError("Prepared ONNX input tensor is invalid")

        with self._lock:
            logits = self._session.run(
                [self._output_name],
                {self._input_name: input_tensor},
            )[0]

            if logits.shape != (1, 5) or not np.isfinite(logits).all():
                raise DRModelServiceError("ONNX image model returned invalid logits")

            raw_image_probabilities = _normalize_probabilities(
                _softmax(logits)[0], "ONNX image branch"
            )
            image_calibrated = _normalize_probabilities(
                raw_image_probabilities * self._ec_weights,
                "V3 image calibration",
            )

            has_clinical = bool(
                clinical_data
                and any(value is not None for value in clinical_data.values())
            )
            clinical_probabilities: Optional[np.ndarray] = None

            if has_clinical:
                clinical_features = self._predictor.encode_clinical_features(
                    clinical_data
                )
                if list(clinical_features.columns) != self._feature_columns:
                    raise DRModelServiceError("Clinical feature schema/order mismatch")

                transformed = self._clinical_preprocessor.transform(
                    clinical_features[self._feature_columns]
                )
                if hasattr(transformed, "toarray"):
                    transformed = transformed.toarray()
                transformed = np.asarray(transformed, dtype=np.float64)
                if transformed.shape != (1, len(self._feature_columns)):
                    raise DRModelServiceError(
                        f"Unexpected transformed clinical shape: {transformed.shape}"
                    )

                clinical_probabilities = _normalize_probabilities(
                    self._clinical_model.predict_proba(transformed)[0],
                    "CatBoost clinical branch",
                )
                fused = (
                    self._fusion_alpha * image_calibrated
                    + (1.0 - self._fusion_alpha) * clinical_probabilities
                )
                final_probabilities = _normalize_probabilities(
                    fused * self._post_weights,
                    "V3 multimodal fusion",
                )
                mode = "multimodal"
            else:
                final_probabilities = image_calibrated
                mode = "image_only_calibrated"

        predicted_grade = int(np.argmax(final_probabilities))
        confidence = float(final_probabilities[predicted_grade])

        def as_probability_map(values: Optional[np.ndarray]) -> Optional[dict[str, float]]:
            if values is None:
                return None
            return {
                label: round(float(values[index]), 6)
                for index, label in enumerate(CLASS_NAMES)
            }

        return {
            "predicted_grade": predicted_grade,
            "class_name": CLASS_NAMES[predicted_grade],
            "confidence": round(confidence, 6),
            "confidence_percent": f"{confidence * 100:.2f}%",
            "mode": mode,
            "probabilities": as_probability_map(final_probabilities),
            "image_calibrated_probabilities": as_probability_map(image_calibrated),
            "clinical_probabilities": as_probability_map(clinical_probabilities),
            "model_version": "BRSET_LateFusion_V3",
        }


_service: Optional[DRModelService] = None
_service_lock = threading.Lock()


def get_dr_model_service() -> DRModelService:
    """Thread-safe lazy singleton used by FastAPI request handlers."""
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = DRModelService()
    return _service


def predict_retinal_image(
    image_bytes: bytes,
    clinical_data: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    return get_dr_model_service().predict(image_bytes, clinical_data)
