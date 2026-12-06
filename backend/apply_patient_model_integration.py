from __future__ import annotations

import argparse
import ast
import re
import shutil
from datetime import datetime
from pathlib import Path


MODEL_REQUIREMENTS = {
    "numpy": "numpy==2.4.6",
    "pandas": "pandas==3.1.2",
    "scipy": "scipy==1.17.1",
    "scikit-learn": "scikit-learn==1.6.1",
    "joblib": "joblib==1.6.0",
    "catboost": "catboost==1.2.10",
    "onnxruntime": "onnxruntime==1.32.0",
    "opencv-python-headless": "opencv-python-headless==5.1.0.95",
    "pillow": "Pillow==12.3.0",
}

HELPERS = r'''
def _available_brset_clinical_data(db, current_user: dict) -> Optional[dict]:
    """Return only explicit, supported patient age/sex values for BRSET V3.

    Diabetes duration and insulin are intentionally omitted because the current
    patient profile schema does not guarantee those fields.
    """
    patient_id = current_user["_id"]
    profile = db["patient_profiles"].find_one(
        {"userId": patient_id}, {"age": 1, "gender": 1}
    ) or {}

    raw_age = profile.get("age")
    if raw_age in (None, ""):
        raw_age = current_user.get("age")

    patient_age = None
    try:
        parsed_age = float(raw_age)
        if math.isfinite(parsed_age) and 0 <= parsed_age <= 120:
            patient_age = parsed_age
    except (TypeError, ValueError):
        pass

    raw_gender = profile.get("gender")
    if raw_gender in (None, ""):
        raw_gender = current_user.get("gender")

    patient_sex = None
    if raw_gender not in (None, ""):
        normalized_gender = str(raw_gender).strip().lower()
        if normalized_gender in {"male", "m"}:
            patient_sex = "male"
        elif normalized_gender in {"female", "f"}:
            patient_sex = "female"
        elif normalized_gender in {"1", "1.0"}:
            patient_sex = 1
        elif normalized_gender in {"2", "2.0"}:
            patient_sex = 2

    clinical_data = {}
    if patient_age is not None:
        clinical_data["patient_age"] = patient_age
    if patient_sex is not None:
        clinical_data["patient_sex"] = patient_sex

    return clinical_data or None


def _brset_screening_recommendations(stage: str) -> list[str]:
    """Existing app-level stage guidance; these are not model-generated."""
    label = str(stage or "").lower()
    if any(term in label for term in ("proliferative", "severe", "pdr")):
        return [
            "Arrange prompt ophthalmology review.",
            "Maintain strict diabetes, blood-pressure, and lipid control with your treating clinician.",
            "Seek urgent assessment if there is sudden vision change, flashes, floaters, or eye pain.",
        ]
    if "moderate" in label:
        return [
            "Schedule ophthalmology/retina follow-up according to the clinician's recommended interval.",
            "Optimize glucose and blood-pressure control and continue prescribed medicines.",
            "Repeat retinal screening as advised by your eye-care professional.",
        ]
    if "mild" in label:
        return [
            "Continue regular diabetic eye examinations.",
            "Maintain glucose, blood-pressure, and lipid control.",
            "Return earlier if vision changes occur.",
        ]
    return [
        "Continue routine diabetic retinal screening at the interval recommended by your clinician.",
        "Maintain good glucose, blood-pressure, and medication control.",
    ]

'''

