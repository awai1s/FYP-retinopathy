"""Optional BRSET V3 Grad-CAM generation for completed retinal predictions.

The main API keeps ONNX Runtime for prediction. This helper invokes the separately
verified PyTorch/Torchvision environment for the explainability image only.
Grad-CAM errors are intentionally isolated from the screening classification.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _gradcam_python() -> str:
    configured = os.getenv("DR_GRADCAM_PYTHON", "").strip().strip('"')
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        raise FileNotFoundError("DR_GRADCAM_PYTHON does not point to an existing Python executable")

    home = Path.home()
    candidates = [
        home / "venvs" / "eyecare-model-export" / "Scripts" / "python.exe",
        home / "venvs" / "eyecare-model-export" / "bin" / "python",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    return sys.executable


def generate_gradcam_overlay(
    *,
    image_bytes: bytes,
    filename: str,
    model_result: dict[str, Any],
    timeout_seconds: int = 240,
) -> Optional[dict[str, Any]]:
    """Return a generated overlay PNG and compact metadata, or None on failure.

    The fusion-aware runner is used for multimodal predictions. For image-only
    predictions the standalone image-branch runner is used. The screening result
    is never modified by this function.
    """
    if not image_bytes:
        raise ValueError("Cannot generate Grad-CAM for an empty retinal image")

    backend_dir = Path(__file__).resolve().parent
    package_dir = backend_dir.parent / "BRSET_LateFusion_V3_Integration_Package"
    mode = str(model_result.get("mode") or "")
    predicted_grade = int(model_result["predicted_grade"])
    final_probabilities = model_result.get("probabilities")
    if not isinstance(final_probabilities, dict):
        raise ValueError("Prediction did not return final class probabilities")

    if mode == "multimodal":
        script = backend_dir / "generate_brset_fusion_gradcam.py"
        clinical_probabilities = model_result.get("clinical_probabilities")
        if not isinstance(clinical_probabilities, dict):
            raise ValueError("Multimodal prediction has no recorded clinical probabilities")
    else:
        script = backend_dir / "generate_brset_gradcam.py"
        clinical_probabilities = None

    if not script.is_file():
        logger.warning("Optional Grad-CAM script is missing: %s", script)
        return None
    if not (package_dir / "models" / "best_model_stage2.pth").is_file():
        logger.warning("Optional Grad-CAM checkpoint is missing: %s", package_dir)
        return None

    suffix = Path(str(filename or "")).suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png"}:
        suffix = ".jpg"

    with tempfile.TemporaryDirectory(prefix="eyecare_gradcam_") as temp_name:
        temp_dir = Path(temp_name)
        image_path = temp_dir / f"retinal_input{suffix}"
        output_dir = temp_dir / "output"
        image_path.write_bytes(bytes(image_bytes))
        output_dir.mkdir(parents=True, exist_ok=True)

        command = [
            _gradcam_python(), str(script),
            "--image", str(image_path),
            "--target-grade", str(predicted_grade),
            "--output-dir", str(output_dir),
            "--package-dir", str(package_dir),
        ]
        if mode == "multimodal":
            clinical_json = temp_dir / "clinical_probabilities.json"
            clinical_json.write_text(
                json.dumps({
                    "clinical_probabilities": clinical_probabilities,
                    "expected_final_probabilities": final_probabilities,
                    "expected_predicted_grade": predicted_grade,
                }),
                encoding="utf-8",
            )
            command.extend(["--clinical-probabilities-json", str(clinical_json)])

        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
            cwd=str(backend_dir),
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "No runner output")[-3000:]
            raise RuntimeError(f"Grad-CAM runner exited with {completed.returncode}: {detail}")

        suffix_tag = "fusion_gradcam_overlay.png" if mode == "multimodal" else "gradcam_overlay.png"
        overlay_path = output_dir / f"retinal_input_{suffix_tag}"
        metadata_tag = "fusion_gradcam_metadata.json" if mode == "multimodal" else "gradcam_metadata.json"
        metadata_path = output_dir / f"retinal_input_{metadata_tag}"
        if not overlay_path.is_file():
            raise FileNotFoundError("Grad-CAM runner completed without producing its overlay image")

        overlay_bytes = overlay_path.read_bytes()
        if not overlay_bytes.startswith(b"\x89PNG\r\n\x1a\n") or len(overlay_bytes) > 5 * 1024 * 1024:
            raise ValueError("Grad-CAM overlay is not a valid PNG or exceeds the 5 MB limit")

        metadata: dict[str, Any] = {}
        if metadata_path.is_file():
            raw_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            for key in (
                "method", "target_layer", "target_grade", "target_class",
                "reconstructed_final_predicted_grade", "reconstructed_final_predicted_class",
                "max_raw_image_probability_difference_vs_original_predictor",
                "max_final_probability_difference_vs_rounded_mongodb_record",
                "clinical_branch_held_fixed", "fusion_alpha_image_weight",
            ):
                if key in raw_metadata:
                    metadata[key] = raw_metadata[key]

        return {"image_bytes": overlay_bytes, "metadata": metadata, "mode": mode}
