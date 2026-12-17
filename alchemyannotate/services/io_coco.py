from __future__ import annotations

import json
from collections.abc import Iterable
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
    category_ids: dict[str, int] = field(default_factory=dict)   # class name -> number in the file


class _Numbers:
    """Gives out ids: the one from the file if there is one, or else the next free number."""

    def __init__(self, existing: Iterable[int | None]) -> None:
        self._taken: set = set()
        self._next = max((i for i in existing if isinstance(i, int)), default=0) + 1

    def get(self, wanted: int | None) -> int:
        if wanted is None or wanted in self._taken:  # new, or used twice in a broken file
            wanted = self._next
            self._next += 1
        self._taken.add(wanted)
        return wanted


class CocoIO:
    """Read/write COCO JSON annotation format with polygon support."""

    @staticmethod
    def read_metadata(json_path: Path) -> CocoMetadata:
        if not json_path.exists():
            return CocoMetadata()
        return CocoIO.parse_metadata(json.loads(json_path.read_text(encoding="utf-8")))

    @staticmethod
    def parse_metadata(data: dict) -> CocoMetadata:
        categories = data.get("categories", [])
        return CocoMetadata(
            top_level=_extras(data, _TOP_KEYS),
            categories={
                cat["name"]: _extras(cat, _CATEGORY_KEYS) for cat in categories
            },
            category_ids={cat["name"]: cat["id"] for cat in categories},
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
                "id": img["id"],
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
                coco_id=img_info["id"],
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
                        coco_id=ann.get("id"),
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
                coco_id=ann.get("id"),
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

        Ids stay as they were read. New ones are noted in annotations and metadata, so they stay
        the same from then on.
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
        used = [b.class_name for _, a in sorted(annotations.items()) for b in a.objects]
        numbers = _Numbers(metadata.category_ids.values())
        class_to_id = {
            name: numbers.get(metadata.category_ids.get(name))
            for name in dict.fromkeys([*class_list, *used])
        }
        metadata.category_ids.update(class_to_id)
        categories = [category(cat_id, name) for name, cat_id in class_to_id.items()]

        # Build images and annotations
        images = []
        coco_anns = []
        image_numbers = _Numbers(a.coco_id for a in annotations.values())
        box_numbers = _Numbers(b.coco_id for a in annotations.values() for b in a.boxes)

        for fname, annotation in sorted(annotations.items()):
            img_id = annotation.coco_id = image_numbers.get(annotation.coco_id)
            images.append({
                "id": img_id,
                "file_name": fname,
                "width": annotation.image_width,
                "height": annotation.image_height,
                STATUS_KEY: annotation.status.value,
                **annotation.extra,
            })

            entries = [(box, class_to_id[box.class_name]) for box in annotation.objects]
            for region in annotation.ignore_regions:
                # The format demands a class, so borrow an existing one instead of adding one
                ids = list(class_to_id.values()) or [0]
                entries += [(region, i) for i in (ids if ignore_for_every_class else ids[:1])]

            for number, (box, cat_id) in enumerate(entries):
                # An ignore region written for several classes needs an id for each of them
                repeated = number > 0 and entries[number - 1][0] is box
                ann_id = box_numbers.get(None if repeated else box.coco_id)
                if not repeated:
                    box.coco_id = ann_id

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

        coco_data = {
            **metadata.top_level,
            "images": images,
            "annotations": coco_anns,
            "categories": categories,
        }

        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(coco_data, indent=2), encoding="utf-8")
