from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from alchemyannotate.models.annotation import BoundingBox, ImageAnnotation
from alchemyannotate.utils.constants import ReviewStatus

# Per-image key holding the ReviewStatus value. Prefixed so it can't clash with other tools.
STATUS_KEY = "alchemyannotate_status"

# Marks an ignore region. Plain iscrowd annotations from other tools have a class and stay boxes.
IGNORE_KEY = "alchemyannotate_ignore"

# Keys this module reads and writes itself; everything else is carried through untouched
_TOP_KEYS = {"images", "annotations", "categories"}
_CATEGORY_KEYS = {"id", "name"}
_IMAGE_KEYS = {"id", "file_name", "width", "height", STATUS_KEY}
_ANNOTATION_KEYS = {"id", "image_id", "category_id", "bbox", "area", "segmentation", IGNORE_KEY}


def _extras(entry: dict, known: set[str]) -> dict:
    return {k: v for k, v in entry.items() if k not in known}


@dataclass
class CocoMetadata:
    """Parts of a COCO file that belong to no single photo."""

    top_level: dict = field(default_factory=dict)                # info, licenses, ...
    categories: dict[str, dict] = field(default_factory=dict)    # class name -> supercategory, ...


class CocoIO:
    """Read/write COCO JSON annotation format with polygon support."""

    @staticmethod
    def read_metadata(json_path: Path) -> CocoMetadata:
        if not json_path.exists():
            return CocoMetadata()
        return CocoIO.parse_metadata(json.loads(json_path.read_text(encoding="utf-8")))

    @staticmethod
    def parse_metadata(data: dict) -> CocoMetadata:
        return CocoMetadata(
            top_level=_extras(data, _TOP_KEYS),
            categories={
                cat["name"]: _extras(cat, _CATEGORY_KEYS) for cat in data.get("categories", [])
            },
        )

    @staticmethod
    def read_all(json_path: Path, class_list: list[str]) -> dict[str, ImageAnnotation]:
        """Read all annotations from a COCO JSON file."""
        if not json_path.exists():
            return {}

        return CocoIO.parse(json.loads(json_path.read_text(encoding="utf-8")), class_list)

    @staticmethod
    def parse(data: dict, class_list: list[str]) -> dict[str, ImageAnnotation]:
        """Read all annotations from the content of a COCO file."""
        # Build category map: id -> name
        cat_map: dict[int, str] = {}
        for cat in data.get("categories", []):
            cat_map[cat["id"]] = cat["name"]

        # Build image map: id -> {filename, width, height}
        img_map: dict[int, dict] = {}
        for img in data.get("images", []):
            img_map[img["id"]] = {
                "file_name": img["file_name"],
                "width": img.get("width", 0),
                "height": img.get("height", 0),
                "status": img.get(STATUS_KEY),
                "extra": _extras(img, _IMAGE_KEYS),
            }

        # Build annotations per image
        result: dict[str, ImageAnnotation] = {}
        for img_id, img_info in img_map.items():
            fname = img_info["file_name"]
            result[fname] = ImageAnnotation(
                image_filename=fname,
                image_width=img_info["width"],
                image_height=img_info["height"],
                checked_clean=img_info["status"] == ReviewStatus.CLEAN.value,
                draft=img_info["status"] == ReviewStatus.DRAFT.value,
                extra=img_info["extra"],
            )

        for ann in data.get("annotations", []):
            img_id = ann["image_id"]
            img_info = img_map.get(img_id)
            if not img_info:
                continue
            fname = img_info["file_name"]
            ignore = bool(ann.get(IGNORE_KEY))
            cat_name = "" if ignore else cat_map.get(ann["category_id"], "unknown")
            bbox = ann.get("bbox", [0, 0, 0, 0])  # COCO: [x, y, width, height]
            x, y, w, h = bbox[0], bbox[1], bbox[2], bbox[3]
            extra = _extras(ann, _ANNOTATION_KEYS)
            if ignore or not extra.get("iscrowd"):
                extra.pop("iscrowd", None)  # 0 is the default on write

            # Check for polygon segmentation
            segmentation = ann.get("segmentation", [])
            if isinstance(segmentation, list) and len(segmentation) == 1:
                flat = segmentation[0]
                if isinstance(flat, list) and len(flat) >= 6:
                    # Parse flat [x1, y1, x2, y2, ...] into [[x, y], ...]
                    points = [[flat[i], flat[i + 1]] for i in range(0, len(flat), 2)]
                    result[fname].boxes.append(BoundingBox(
                        class_name=cat_name,
                        xmin=x, ymin=y, xmax=x + w, ymax=y + h,
                        annotation_type="polygon",
                        points=points,
                        ignore=ignore,
                        extra=extra,
                    ))
                    continue

            # Masks the app can't edit (RLE, several parts) are shown as a box and kept as they are
            if isinstance(segmentation, dict) or any(segmentation or []):
                extra["segmentation"] = segmentation
                if "area" in ann:
                    extra["area"] = ann["area"]

            # Bbox annotation
            result[fname].boxes.append(BoundingBox(
                class_name=cat_name,
                xmin=x, ymin=y, xmax=x + w, ymax=y + h,
                annotation_type="bbox",
                ignore=ignore,
                extra=extra,
            ))

        for annotation in result.values():
            if annotation.objects:
                annotation.checked_clean = False

        # Update class_list with any classes found in the file
        for cat_name in cat_map.values():
            if cat_name not in class_list:
                class_list.append(cat_name)

        return result

    @staticmethod
    def write_all(
        annotations: dict[str, ImageAnnotation],
        json_path: Path,
        class_list: list[str],
        metadata: CocoMetadata | None = None,
        class_groups: dict[str, str] | None = None,
        ignore_for_every_class: bool = False,
    ) -> None:
        """Write all given photos, including those without boxes, to a COCO JSON file.

        class_groups become supercategories. COCO evaluation applies a crowd region only to
        its own class, so ignore_for_every_class writes each ignore region once per class.
        """
        metadata = metadata or CocoMetadata()
        class_groups = class_groups or {}

        def category(cat_id: int, name: str) -> dict:
            entry = {
                "id": cat_id, "name": name, "supercategory": "",
                **metadata.categories.get(name, {}),
            }
            if name in class_groups:
                entry["supercategory"] = class_groups[name]
            return entry

        # Build categories
        categories = []
        for i, name in enumerate(class_list):
            categories.append(category(i + 1, name))

        class_to_id = {name: i + 1 for i, name in enumerate(class_list)}

        # Build images and annotations
        images = []
        coco_anns = []
        ann_id = 1

        for img_id, (fname, annotation) in enumerate(sorted(annotations.items()), start=1):
            images.append({
                "id": img_id,
                "file_name": fname,
                "width": annotation.image_width,
                "height": annotation.image_height,
                STATUS_KEY: annotation.status.value,
                **annotation.extra,
            })

            entries = [(box, class_to_id.get(box.class_name, 0)) for box in annotation.objects]
            for region in annotation.ignore_regions:
                # The format demands a class, so borrow an existing one instead of adding one
                ids = list(class_to_id.values()) or [0]
                entries += [(region, i) for i in (ids if ignore_for_every_class else ids[:1])]

            for box, cat_id in entries:
                if cat_id == 0 and not box.ignore:
                    cat_id = class_to_id.get(box.class_name, 0)
                if cat_id == 0 and not box.ignore:
                    new_id = len(categories) + 1
                    categories.append(category(new_id, box.class_name))
                    class_to_id[box.class_name] = new_id
                    cat_id = new_id

                w = box.xmax - box.xmin
                h = box.ymax - box.ymin

                coco_ann = {
                    "id": ann_id,
                    "image_id": img_id,
                    "category_id": cat_id,
                    "bbox": [round(box.xmin, 2), round(box.ymin, 2), round(w, 2), round(h, 2)],
                    "area": round(w * h, 2),
                    "iscrowd": 0,
                }

                # Add polygon segmentation if present
                if box.annotation_type == "polygon" and box.points:
                    flat = []
                    for pt in box.points:
                        flat.extend([round(pt[0], 2), round(pt[1], 2)])
                    coco_ann["segmentation"] = [flat]
                else:
                    coco_ann["segmentation"] = []

                coco_ann.update(box.extra)
                if box.ignore:
                    coco_ann["iscrowd"] = 1
                    coco_ann[IGNORE_KEY] = True
                coco_anns.append(coco_ann)
                ann_id += 1

        coco_data = {
            **metadata.top_level,
            "images": images,
            "annotations": coco_anns,
            "categories": categories,
        }

        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(coco_data, indent=2), encoding="utf-8")
