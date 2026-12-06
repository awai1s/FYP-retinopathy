from __future__ import annotations

import ast
import re
import shutil
from datetime import datetime
from pathlib import Path


GRADCAM_SERVICE = r'''"""Optional BRSET V3 Grad-CAM generation for completed retinal predictions.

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
'''


def _replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one occurrence of {label}; found {count}")
    return source.replace(old, new, 1)


def patch_patient(source: str) -> str:
    if "gradCamFileId" in source or "gradcam_service import" in source:
        raise RuntimeError("Patient router already contains Grad-CAM integration markers; refusing to patch twice")

    source = _replace_once(source, "import logging\n", "import logging\nimport base64\n", "logging import")
    source = _replace_once(source, "from bson import ObjectId\n", "from bson import ObjectId\nfrom gridfs import GridFS\n", "ObjectId import")

    upload_marker = '''            status = "Completed"
            message = "Retinal screening completed successfully"'''
    upload_integration = '''            # Optional explainability: run Grad-CAM after the prediction is safely
            # committed. Any Grad-CAM failure must not change screening status.
            try:
                from gradcam_service import generate_gradcam_overlay

                gradcam_result = generate_gradcam_overlay(
                    image_bytes=image_bytes,
                    filename=file.filename or "retinal-fundus-image.jpg",
                    model_result=model_result,
                )
                if gradcam_result and gradcam_result.get("image_bytes"):
                    gradcam_file_id = GridFS(db).put(
                        gradcam_result["image_bytes"],
                        filename=f"{prediction_id}_gradcam.png",
                        content_type="image/png",
                        metadata={
                            "predictionId": prediction_id,
                            "method": gradcam_result.get("metadata", {}).get("method"),
                            "modelVersion": model_result.get("model_version"),
                        },
                    )
                    db["predictions"].update_one(
                        prediction_filter,
                        {
                            "$set": {
                                "gradCamFileId": str(gradcam_file_id),
                                "gradCamContentType": "image/png",
                                "gradCamMethod": gradcam_result.get("metadata", {}).get("method"),
                                "gradCamMetadata": gradcam_result.get("metadata", {}),
                                "updated_at": datetime.utcnow(),
                            }
                        },
                    )
                    logger.info("Grad-CAM image stored for prediction %s", prediction_id)
            except Exception:
                logger.exception("Optional Grad-CAM generation failed for prediction %s", prediction_id)

            status = "Completed"
            message = "Retinal screening completed successfully"'''
    source = _replace_once(source, upload_marker, upload_integration, "completed upload status marker")

    get_marker = '''    pred["id"] = str(pred.pop("_id"))
    pred["predictionId"] = pred["id"]
    pred["status"] = pred.get("status") or "Completed"
    return pred'''
    get_replacement = '''    # Return the optional Grad-CAM image only after patient ownership is verified.
    # The image itself lives in GridFS; base64 is included only in this result response.
    pred["gradCamDataUri"] = None
    gradcam_file_id = pred.get("gradCamFileId")
    if gradcam_file_id:
        try:
            gradcam_stream, _gradcam_name, gradcam_content_type = get_file_from_gridfs(str(gradcam_file_id))
            gradcam_bytes = gradcam_stream.read()
            if gradcam_bytes and len(gradcam_bytes) <= 5 * 1024 * 1024:
                import base64
                mime_type = gradcam_content_type if str(gradcam_content_type).startswith("image/") else "image/png"
                pred["gradCamDataUri"] = (
                    f"data:{mime_type};base64," + base64.b64encode(gradcam_bytes).decode("ascii")
                )
        except Exception:
            logger.exception("Could not read optional Grad-CAM image for prediction %s", prediction_id)

    pred["id"] = str(pred.pop("_id"))
    pred["predictionId"] = pred["id"]
    pred["status"] = pred.get("status") or "Completed"
    return pred'''
    source = _replace_once(source, get_marker, get_replacement, "patient prediction response marker")
    ast.parse(source, filename="routers/patient.py")
    return source


def patch_patient_service(source: str) -> str:
    if "gradCamDataUri" in source:
        raise RuntimeError("patient service already contains gradCamDataUri; refusing to patch twice")
    source = _replace_once(
        source,
        "  gradCam: unknown | null;\n  fileId?: string;",
        "  gradCam: unknown | null;\n  gradCamDataUri?: string | null;\n  fileId?: string;",
        "PredictionResult gradCam property",
    )
    source = _replace_once(
        source,
        '''      gradCam:
        data.gradCam ??
        data.gradCAM ??
        data.gradcam ??
        data.gradCamUrl ??
        data.heatmap ??
        null,
      fileId:''',
        '''      gradCam:
        data.gradCam ??
        data.gradCAM ??
        data.gradcam ??
        data.gradCamUrl ??
        data.heatmap ??
        null,
      gradCamDataUri:
        typeof data.gradCamDataUri === "string" ? data.gradCamDataUri : null,
      fileId:''',
        "prediction result gradCam mapping",
    )
    return source