ROUTE = r'''@router.post("/upload")
def patient_upload_report(
    reportType: str = Form(...),
    description: str = Form(""),
    uploadType: str = Form(""),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Store documents normally and run BRSET V3 for retinal-image uploads.

    Retinal images retain the existing GridFS file and MongoDB prediction ID.
    The prediction is updated in place through Pending -> Processing ->
    Completed/Failed. Inference runs synchronously in this sync route's worker
    thread, so a process restart cannot silently discard an enqueued task.
    """
    normalized_upload_type = str(uploadType or "").strip().lower().replace("-", "_")
    content_type = str(file.content_type or "").strip().lower()
    report_type_lower = str(reportType or "").strip().lower()

    retinal_aliases = {"retinal_image", "retinal", "fundus", "screening"}
    document_aliases = {"document", "report", "clinical_document", "file"}

    if normalized_upload_type in retinal_aliases:
        is_retinal_image = True
    elif normalized_upload_type in document_aliases:
        is_retinal_image = False
    elif normalized_upload_type:
        raise HTTPException(
            status_code=400,
            detail="uploadType must be either 'retinal_image' or 'document'",
        )
    else:
        retinal_hint = any(
            token in report_type_lower
            for token in ("retinal", "fundus", "screening")
        )
        is_retinal_image = content_type.startswith("image/") and retinal_hint

    if is_retinal_image and content_type not in {"image/jpeg", "image/jpg", "image/png"}:
        raise HTTPException(
            status_code=400,
            detail="Retinal screening requires a JPEG or PNG fundus image",
        )

    # Keep the current upload validation, file-size policy, and GridFS storage.
    file_id = upload_file_to_gridfs(file)
    db = get_db()
    now = datetime.utcnow()
    patient_id = current_user["_id"]

    if is_retinal_image:
        prediction_doc = {
            "patientId": patient_id,
            "fileId": file_id,
            "fileName": file.filename or "retinal-fundus-image.jpg",
            "contentType": content_type or "image/jpeg",
            "source": "PatientUpload",
            "status": "Pending",
            "stage": None,
            "diagnosis": None,
            "confidence": None,
            "riskScore": None,
            "riskLevel": None,
            "predictedGrade": None,
            "probabilities": None,
            "imageCalibratedProbabilities": None,
            "clinicalProbabilities": None,
            "inferenceMode": None,
            "modelVersion": None,
            "findings": [],
            "recommendations": [],
            "gradCam": None,
            "date": now.strftime("%Y-%m-%d"),
            "created_at": now,
            "updated_at": now,
        }
        inserted = db["predictions"].insert_one(prediction_doc)
        prediction_id = str(inserted.inserted_id)
        prediction_filter = {
            "_id": inserted.inserted_id,
            "patientId": patient_id,
        }

        try:
            db["predictions"].update_one(
                prediction_filter,
                {"$set": {"status": "Processing", "updated_at": datetime.utcnow()}},
            )

            # Retrieve the just-uploaded file from GridFS. The patient route is
            # authenticated and this file ID was created by this same request.
            grid_out, stored_filename, stored_content_type = get_file_from_gridfs(file_id)
            image_bytes = grid_out.read()
            if not image_bytes:
                raise ValueError("Stored retinal image is empty")

            clinical_data = _available_brset_clinical_data(db, current_user)

            # Lazy import keeps non-screening API startup independent of model
            # initialization. The service verifies model hashes on first use.
            from dr_model_service import predict_retinal_image

            model_result = predict_retinal_image(
                image_bytes,
                clinical_data=clinical_data,
            )

            stage = str(model_result["class_name"])
            confidence_percent = str(model_result["confidence_percent"])
            completed_at = datetime.utcnow()

            update_result = db["predictions"].update_one(
                prediction_filter,
                {
                    "$set": {
                        "status": "Completed",
                        "stage": stage,
                        "diagnosis": stage,
                        "predictedGrade": int(model_result["predicted_grade"]),
                        # Frontend expects percentage units, e.g. "43.15%".
                        "confidence": confidence_percent,
                        "riskScore": None,
                        "riskLevel": None,
                        "probabilities": model_result["probabilities"],
                        "imageCalibratedProbabilities": model_result[
                            "image_calibrated_probabilities"
                        ],
                        "clinicalProbabilities": model_result[
                            "clinical_probabilities"
                        ],
                        "inferenceMode": model_result["mode"],
                        "modelVersion": model_result["model_version"],
                        "clinicalFieldsUsed": sorted((clinical_data or {}).keys()),
                        # The classifier does not produce lesion findings or Grad-CAM.
                        "findings": [],
                        "recommendations": _brset_screening_recommendations(stage),
                        "recommendationSource": "application_stage_guidance",
                        "gradCam": None,
                        "processingError": None,
                        "completed_at": completed_at,
                        "updated_at": completed_at,
                    }
                },
            )
            if update_result.matched_count != 1:
                raise RuntimeError("Prediction record could not be updated after inference")

            status = "Completed"
            message = "Retinal screening completed successfully"

        except Exception:
            logger.exception(
                "BRSET V3 inference failed for prediction %s",
                prediction_id,
            )
            db["predictions"].update_one(
                prediction_filter,
                {
                    "$set": {
                        "status": "Failed",
                        "processingError": "The retinal image could not be processed. Please try another image.",
                        "updated_at": datetime.utcnow(),
                    }
                },
            )
            status = "Failed"
            message = "Retinal image uploaded, but screening could not be completed"

        return {
            "message": message,
            "predictionId": prediction_id,
            "status": status,
            "type": "retinal_image",
        }

    # Ordinary document uploads keep the existing reports collection contract.
    report_doc = {
        "reportType": reportType,
        "description": description,
        "patientId": patient_id,
        "uploadedByUserId": patient_id,
        "uploaderRole": "Patient",
        "fileName": file.filename,
        "fileId": file_id,
        "uploadDate": now.strftime("%Y-%m-%d"),
        "created_at": now,
        "updated_at": now,
        "status": "Completed",
    }
    result = db["reports"].insert_one(report_doc)
    return {
        "message": "Document uploaded successfully",
        "reportId": str(result.inserted_id),
        "type": "document",
    }

'''


