
import sys
import importlib
from importlib import metadata

print("=" * 65)
print("EYECARE AI - LOCAL ML ENVIRONMENT CHECK")
print("=" * 65)

print(f"\nPython executable: {sys.executable}")
print(f"Python version:   {sys.version}")

packages = {
    "onnxruntime": "onnxruntime",
    "numpy": "numpy",
    "torch": "torch",
    "torchvision": "torchvision",
    "opencv-python": "cv2",
    "opencv-python-headless": "cv2",
    "Pillow": "PIL",
    "scikit-learn": "sklearn",
    "catboost": "catboost",
    "joblib": "joblib",
    "pandas": "pandas",
    "scipy": "scipy",
}

print("\nPACKAGE INFORMATION")
print("-" * 65)

checked_modules = set()

for package, module in packages.items():

    if module in checked_modules:
        continue

    checked_modules.add(module)

    try:
        version = metadata.version(package)
        print(f"{package:25} {version}")
    except metadata.PackageNotFoundError:
        print(f"{package:25} NOT INSTALLED")

print("\nIMPORT TESTS")
print("-" * 65)

for module in [
    "numpy",
    "onnxruntime",
    "torch",
    "torchvision",
    "cv2",
    "PIL",
    "sklearn",
    "catboost",
    "joblib",
]:

    try:
        imported = importlib.import_module(module)
        version = getattr(imported, "__version__", "Available")
        print(f"[OK]   {module:20} {version}")

    except Exception as error:
        print(f"[FAIL] {module:20} {type(error).__name__}: {error}")

print("\nONNX RUNTIME PROVIDERS")
print("-" * 65)

try:
    import onnxruntime as ort

    print("Version:", ort.__version__)
    print("Available providers:", ort.get_available_providers())

except Exception as error:
    print("ONNX Runtime error:", error)

print("\n" + "=" * 65)
print("ENVIRONMENT CHECK FINISHED")
print("=" * 65)
