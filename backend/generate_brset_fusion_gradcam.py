"""Generate a fusion-aware Grad-CAM for BRSET Late Fusion V3.

This explains the selected final V3 class probability with the clinical branch
held fixed. The original checkpoint, predictor, ONNX service, MongoDB and app
are not modified.

Run using the trusted local BRSET model environment (PyTorch + torchvision).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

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
    parser = argparse.ArgumentParser(
        description=(
            "Generate a fusion-aware Grad-CAM for a BRSET V3 final class score, "
            "holding the recorded CatBoost clinical probabilities fixed."
        )
    )
    parser.add_argument("--image", type=Path, required=True, help="Original retinal image")
    parser.add_argument(
        "--clinical-probabilities-json", type=Path, required=True,
        help="JSON file containing clinical_probabilities and optional expected_final_probabilities",
    )
    parser.add_argument(
        "--target-grade", type=int, choices=range(5), default=None,
        help="Class to explain; defaults to the reconstructed final V3 prediction.",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=script_dir / "gradcam_test" / "fusion_aware",
    )
    parser.add_argument("--package-dir", type=Path, default=package_dir)
    parser.add_argument(
        "--max-db-probability-difference", type=float, default=5e-5,
        help="Maximum allowed difference from rounded MongoDB probabilities (default 0.00005).",
    )
    return parser.parse_args()


def load_probability_map(raw: Any, field_name: str) -> np.ndarray:
    if not isinstance(raw, dict):
        raise ValueError(f"'{field_name}' must be a JSON object keyed by the five class names")
    missing = [name for name in CLASS_NAMES if name not in raw]
    if missing:
        raise ValueError(f"'{field_name}' is missing classes: {missing}")
    values = np.asarray([raw[name] for name in CLASS_NAMES], dtype=np.float64)
    if values.shape != (5,) or not np.isfinite(values).all() or (values < 0).any():
        raise ValueError(f"'{field_name}' contains invalid probabilities")
    total = float(values.sum())
    if total <= 0 or abs(total - 1.0) > 1e-3:
        raise ValueError(f"'{field_name}' must sum to 1 (got {total:.8f})")
    return values / total


def main() -> int:
    args = parse_args()
    image_path = args.image.expanduser().resolve()
    package_dir = args.package_dir.expanduser().resolve()
    clinical_json_path = args.clinical_probabilities_json.expanduser().resolve()
    output_dir = args.output_dir.expanduser().resolve()

    if not image_path.is_file():
        raise FileNotFoundError(f"Input retinal image does not exist: {image_path}")
    if not clinical_json_path.is_file():
        raise FileNotFoundError(f"Clinical probabilities JSON not found: {clinical_json_path}")
    if not (package_dir / "predict_dr.py").is_file():
        raise FileNotFoundError(f"Original BRSET predictor not found in: {package_dir}")
    checkpoint = package_dir / "models" / "best_model_stage2.pth"
    if not checkpoint.is_file():
        raise FileNotFoundError(f"EfficientNet checkpoint not found: {checkpoint}")

    payload = json.loads(clinical_json_path.read_text(encoding="utf-8"))
    clinical_probabilities = load_probability_map(
        payload.get("clinical_probabilities"), "clinical_probabilities"
    )
    expected_final = None
    if payload.get("expected_final_probabilities") is not None:
        expected_final = load_probability_map(
            payload["expected_final_probabilities"], "expected_final_probabilities"
        )
    expected_grade = payload.get("expected_predicted_grade")

    sys.path.insert(0, str(package_dir))
    from predict_dr import DRPredictor  # noqa: E402

    print("=" * 72)
    print("BRSET V3 — FUSION-AWARE GRAD-CAM VALIDATION")
    print("=" * 72)
    print(f"Image:       {image_path}")
    print(f"Package:     {package_dir}")
    print(f"Checkpoint:  {checkpoint}")
    print(f"PyTorch:     {torch.__version__}")
    print(f"Torchvision: {__import__('torchvision').__version__}")
    print("Device:      CPU (separate explainability environment)")

    predictor = DRPredictor(models_dir=str(package_dir / "models"))

    # This is the locally supplied BRSET project checkpoint, previously
    # SHA-256 verified. Use the checkpoint format expected by its source loader.
    original_torch_load = torch.load

    def load_trusted_project_checkpoint(*load_args, **load_kwargs):
        load_kwargs.setdefault("weights_only", False)
        return original_torch_load(*load_args, **load_kwargs)

    torch.load = load_trusted_project_checkpoint
    try:
        raw_reference_probabilities = predictor.extract_image_probabilities(str(image_path))
        model, device = predictor._get_image_model()
    finally:
        torch.load = original_torch_load

    model.eval()
    config = predictor.config
    if config.get("version") != "V3" or config.get("class_names") != CLASS_NAMES:
        raise RuntimeError("Expected the verified BRSET V3 calibration configuration")

    ec_weights = np.asarray(config["step1_ec_calibration"]["weights"], dtype=np.float64)
    fusion_alpha = float(config["step2_fusion"]["alpha_fuse"])
    post_weights = np.asarray(config["step3_post_boost"]["post_weights"], dtype=np.float64)
    if ec_weights.shape != (5,) or post_weights.shape != (5,) or not 0 <= fusion_alpha <= 1:
        raise RuntimeError("Unexpected V3 calibration dimensions or fusion coefficient")

    # Match DRPredictor.extract_image_probabilities exactly.
    processed_rgb = predictor.preprocess_image(str(image_path))
    transform = T.Compose([
        T.ToPILImage(),
        T.ToTensor(),
        T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
    ])
    input_tensor = transform(processed_rgb).unsqueeze(0).to(device)

    captured: dict[str, torch.Tensor] = {}
    target_layer = model.features[-1]

    def capture_activation(_module, _inputs, output):
        if not isinstance(output, torch.Tensor):
            raise TypeError("EfficientNet final feature layer did not return a tensor")
        captured["activation"] = output

    hook = target_layer.register_forward_hook(capture_activation)
    try:
        model.zero_grad(set_to_none=True)
        with torch.enable_grad():
            logits = model(input_tensor)
            if logits.shape != (1, 5) or "activation" not in captured:
                raise RuntimeError("Unexpected model output or missing Grad-CAM activation")

            raw_image_probs_t = torch.softmax(logits, dim=1)[0]
            ec_weights_t = torch.as_tensor(ec_weights, dtype=raw_image_probs_t.dtype, device=device)
            clinical_probs_t = torch.as_tensor(
                clinical_probabilities, dtype=raw_image_probs_t.dtype, device=device
            )
            post_weights_t = torch.as_tensor(
                post_weights, dtype=raw_image_probs_t.dtype, device=device
            )

            # Differentiable reproduction of BRSET V3:
            # raw image softmax -> empirical calibration -> 94/6 fusion
            # with fixed clinical probabilities -> post-boost -> normalization.
            image_ec_t = raw_image_probs_t * ec_weights_t
            image_ec_t = image_ec_t / image_ec_t.sum()
            fused_t = fusion_alpha * image_ec_t + (1.0 - fusion_alpha) * clinical_probs_t
            boosted_t = fused_t * post_weights_t
            final_probs_t = boosted_t / boosted_t.sum()

            final_probs_np = final_probs_t.detach().cpu().numpy().astype(np.float64)
            reconstructed_grade = int(np.argmax(final_probs_np))
            target_grade = (
                int(args.target_grade) if args.target_grade is not None else reconstructed_grade
            )
            target_score = final_probs_t[target_grade]
            gradients = torch.autograd.grad(
                outputs=target_score,
                inputs=captured["activation"],
                retain_graph=False,
                create_graph=False,
            )[0]
    finally:
        hook.remove()

    with torch.no_grad():
        raw_cam_forward = torch.softmax(logits.detach(), dim=1)[0].cpu().numpy().astype(np.float64)
    raw_probability_difference = float(
        np.max(np.abs(raw_reference_probabilities.astype(np.float64) - raw_cam_forward))
    )
    if raw_probability_difference > 1e-4:
        raise RuntimeError(
            "Grad-CAM image forward differs from original predictor: "
            f"{raw_probability_difference:.8f}"
        )

    final_probability_difference = None
    if expected_final is not None:
        final_probability_difference = float(np.max(np.abs(final_probs_np - expected_final)))
        if final_probability_difference > args.max_db_probability_difference:
            raise RuntimeError(
                "Reconstructed V3 fusion probabilities differ from the rounded MongoDB values: "
                f"{final_probability_difference:.8f} > {args.max_db_probability_difference:.8f}. "
                "Check that the clinical probabilities and screening image belong to the same record."
            )
    if expected_grade is not None and int(expected_grade) != reconstructed_grade:
        raise RuntimeError(
            f"Reconstructed grade {reconstructed_grade} does not match MongoDB grade {expected_grade}"
        )

    activation = captured["activation"]
    channel_weights = gradients.mean(dim=(2, 3), keepdim=True)
    cam = torch.relu((channel_weights * activation).sum(dim=1)).squeeze(0)
    cam_np = cam.detach().cpu().numpy().astype(np.float32)
    cam_np -= float(cam_np.min())
    maximum = float(cam_np.max())
    if not np.isfinite(maximum) or maximum <= 1e-8:
        raise RuntimeError("Fusion-aware Grad-CAM produced an empty or near-zero map")
    cam_np /= maximum

    with Image.open(image_path) as source:
        original_rgb = np.asarray(source.convert("RGB"), dtype=np.uint8)
    height, width = original_rgb.shape[:2]
    cam_full = np.clip(
        cv2.resize(cam_np, (width, height), interpolation=cv2.INTER_LINEAR), 0.0, 1.0
    )
    heatmap_rgb = cv2.cvtColor(
        cv2.applyColorMap(np.uint8(np.round(cam_full * 255)), cv2.COLORMAP_JET),
        cv2.COLOR_BGR2RGB,
    )
    overlay_rgb = cv2.addWeighted(original_rgb, 0.58, heatmap_rgb, 0.42, 0)

    output_dir.mkdir(parents=True, exist_ok=True)
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in image_path.stem)
    overlay_path = output_dir / f"{stem}_fusion_gradcam_overlay.png"
    heatmap_path = output_dir / f"{stem}_fusion_gradcam_heatmap.png"
    metadata_path = output_dir / f"{stem}_fusion_gradcam_metadata.json"
    Image.fromarray(overlay_rgb).save(overlay_path)
    Image.fromarray(heatmap_rgb).save(heatmap_path)

    raw_probs_np = raw_cam_forward
    ec_probs_np = image_ec_t.detach().cpu().numpy().astype(np.float64)
    fused_probs_np = fused_t.detach().cpu().numpy().astype(np.float64)
    metadata = {
        "method": "Fusion-aware Grad-CAM",
        "model": "BRSET Late Fusion V3 image branch — EfficientNet-B3",
        "target_layer": "features[-1]",
        "target_grade": target_grade,
        "target_class": CLASS_NAMES[target_grade],
        "reconstructed_final_predicted_grade": reconstructed_grade,
        "reconstructed_final_predicted_class": CLASS_NAMES[reconstructed_grade],
        "raw_image_probabilities": {CLASS_NAMES[i]: float(raw_probs_np[i]) for i in range(5)},
        "image_calibrated_probabilities": {CLASS_NAMES[i]: float(ec_probs_np[i]) for i in range(5)},
        "fixed_clinical_probabilities": {CLASS_NAMES[i]: float(clinical_probabilities[i]) for i in range(5)},
        "pre_boost_fused_probabilities": {CLASS_NAMES[i]: float(fused_probs_np[i]) for i in range(5)},
        "reconstructed_final_probabilities": {CLASS_NAMES[i]: float(final_probs_np[i]) for i in range(5)},
        "expected_mongodb_final_probabilities": (
            {CLASS_NAMES[i]: float(expected_final[i]) for i in range(5)} if expected_final is not None else None
        ),
        "max_raw_image_probability_difference_vs_original_predictor": raw_probability_difference,
        "max_final_probability_difference_vs_rounded_mongodb_record": final_probability_difference,
        "fusion_alpha_image_weight": fusion_alpha,
        "clinical_branch_held_fixed": True,
        "interpretation_note": (
            "This Grad-CAM differentiates the selected final V3 class probability through the "
            "image branch while holding the recorded CatBoost clinical probabilities fixed. "
            "It is an image-side, conditional explanation of the fused score, not a standalone "
            "explanation of CatBoost, lesion segmentation, or a clinical finding."
        ),
        "source_image": str(image_path),
        "clinical_probabilities_source_file": str(clinical_json_path),
        "overlay_file": str(overlay_path),
        "heatmap_file": str(heatmap_path),
    }
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    print("\nFixed clinical probabilities (CatBoost):")
    for i, name in enumerate(CLASS_NAMES):
        print(f"  {name:<22} {clinical_probabilities[i] * 100:6.2f}%")
    print("\nReconstructed final V3 probabilities:")
    for i, name in enumerate(CLASS_NAMES):
        print(f"  {name:<22} {final_probs_np[i] * 100:6.2f}%")
    print(f"\nFinal V3 predicted class: {CLASS_NAMES[reconstructed_grade]} (grade {reconstructed_grade})")
    print(f"Grad-CAM target class:   {CLASS_NAMES[target_grade]} (grade {target_grade})")
    print(f"Raw image probability parity difference: {raw_probability_difference:.8f}")
    if final_probability_difference is not None:
        print(f"MongoDB final probability difference:     {final_probability_difference:.8f}")
    print("\nSaved outputs:")
    print(f"  Overlay:  {overlay_path}")
    print(f"  Heatmap:  {heatmap_path}")
    print(f"  Metadata: {metadata_path}")
    print("\nFusion-aware Grad-CAM generation and parity checks passed.")
    print("Clinical probabilities were held fixed; only the image branch was differentiated.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