def normalize_package_name(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or stripped.startswith(("-", ".")):
        return None
    match = re.match(r"^([A-Za-z0-9_.-]+)", stripped)
    if not match:
        return None
    return match.group(1).lower().replace("_", "-")


def patch_patient_source(source: str) -> str:
    if "def _available_brset_clinical_data" in source:
        raise RuntimeError("patient.py already contains the BRSET integration helper; refusing to patch twice")

    source = source.replace(
        "import math\n",
        "import math\nimport logging\n",
        1,
    )

    old_storage_import = "from storage import upload_file_to_gridfs"
    new_storage_import = "from storage import get_file_from_gridfs, upload_file_to_gridfs"
    if old_storage_import not in source:
        raise RuntimeError("Could not find the expected storage import in routers/patient.py")
    source = source.replace(old_storage_import, new_storage_import, 1)

    router_marker = "router = APIRouter("
    if router_marker not in source:
        raise RuntimeError("Could not find the patient router declaration")
    if "logger = logging.getLogger(__name__)" not in source:
        source = source.replace(
            router_marker,
            "logger = logging.getLogger(__name__)\n\n\n" + router_marker,
            1,
        )

    phase_marker = "# ─── Phase 7: Patient document upload / retinal-screening submission"
    if phase_marker not in source:
        raise RuntimeError("Could not find the Phase 7 upload section marker")
    source = source.replace(phase_marker, HELPERS + phase_marker, 1)

    route_marker = '@router.post("/upload")\ndef patient_upload_report('
    route_start = source.find(route_marker)
    if route_start < 0:
        raise RuntimeError("Could not find the current patient upload route")

    # Use the actual next endpoint as the boundary. Some project snapshots have
    # mojibake in the decorative section-heading dashes, so matching the heading
    # text itself is not reliable. Keep the section title but normalize it.
    reports_route_marker = '@router.get("/reports")'
    reports_route_start = source.find(reports_route_marker, route_start + len(route_marker))
    if reports_route_start < 0:
        raise RuntimeError('Could not find the existing @router.get("/reports") endpoint after upload route')

    between_routes = source[route_start:reports_route_start]
    if "Patient Reports" not in between_routes:
        raise RuntimeError("The expected Patient Reports section is not between upload and reports routes")
    route_body_region = source[route_start + len(route_marker):reports_route_start]
    if re.search(r"(?m)^[ \t]*@router\.", route_body_region):
        raise RuntimeError("Found another router endpoint before /reports; refusing to replace an uncertain region")

    reports_heading = "# ─── Patient Reports ─────────────────────────────────────────────\n"
    source = source[:route_start] + ROUTE + "\n\n" + reports_heading + source[reports_route_start:]
    ast.parse(source, filename="routers/patient.py")
    return source


def patch_requirements(source: str) -> str:
    lines = source.splitlines()
    rewritten: list[str] = []
    seen: set[str] = set()

    for line in lines:
        package = normalize_package_name(line)
        if package in MODEL_REQUIREMENTS:
            if package not in seen:
                rewritten.append(MODEL_REQUIREMENTS[package])
                seen.add(package)
            # Drop duplicate or differently pinned entries for these packages.
            continue
        rewritten.append(line)

    missing = [
        pinned for package, pinned in MODEL_REQUIREMENTS.items()
        if package not in seen
    ]
    if missing:
        rewritten.extend(["", "# BRSET V3 ONNX + clinical inference runtime", *missing])
    return "\n".join(rewritten).rstrip() + "\n"


def backup_file(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = path.with_name(f"{path.name}.before_brset_v3_{stamp}.bak")
    shutil.copy2(path, backup)
    return backup


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safely patch the existing EyeCare patient upload route for BRSET V3 inference."
    )
    parser.add_argument(
        "--backend-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Path to the backend directory (defaults to this script's directory).",
    )
    args = parser.parse_args()

    backend_dir = args.backend_dir.resolve()
    patient_path = backend_dir / "routers" / "patient.py"
    requirements_path = backend_dir / "requirements.txt"

    if not patient_path.is_file():
        raise FileNotFoundError(patient_path)
    if not requirements_path.is_file():
        raise FileNotFoundError(requirements_path)

    original_patient = patient_path.read_text(encoding="utf-8")
    original_requirements = requirements_path.read_text(encoding="utf-8")

    patched_patient = patch_patient_source(original_patient)
    patched_requirements = patch_requirements(original_requirements)

    # Validate both outputs before touching project files.
    ast.parse(patched_patient, filename=str(patient_path))

    patient_backup = backup_file(patient_path)
    requirements_backup = backup_file(requirements_path)

    try:
        patient_path.write_text(patched_patient, encoding="utf-8", newline="\n")
        requirements_path.write_text(patched_requirements, encoding="utf-8", newline="\n")
    except Exception:
        shutil.copy2(patient_backup, patient_path)
        shutil.copy2(requirements_backup, requirements_path)
        raise

    print("BRSET V3 patient-upload integration patch applied.")
    print(f"Updated: {patient_path}")
    print(f"Backup:  {patient_backup}")
    print(f"Updated: {requirements_path}")
    print(f"Backup:  {requirements_backup}")
    print("Python syntax validation passed for routers/patient.py.")
    print("Existing document-upload behavior and patient prediction route were retained.")
    print("Retinal uploads now run inference and update their existing prediction record.")


if __name__ == "__main__":
    main()
