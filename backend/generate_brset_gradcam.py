"""Generate a Grad-CAM explanation for the BRSET V3 EfficientNet-B3 image branch.

Run with the existing PyTorch/Torchvision environment. This script does not
modify model weights, prediction records, the backend venv, or the application.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import torch
import torchvision.transforms as T
from PIL import Image


CLASS_NAMES = [
    "No DR",
    "Mild DR",
    "Moderate DR",
    "Severe DR",
    "Proliferative DR",
]


def parse_args() -> argparse.Namespace:
    script_dir = Path(__file__).resolve().parent
    package_dir = script_dir.parent / "BRSET_LateFusion_V3_Integration_Package"
    default_image = package_dir / "Test images" / "10_left.jpeg"

    parser = argparse.ArgumentParser(
        description="Generate a Grad-CAM overlay using the original BRSET V3 image model."
    )
    parser.add_argument(
        "--image",
        type=Path,
        default=default_image,
        help=f"Retinal image path (default: {default_image})",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=script_dir / "gradcam_test",
        help="Directory where overlay, heatmap, and metadata are saved.",
    )
    parser.add_argument(
        "--target-grade",
        type=int,
        choices=range(5),
        default=None,
        help="Optional class index 0-4 to explain. Default: image-branch argmax.",
    )
    parser.add_argument(
        "--package-dir",
        type=Path,
        default=package_dir,
        help="BRSET_LateFusion_V3_Integration_Package directory.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    image_path = args.image.expanduser().resolve()
    package_dir = args.package_dir.expanduser().resolve()
    output_dir = args.output_dir.expanduser().resolve()

    if not image_path.is_file():
        raise FileNotFoundError(f"Input retinal image does not exist: {image_path}")
    predictor_module = package_dir / "predict_dr.py"
    if not predictor_module.is_file():
        raise FileNotFoundError(f"Original predictor not found: {predictor_module}")
    checkpoint = package_dir / "models" / "best_model_stage2.pth"
    if not checkpoint.is_file():
        raise FileNotFoundError(f"EfficientNet-B3 checkpoint not found: {checkpoint}")

    # Import the exact predictor implementation delivered with BRSET V3.
    sys.path.insert(0, str(package_dir))
    from predict_dr import DRPredictor  # noqa: E402

    print("=" * 68)
    print("BRSET V3 — GRAD-CAM VALIDATION")
    print("=" * 68)
    print(f"Image:       {image_path}")
    print(f"Package:     {package_dir}")
    print(f"Checkpoint:  {checkpoint}")
    print(f"PyTorch:     {torch.__version__}")
    print(f"Torchvision: {__import__('torchvision').__version__}")
    print("Device:      CPU (separate explainability environment)")

    predictor = DRPredictor(models_dir=str(package_dir / "models"))

    # The BRSET checkpoint is a trusted, locally supplied project artifact.
    # PyTorch 2.6+ defaults torch.load(..., weights_only=True), which rejects
    # a NumPy scalar stored in this checkpoint's metadata. The original BRSET
    # predictor expects the trusted full checkpoint format. Set weights_only=False
    # only for this local checkpoint load, then immediately restore torch.load.
    # Do not use this setting for checkpoints from unknown/untrusted sources.
    original_torch_load = torch.load

    def load_trusted_brset_checkpoint(*load_args, **load_kwargs):
        load_kwargs.setdefault("weights_only", False)
        return original_torch_load(*load_args, **load_kwargs)

    torch.load = load_trusted_brset_checkpoint
    try:
        # Original predictor preprocessing and reference inference. It lazily
        # loads the same checkpoint using strict=True.
        reference_probs = predictor.extract_image_probabilities(str(image_path))
        model, device = predictor._get_image_model()
    finally:
        torch.load = original_torch_load

    model.eval()

    # Reproduce the exact tensor transform from DRPredictor.extract_image_probabilities.
    processed_rgb = predictor.preprocess_image(str(image_path))
    transform = T.Compose(
        [
            T.ToPILImage(),
            T.ToTensor(),
            T.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225],
            ),
        ]
    )
    input_tensor = transform(processed_rgb).unsqueeze(0).to(device)

    # The final EfficientNet-B3 feature block is the last convolutional feature map.
    target_layer = model.features[-1]
    captured: dict[str, torch.Tensor] = {}

    def capture_activations(_module, _inputs, output):
        if not isinstance(output, torch.Tensor):
            raise TypeError("Grad-CAM target layer did not return a tensor.")
        captured["activation"] = output

    hook_handle = target_layer.register_forward_hook(capture_activations)
    try:
        model.zero_grad(set_to_none=True)
        with torch.enable_grad():
            logits = model(input_tensor)
            if logits.ndim != 2 or logits.shape[0] != 1 or logits.shape[1] != 5:
                raise RuntimeError(f"Unexpected model output shape: {tuple(logits.shape)}")
            if "activation" not in captured:
                raise RuntimeError("Grad-CAM target layer did not capture an activation.")

            activation = captured["activation"]
            image_branch_grade = int(torch.argmax(logits, dim=1).item())
            target_grade = (
                int(args.target_grade)
                if args.target_grade is not None
                else image_branch_grade
            )
            target_score = logits[0, target_grade]
            gradients = torch.autograd.grad(
                outputs=target_score,
                inputs=activation,
                retain_graph=False,
                create_graph=False,
            )[0]
    finally:
        hook_handle.remove()

    # Verify that the manual forward pass used for Grad-CAM matches the original
    # predictor's probabilities. A mismatch means we must not use this heatmap.
    with torch.no_grad():
        gradcam_forward_probs = torch.softmax(logits.detach(), dim=1).cpu().numpy()[0]
    max_probability_difference = float(
        np.max(np.abs(reference_probs.astype(np.float64) - gradcam_forward_probs.astype(np.float64)))
    )
    if max_probability_difference > 1e-4:
        raise RuntimeError(
            "Grad-CAM forward pass does not match the original predictor "
            f"(max probability difference={max_probability_difference:.8f})."
        )

    # Standard Grad-CAM: spatially average gradients, weight feature maps, ReLU.
    channel_weights = gradients.mean(dim=(2, 3), keepdim=True)
    cam = torch.relu((channel_weights * activation).sum(dim=1)).squeeze(0)
    cam_np = cam.detach().cpu().numpy().astype(np.float32)
    cam_np -= float(cam_np.min())
    cam_max = float(cam_np.max())
    if not np.isfinite(cam_max) or cam_max <= 1e-8:
        raise RuntimeError("Grad-CAM produced an empty/near-zero map; no overlay was saved.")
    cam_np /= cam_max

    # Use the original RGB image as the visual background; the model still sees
    # its exact CLAHE + resize + ImageNet-normalized input above.
    with Image.open(image_path) as source_image:
        original_rgb = np.asarray(source_image.convert("RGB"), dtype=np.uint8)
    original_height, original_width = original_rgb.shape[:2]
    cam_full = cv2.resize(
        cam_np, (original_width, original_height), interpolation=cv2.INTER_LINEAR
    )
    cam_full = np.clip(cam_full, 0.0, 1.0)
    heatmap_bgr = cv2.applyColorMap(
        np.uint8(np.round(cam_full * 255.0)), cv2.COLORMAP_JET
    )
    heatmap_rgb = cv2.cvtColor(heatmap_bgr, cv2.COLOR_BGR2RGB)
    overlay_rgb = cv2.addWeighted(original_rgb, 0.58, heatmap_rgb, 0.42, 0)

    output_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in image_path.stem)
    overlay_path = output_dir / f"{safe_stem}_gradcam_overlay.png"
    heatmap_path = output_dir / f"{safe_stem}_gradcam_heatmap.png"
    metadata_path = output_dir / f"{safe_stem}_gradcam_metadata.json"

    Image.fromarray(overlay_rgb).save(overlay_path)
    Image.fromarray(heatmap_rgb).save(heatmap_path)

    class_probabilities = {
        CLASS_NAMES[i]: float(reference_probs[i]) for i in range(5)
    }
    metadata = {
        "method": "Grad-CAM",
        "model": "BRSET Late Fusion V3 image branch — EfficientNet-B3",
        "target_layer": "features[-1]",
        "target_grade": target_grade,
        "target_class": CLASS_NAMES[target_grade],
        "image_branch_argmax_grade": image_branch_grade,
        "image_branch_argmax_class": CLASS_NAMES[image_branch_grade],
        "image_branch_probabilities": class_probabilities,
        "gradcam_forward_max_probability_difference": max_probability_difference,
        "source_image": str(image_path),
        "overlay_file": str(overlay_path),
        "heatmap_file": str(heatmap_path),
        "interpretation_note": (
            "This visualization highlights image regions that influenced the selected "
            "EfficientNet-B3 class score. It is not lesion segmentation, a clinical finding, "
            "or an explanation of the CatBoost clinical branch."
        ),
    }
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    print("\nImage-branch probabilities:")
    for class_name, probability in class_probabilities.items():
        print(f"  {class_name:<22} {probability * 100:6.2f}%")
    print(f"\nImage branch predicted class: {CLASS_NAMES[image_branch_grade]}")
    print(f"Grad-CAM target class:       {CLASS_NAMES[target_grade]} (grade {target_grade})")
    print(f"Max probability difference:  {max_probability_difference:.8f}")
    print("\nSaved outputs:")
    print(f"  Overlay:  {overlay_path}")
    print(f"  Heatmap:  {heatmap_path}")
    print(f"  Metadata: {metadata_path}")
    print("\nGrad-CAM generation and prediction-parity check passed.")
    print("Note: Grad-CAM explains the image branch only, not the clinical CatBoost branch.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
