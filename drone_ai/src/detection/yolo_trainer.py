"""YOLOv8 target & road detector training, inference, and Wave-2 auto-labeling."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Sequence, Union

import numpy as np
from PIL import Image, ImageDraw
import torch

from ..utils.config import PROJECT_ROOT


class TargetDetector:
    """Wrapper around Ultralytics YOLO for training, detection, and dataset auto-labeling."""

    def __init__(
        self,
        model_path: Optional[Union[str, Path]] = None,
        default_weights: str = "yolov8n.pt",
        model_instance: Optional[Any] = None,
    ) -> None:
        if model_instance is not None:
            self.model = model_instance
            self._predict_device: Optional[Union[str, int]] = None
        else:
            from ultralytics import YOLO

            weights = str(model_path) if model_path is not None else default_weights
            self.model = YOLO(weights)
            self._predict_device = 0 if torch.cuda.is_available() else "cpu"

    def train(
        self,
        data_yaml: Union[str, Path],
        epochs: int = 80,
        imgsz: int = 640,
        batch: int = 8,
        project: Union[str, Path] = PROJECT_ROOT / "data" / "models" / "yolo",
        name: str = "coastal_v1",
        patience: int = 20,
        device: Optional[Union[str, int]] = None,
        workers: int = 2,
    ) -> Path:
        """Train YOLO detector (GTX 1650 defaults: yolov8n, batch=8, imgsz=640)."""
        if device is None:
            device = 0 if torch.cuda.is_available() else "cpu"

        self.model.train(
            data=str(data_yaml),
            epochs=int(epochs),
            imgsz=int(imgsz),
            batch=int(batch),
            project=str(project),
            name=name,
            patience=int(patience),
            device=device,
            workers=int(workers),
            save=True,
            plots=True,
            exist_ok=True,
        )
        return Path(project) / name / "weights" / "best.pt"

    def detect(
        self,
        image: Union[np.ndarray, Image.Image, str, Path],
        conf_threshold: float = 0.4,
        imgsz: int = 640,
    ) -> List[Dict[str, Any]]:
        """Run detection on an image and return standardized box dictionaries."""
        predict_kwargs: Dict[str, Any] = {
            "conf": float(conf_threshold),
            "imgsz": int(imgsz),
            "verbose": False,
        }
        if self._predict_device is not None:
            predict_kwargs["device"] = self._predict_device
        results = self.model.predict(image, **predict_kwargs)
        names = getattr(self.model, "names", {})
        detections: List[Dict[str, Any]] = []

        for res in results:
            boxes = getattr(res, "boxes", None)
            if boxes is None:
                continue
            for box in boxes:
                xyxy = box.xyxy[0]
                if hasattr(xyxy, "cpu"):
                    xyxy = xyxy.cpu().numpy()
                x1, y1, x2, y2 = (float(v) for v in xyxy)
                conf_val = box.conf[0]
                cls_val = box.cls[0]
                conf = float(conf_val.item() if hasattr(conf_val, "item") else conf_val)
                cls_id = int(cls_val.item() if hasattr(cls_val, "item") else cls_val)
                cls_name = (
                    names[cls_id]
                    if isinstance(names, (dict, list, tuple)) and cls_id in (names if isinstance(names, dict) else range(len(names)))
                    else str(cls_id)
                )
                detections.append(
                    {
                        "bbox": (x1, y1, x2, y2),
                        "center": ((x1 + x2) * 0.5, (y1 + y2) * 0.5),
                        "confidence": conf,
                        "class": cls_id,
                        "class_name": cls_name,
                    }
                )
        return detections

    def autolabel_images(
        self,
        image_paths: Sequence[Union[str, Path]],
        output_dir: Union[str, Path],
        classes_file: Optional[Union[str, Path]] = None,
        conf_threshold: float = 0.35,
        imgsz: int = 640,
        save_annotated_previews: bool = False,
    ) -> Dict[str, Any]:
        """Auto-label remaining images in YOLO .txt format for Wave-2 quick review."""
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        previews_dir = out_dir / "_previews"
        if save_annotated_previews:
            previews_dir.mkdir(parents=True, exist_ok=True)

        if classes_file is not None and Path(classes_file).exists():
            shutil.copy2(classes_file, out_dir / "classes.txt")
        else:
            names = getattr(self.model, "names", {})
            if isinstance(names, dict) and names:
                ordered = [str(names[k]) for k in sorted(names.keys())]
                (out_dir / "classes.txt").write_text("\n".join(ordered) + "\n", encoding="utf-8")

        class_counts: Dict[str, int] = {}
        images_with_boxes = 0
        total_boxes = 0

        for raw_p in image_paths:
            img_path = Path(raw_p)
            if not img_path.exists():
                continue

            with Image.open(img_path) as im:
                rgb_im = im.convert("RGB")
                w_img, h_img = rgb_im.size
                detections = self.detect(rgb_im, conf_threshold=conf_threshold, imgsz=imgsz)

                shutil.copy2(img_path, out_dir / img_path.name)

                yolo_lines: List[str] = []
                for det in detections:
                    x1, y1, x2, y2 = det["bbox"]
                    bw = max(1e-4, min(1.0, (x2 - x1) / max(1.0, float(w_img))))
                    bh = max(1e-4, min(1.0, (y2 - y1) / max(1.0, float(h_img))))
                    cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / max(1.0, float(w_img))))
                    cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / max(1.0, float(h_img))))
                    cls_id = int(det["class"])
                    cls_name = str(det["class_name"])
                    yolo_lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
                    class_counts[cls_name] = class_counts.get(cls_name, 0) + 1
                    total_boxes += 1

                if yolo_lines:
                    images_with_boxes += 1
                (out_dir / f"{img_path.stem}.txt").write_text(
                    ("\n".join(yolo_lines) + "\n") if yolo_lines else "",
                    encoding="utf-8",
                )

                if save_annotated_previews:
                    prev_im = rgb_im.copy()
                    draw = ImageDraw.Draw(prev_im)
                    for det in detections:
                        x1, y1, x2, y2 = det["bbox"]
                        draw.rectangle([x1, y1, x2, y2], outline=(34, 197, 94), width=2)
                        draw.text(
                            (x1 + 2, max(0, y1 - 12)),
                            f"{det['class_name']} {det['confidence']:.2f}",
                            fill=(34, 197, 94),
                        )
                    prev_im.save(previews_dir / img_path.name)

        summary = {
            "total_images": len(image_paths),
            "images_with_detections": images_with_boxes,
            "total_boxes": total_boxes,
            "class_counts": class_counts,
            "output_dir": str(out_dir),
        }
        with (out_dir / "autolabel_summary.json").open("w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
        return summary
