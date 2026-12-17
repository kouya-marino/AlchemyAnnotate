from __future__ import annotations

import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QImageIOHandler, QImageReader, QImageWriter, QPainter, QPolygonF

from alchemyannotate.models.annotation import BoundingBox, ImageAnnotation
from alchemyannotate.services.io_coco import CocoIO, CocoMetadata
from alchemyannotate.services.io_voc import VocIO
from alchemyannotate.services.io_yolo import YoloIO
from alchemyannotate.utils.constants import AnnotationFormat, ReviewStatus

_FILL = QColor(128, 128, 128)
_UNFINISHED = (ReviewStatus.TODO, ReviewStatus.DRAFT)


@dataclass
class ExportOptions:
    format: AnnotationFormat = AnnotationFormat.COCO
    use_groups: bool = False
    # Also write the photos, with ignore regions painted over
    copy_photos: bool = False
    # Only COCO can mark photos as unfinished, so other formats always leave them out
    include_unfinished: bool = False


@dataclass
class ExportResult:
    folder: Path
    photo_count: int = 0
    skipped: list[str] = field(default_factory=list)


def _new_folder(parent: Path, options: ExportOptions) -> Path:
    """Create a folder that did not exist, so nothing is ever overwritten."""
    base = f"training_{options.format.value}_{'groups' if options.use_groups else 'subclasses'}"
    number = 1
    while True:
        folder = parent / (base if number == 1 else f"{base}_{number}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            number += 1


def has_rotation_tag(photo: Path) -> bool:
    """Whether other tools turn or flip this photo. Annotations refer to the stored pixels."""
    return _is_rotated(QImageReader(str(photo)))


def _is_rotated(reader: QImageReader) -> bool:
    return reader.transformation() != QImageIOHandler.Transformation.TransformationNone


def _write_photo(source: Path, target: Path, regions: list[BoundingBox]) -> bool:
    """Copy a photo, painting over its ignore regions."""
    reader = QImageReader(str(source))
    if not regions and not _is_rotated(reader):
        shutil.copyfile(source, target)
        return True

    # Annotations refer to the stored pixels. Writing a rotated photo again drops its
    # rotation tag, which other tools would apply and so misplace every box.
    image: QImage = reader.read()
    if image.isNull():
        return False
    if image.format() in (
        QImage.Format.Format_Indexed8, QImage.Format.Format_Mono, QImage.Format.Format_MonoLSB
    ):
        image = image.convertToFormat(
            QImage.Format.Format_ARGB32 if image.hasAlphaChannel() else QImage.Format.Format_RGB32
        )
    if regions:
        painter = QPainter(image)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_FILL)
        for region in regions:
            if region.annotation_type == "polygon" and region.points:
                painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in region.points]))
            else:
                rect = QRectF(region.xmin, region.ymin, region.width, region.height)
                painter.fillRect(rect.toAlignedRect(), _FILL)
        painter.end()
    writer = QImageWriter(str(target))
    writer.setQuality(95)
    return writer.write(image)


def export_training_data(
    annotations: dict[str, ImageAnnotation],
    image_list: Iterable[str],
    photo_folder: Path,
    parent: Path,
    class_list: list[str],
    class_groups: dict[str, str],
    options: ExportOptions,
    metadata: CocoMetadata | None = None,
    progress: Callable[[int, int], bool] | None = None,
) -> ExportResult | None:
    """Write a training set to a new folder inside parent. The working files are not touched.

    progress(done, total) returns False to cancel, which removes the folder and returns None.
    """
    def label(name: str) -> str:
        return (class_groups.get(name) or name) if options.use_groups else name

    keep_unfinished = options.include_unfinished and options.format == AnnotationFormat.COCO
    in_folder = set(image_list)
    skipped = []
    selected: dict[str, ImageAnnotation] = {}
    stems: set[str] = set()
    for name, ann in sorted(annotations.items()):
        if ann.status in _UNFINISHED and not keep_unfinished:
            continue
        stem = Path(name).stem
        if name not in in_folder:
            skipped.append(f"{name}: not in the photo folder")
        elif options.format != AnnotationFormat.COCO and stem in stems:
            skipped.append(f"{name}: another photo has the same name with a different extension")
        else:
            stems.add(stem)
            selected[name] = replace(
                ann, boxes=[replace(b, class_name=label(b.class_name)) for b in ann.boxes]
            )

    names = [label(c) for c in class_list]
    names += [b.class_name for ann in selected.values() for b in ann.objects]
    labels = list(dict.fromkeys(names))

    folder = _new_folder(parent, options)
    try:
        if options.copy_photos:
            images = folder / "images"
            images.mkdir()
            for done, name in enumerate(list(selected), start=1):
                regions = selected[name].ignore_regions
                if not _write_photo(photo_folder / name, images / name, regions):
                    skipped.append(f"{name}: the photo could not be copied")
                    del selected[name]
                if progress and not progress(done, len(selected)):
                    shutil.rmtree(folder)
                    return None

        if options.format == AnnotationFormat.COCO:
            metadata = metadata or CocoMetadata()
            CocoIO.write_all(
                selected, folder / "annotations.json", labels,
                # Category details describe subclasses, so they don't fit groups
                CocoMetadata(metadata.top_level) if options.use_groups else metadata,
                None if options.use_groups else class_groups,
                ignore_for_every_class=True,
            )
        elif options.format == AnnotationFormat.YOLO:
            for name, ann in selected.items():
                YoloIO.write(ann, folder / "labels" / f"{Path(name).stem}.txt", labels)
            YoloIO.write_classes_txt(labels, folder)
        else:
            for name, ann in selected.items():
                VocIO.write(ann, folder / "annotations" / f"{Path(name).stem}.xml")
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return ExportResult(folder, len(selected), skipped)