def patch_result_screen(source: str) -> str:
    if "gradCamDataUri" in source:
        raise RuntimeError("result screen already contains gradCamDataUri; refusing to patch twice")
    source = _replace_once(
        source,
        "  ActivityIndicator,\n  Platform,",
        "  ActivityIndicator,\n  Image,\n  Platform,",
        "React Native imports",
    )
    old_block = '''            {result.gradCam ? (
              <Card style={styles.gradCamCard}>
                <View style={styles.cardHeaderTitleRow}>
                  <IconContainer
                    name="flame-outline"
                    size={20}
                    color={colors.warning}
                    backgroundColor={colors.warningBg}
                  />
                  <Text style={styles.cardHeaderTitle}>Grad-CAM Explainability</Text>
                </View>
                <Text style={styles.noDataText}>
                  Explainability data is attached to this completed prediction and
                  is available for the medical-report pipeline.
                </Text>
              </Card>
            ) : null}'''
    new_block = '''            {result.gradCamDataUri ? (
              <Card style={styles.gradCamCard}>
                <View style={styles.cardHeaderTitleRow}>
                  <IconContainer
                    name="flame-outline"
                    size={20}
                    color={colors.warning}
                    backgroundColor={colors.warningBg}
                  />
                  <Text style={styles.cardHeaderTitle}>Grad-CAM Explainability</Text>
                </View>
                <Image
                  source={{ uri: result.gradCamDataUri }}
                  style={styles.gradCamImage}
                  resizeMode="contain"
                  accessible={false}
                />
              </Card>
            ) : null}'''
    source = _replace_once(source, old_block, new_block, "existing Grad-CAM result card")
    source = _replace_once(
        source,
        '''  gradCamCard: {
    backgroundColor: colors.surface,
    marginBottom: spacing.md,
  },''',
        '''  gradCamCard: {
    backgroundColor: colors.surface,
    marginBottom: spacing.md,
  },
  gradCamImage: {
    width: "100%",
    height: 260,
    backgroundColor: colors.teal50,
    borderRadius: radius.md,
  },''',
        "Grad-CAM card style",
    )
    return source


def patch_report_service(source: str) -> str:
    old_caption = '''            story.append(Spacer(1, 2 * mm))
            story.append(
                Paragraph(
                    xml_escape(_label(language, "Highlighted regions show areas that most influenced the model output.", "نمایاں حصے وہ علاقے دکھاتے ہیں جنہوں نے ماڈل کے نتیجے پر زیادہ اثر ڈالا۔")),
                    styles["small"],
                )
            )'''
    new_image_only = '''            story.append(Spacer(1, 2 * mm))'''
    if "gradcam_caption_removed_for_image_only_display" in source:
        raise RuntimeError("report_service.py already patched for image-only Grad-CAM display")
    source = _replace_once(source, old_caption, new_image_only, "Grad-CAM PDF caption")

    old_reuse = """        if existing:
            return _report_metadata(existing, reused=True)"""
    new_reuse = """        if existing and str(existing.get("gradCamFileId") or "") == str(prediction.get("gradCamFileId") or ""):
            return _report_metadata(existing, reused=True)"""
    source = _replace_once(source, old_reuse, new_reuse, "generated PDF reuse guard")

    old_pending = """        "predictionId": prediction_id,
        "language": language,"""
    new_pending = """        "predictionId": prediction_id,
        "gradCamFileId": str(prediction.get("gradCamFileId") or ""),
        "language": language,"""
    source = _replace_once(source, old_pending, new_pending, "generated PDF Grad-CAM version marker")
    source += "\n# gradcam_caption_removed_for_image_only_display\n"
    return source


def write_backup(path: Path, stamp: str) -> Path:
    backup = path.with_name(f"{path.name}.before_gradcam_{stamp}.bak")
    shutil.copy2(path, backup)
    return backup


def main() -> None:
    backend = Path(__file__).resolve().parent
    project_root = backend.parent
    targets = {
        backend / "routers" / "patient.py": patch_patient,
        project_root / "frontend" / "services" / "patient.ts": patch_patient_service,
        project_root / "frontend" / "app" / "result.tsx": patch_result_screen,
        backend / "report_service.py": patch_report_service,
    }

    for path in targets:
        if not path.is_file():
            raise FileNotFoundError(path)

    originals = {path: path.read_text(encoding="utf-8") for path in targets}
    patched = {path: patcher(originals[path]) for path, patcher in targets.items()}
    ast.parse(patched[backend / "routers" / "patient.py"], filename="routers/patient.py")

    service_path = backend / "gradcam_service.py"
    if service_path.exists():
        raise RuntimeError(f"Refusing to overwrite existing file: {service_path}")
    compile(GRADCAM_SERVICE, str(service_path), "exec")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backups: dict[Path, Path] = {}
    written: list[Path] = []
    try:
        for path in targets:
            backups[path] = write_backup(path, stamp)
        service_backup = None
        for path, new_text in patched.items():
            path.write_text(new_text, encoding="utf-8", newline="\n")
            written.append(path)
        service_path.write_text(GRADCAM_SERVICE, encoding="utf-8", newline="\n")
        written.append(service_path)
    except Exception:
        for path in written:
            if path in backups:
                shutil.copy2(backups[path], path)
            elif path == service_path and path.exists():
                path.unlink()
        raise

    print("BRSET V3 Grad-CAM application integration applied.")
    for path, backup in backups.items():
        print(f"Updated: {path}")
        print(f"Backup:  {backup}")
    print(f"Created: {service_path}")
    print("Result screen: displays the saved Grad-CAM image without an added caption.")
    print("PDF: embeds the saved Grad-CAM image without the explanatory caption paragraph.")
    print("Grad-CAM generation is optional and cannot change a completed DR prediction.")
    print("Python syntax validation passed for patient.py and gradcam_service.py.")


if __name__ == "__main__":
    main()
