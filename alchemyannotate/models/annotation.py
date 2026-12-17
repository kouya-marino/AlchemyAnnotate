from __future__ import annotations

import uuid
from copy import deepcopy
from dataclasses import dataclass, field

from alchemyannotate.utils.constants import ReviewStatus


@dataclass
class BoundingBox:
    """Single annotation in absolute pixel coordinates. Supports bbox and polygon types."""

    class_name: str = ""
    xmin: float = 0.0
    ymin: float = 0.0
    xmax: float = 0.0
    ymax: float = 0.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    annotation_type: str = "bbox"
    points: list[list[float]] = field(default_factory=list)
    # An area to leave out of training. It has no class and is not an annotation itself
    ignore: bool = False
    # Fields from the source file that the app does not use itself (confidence, notes, ...)
    extra: dict = field(default_factory=dict)
    # Number in the COCO file. None until the annotation is first saved there
    coco_id: int | None = None

    def drop_source_mask(self) -> None:
        """Forget a mask kept from the source file, once the box no longer matches it."""
        if self.extra.pop("segmentation", None) is not None:
            self.extra.pop("area", None)

    @property
    def confidence(self) -> float | None:
        """Confidence of a draft annotation, if the source file had one."""
        for key in ("score", "confidence"):
            value = self.extra.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        return None

    @property
    def width(self) -> float:
        return self.xmax - self.xmin

    @property
    def height(self) -> float:
        return self.ymax - self.ymin

    def compute_bbox_from_points(self) -> None:
        """Set xmin/ymin/xmax/ymax from polygon points."""
        if not self.points:
            return
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        self.xmin = min(xs)
        self.ymin = min(ys)
        self.xmax = max(xs)
        self.ymax = max(ys)

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "class_name": self.class_name,
            "annotation_type": self.annotation_type,
            "xmin": self.xmin,
            "ymin": self.ymin,
            "xmax": self.xmax,
            "ymax": self.ymax,
        }
        if self.points:
            d["points"] = self.points
        if self.ignore:
            d["ignore"] = True
        if self.coco_id is not None:
            d["coco_id"] = self.coco_id
        if self.extra:
            d["extra"] = deepcopy(self.extra)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> BoundingBox:
        box = cls(
            id=d.get("id", uuid.uuid4().hex[:8]),
            class_name=d.get("class_name", ""),
            annotation_type=d.get("annotation_type", "bbox"),
            xmin=float(d.get("xmin", 0)),
            ymin=float(d.get("ymin", 0)),
            xmax=float(d.get("xmax", 0)),
            ymax=float(d.get("ymax", 0)),
            points=d.get("points", []),
            ignore=bool(d.get("ignore", False)),
            extra=deepcopy(d.get("extra", {})),
            coco_id=d.get("coco_id"),
        )
        return box


@dataclass
class ImageAnnotation:
    """All annotations for a single image."""

    image_filename: str
    image_width: int = 0
    image_height: int = 0
    boxes: list[BoundingBox] = field(default_factory=list)
    # Set only by a person confirming there is nothing to annotate
    checked_clean: bool = False
    # Holds model predictions that nobody has approved yet
    draft: bool = False
    # The photo was already listed in the annotation files on disk
    in_source: bool = False
    extra: dict = field(default_factory=dict)
    coco_id: int | None = None  # number in the COCO file

    @property
    def objects(self) -> list[BoundingBox]:
        """The real annotations, without ignore regions."""
        return [b for b in self.boxes if not b.ignore]

    @property
    def ignore_regions(self) -> list[BoundingBox]:
        return [b for b in self.boxes if b.ignore]

    @property
    def status(self) -> ReviewStatus:
        if self.draft:
            return ReviewStatus.DRAFT
        if self.objects:
            return ReviewStatus.HAS_BOXES
        return ReviewStatus.CLEAN if self.checked_clean else ReviewStatus.TODO

    @property
    def should_save(self) -> bool:
        """False for photos that were only opened, so they never pass as clean examples."""
        return self.status != ReviewStatus.TODO or self.in_source or bool(self.boxes)

    def to_dict(self) -> dict:
        d = {
            "image_filename": self.image_filename,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "boxes": [b.to_dict() for b in self.boxes],
            "checked_clean": self.checked_clean,
            "draft": self.draft,
        }
        if self.extra:
            d["extra"] = deepcopy(self.extra)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> ImageAnnotation:
        return cls(
            image_filename=d["image_filename"],
            image_width=int(d.get("image_width", 0)),
            image_height=int(d.get("image_height", 0)),
            boxes=[BoundingBox.from_dict(b) for b in d.get("boxes", [])],
            checked_clean=bool(d.get("checked_clean", False)),
            draft=bool(d.get("draft", False)),
            extra=deepcopy(d.get("extra", {})),
        )
