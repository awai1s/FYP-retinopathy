from __future__ import annotations

import hashlib
import importlib
from importlib import metadata
from pathlib import Path
import subprocess
import sys
import traceback

EXPECTED_ONNX_SHA256 = "1f9d55e4c03a6418792e1db78405fcc462d4d0c82b03b5b35959ac4d0f24eb14"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_version(distribution: str) -> str:
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return "NOT INSTALLED"


def main() -> int:
    backend_dir = Path(__file__).resolve().parent
    project_root = backend_dir.parent
    model_dir = project_root / "BRSET_LateFusion_V3_Integration_Package"
    onnx_path = model_dir / "models" / "best_model_stage2.onnx"

    print("=" * 76)
    print("EYECARE AI - BACKEND ONNX RUNTIME READINESS CHECK")
    print("=" * 76)
    print(f"Python:       {sys.version.split()[0]}")
    print(f"Executable:   {sys.executable}")
    print(f"Backend:      {backend_dir}")
    print(f"ONNX model:   {onnx_path}")

    print("\n[1] REQUIRED BACKEND IMPORTS")
    print("-" * 76)
    modules = {
        "numpy": "numpy",
        "onnxruntime": "onnxruntime",
        "FastAPI": "fastapi",
        "PyMongo": "pymongo",
        "GridFS": "gridfs",
        "Pillow": "PIL",
        "OpenCV": "cv2",
    }
    import_failures: list[str] = []
    for label, module_name in modules.items():
        try:
            module = importlib.import_module(module_name)
            version = getattr(module, "__version__", "available")
            print(f"[OK]   {label:18} {version}")
        except Exception as exc:  # noqa: BLE001
            import_failures.append(label)
            print(f"[FAIL] {label:18} {type(exc).__name__}: {exc}")

    print("\n[2] DISTRIBUTION VERSIONS")
    print("-" * 76)
    for label, distribution in [
        ("NumPy", "numpy"),
        ("ONNX Runtime", "onnxruntime"),
        ("FastAPI", "fastapi"),
        ("PyMongo", "pymongo"),
        ("Pillow", "Pillow"),
        ("opencv-python", "opencv-python"),
        ("opencv-python-headless", "opencv-python-headless"),
    ]:
        print(f"{label:24} {package_version(distribution)}")

    print("\n[3] PIP DEPENDENCY CHECK")
    print("-" * 76)
    check = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        capture_output=True,
        text=True,
        check=False,
    )
    print((check.stdout or check.stderr).strip() or "No pip output.")

    print("\n[4] ONNX ARTIFACT INTEGRITY")
    print("-" * 76)
    if not onnx_path.is_file():
        print("[FAIL] ONNX model file not found.")
        return 1
    actual_hash = sha256_file(onnx_path)
    print(f"File size:          {onnx_path.stat().st_size:,} bytes")
    print(f"Expected SHA-256:   {EXPECTED_ONNX_SHA256}")
    print(f"Actual SHA-256:     {actual_hash}")
    if actual_hash != EXPECTED_ONNX_SHA256:
        print("[FAIL] ONNX hash differs from the validated export.")
        return 1
    print("[OK] ONNX hash matches the locally parity-tested artifact.")

    print("\n[5] ONNX RUNTIME CPU INFERENCE SMOKE TEST")
    print("-" * 76)
    try:
        import numpy as np
        import onnxruntime as ort

        available = ort.get_available_providers()
        print(f"Available providers: {available}")
        if "CPUExecutionProvider" not in available:
            print("[FAIL] CPUExecutionProvider is unavailable.")
            return 1

        session = ort.InferenceSession(
            str(onnx_path),
            providers=["CPUExecutionProvider"],
        )
        input_meta = session.get_inputs()[0]
        output_meta = session.get_outputs()[0]
        print(f"Input:  {input_meta.name} {input_meta.type} {input_meta.shape}")
        print(f"Output: {output_meta.name} {output_meta.type} {output_meta.shape}")
        print(f"Session providers: {session.get_providers()}")

        dummy = np.zeros((1, 3, 224, 224), dtype=np.float32)
        output = session.run([output_meta.name], {input_meta.name: dummy})[0]
        if output.shape != (1, 5):
            raise RuntimeError(f"Unexpected output shape: {output.shape}")
        if not np.isfinite(output).all():
            raise RuntimeError("ONNX Runtime returned non-finite logits.")
        print(f"[OK] Dummy inference output shape: {output.shape}")
        print("[OK] All five logits are finite.")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] ONNX Runtime smoke test: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1

    if import_failures:
        print("\n[WARNING] One or more backend imports failed:", ", ".join(import_failures))
        print("Resolve these before adding the inference service to FastAPI.")
        return 1
    if check.returncode != 0:
        print("\n[WARNING] pip check reported dependency issues.")
        return 1

    print("\n" + "=" * 76)
    print("BACKEND ONNX RUNTIME READINESS CHECK PASSED")
    print("No application source files, MongoDB records, or model artifacts were modified.")
    print("=" * 76)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
