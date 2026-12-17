from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from alchemyannotate.models.annotation import ImageAnnotation
from alchemyannotate.services.io_coco import CocoIO, CocoMetadata
from alchemyannotate.services.io_voc import VocIO
from alchemyannotate.services.io_yolo import YoloIO
from alchemyannotate.utils.constants import ANNOTATION_FOLDER_NAMES, AnnotationFormat
from alchemyannotate.utils.files import keep_damaged_copy

T = TypeVar("T")


class IORouter:
    """Dispatches read/write to the correct IO module based on format."""

    def __init__(self, base_folder: Path, fmt: AnnotationFormat) -> None:
        self._base_folder = base_folder
        self._format = fmt
        self._coco_metadata: CocoMetadata | None = None
        self.class_groups: dict[str, str] = {}
        # Names of files that could not be read. A copy of each was kept
        self.damaged: list[str] = []

    def _read(self, path: Path, read: Callable[[], T]) -> T | None:
        """Read a file. If it is damaged, keep a copy, since saving would overwrite it."""
        try:
            return read()
        except OSError:
            raise
        except Exception:  # whatever the parsers make of a broken file
            keep_damaged_copy(path)
            if path.name not in self.damaged:
                self.damaged.append(path.name)
            return None

    @property
    def format(self) -> AnnotationFormat:
        return self._format

    @format.setter
    def format(self, fmt: AnnotationFormat) -> None:
        self._format = fmt

    @property
    def coco_metadata(self) -> CocoMetadata:
        return self._coco_metadata or CocoMetadata()

    def rename_class(self, old: str, new: str) -> None:
        """Keep the id and extra fields of a COCO category under its new name."""
        for fields in (self.coco_metadata.categories, self.coco_metadata.category_ids):
            if old in fields:
                fields[new] = fields.pop(old)

    def remove_class(self, name: str) -> None:
        self.coco_metadata.categories.pop(name, None)
        self.coco_metadata.category_ids.pop(name, None)

    def forget_coco_metadata(self) -> None:
        self._coco_metadata = None

    def annotation_folder(self, fmt: AnnotationFormat | None = None) -> Path:
        fmt = fmt or self._format
        return self._base_folder / ANNOTATION_FOLDER_NAMES[fmt]

    def save_annotation(
        self,
        annotation: ImageAnnotation,
        class_list: list[str],
    ) -> None:
        """Save a single image's annotations in the current format."""
        folder = self.annotation_folder()
        folder.mkdir(parents=True, exist_ok=True)

        stem = Path(annotation.image_filename).stem

        if self._format == AnnotationFormat.YOLO:
            YoloIO.write(annotation, folder / f"{stem}.txt", class_list)
            YoloIO.write_classes_txt(class_list, folder)
        elif self._format == AnnotationFormat.VOC:
            VocIO.write(annotation, folder / f"{stem}.xml")
        elif self._format == AnnotationFormat.COCO:
            # COCO writes all annotations to one file — handled by save_all
            pass

    def save_all(
        self,
        annotations: dict[str, ImageAnnotation],
        class_list: list[str],
    ) -> None:
        """Save all annotations."""
        folder = self.annotation_folder()
        folder.mkdir(parents=True, exist_ok=True)

        if self._format == AnnotationFormat.COCO:
            json_path = folder / "annotations.json"
            if self._coco_metadata is None:
                self._coco_metadata = CocoIO.read_metadata(json_path)
            CocoIO.write_all(
                annotations, json_path, class_list, self._coco_metadata, self.class_groups
            )
        else:
            for annotation in annotations.values():
                self.save_annotation(annotation, class_list)

    def load_annotation(
        self,
        filename: str,
        img_w: int,
        img_h: int,
        class_list: list[str],
    ) -> ImageAnnotation | None:
        """Load annotations for a single image from disk."""
        folder = self.annotation_folder()
        stem = Path(filename).stem

        if self._format == AnnotationFormat.YOLO:
            txt_path = folder / f"{stem}.txt"
            if txt_path.exists():
                ann = self._read(txt_path, lambda: YoloIO.read(txt_path, img_w, img_h, class_list))
                return self._from_file(ann, filename)
        elif self._format == AnnotationFormat.VOC:
            xml_path = folder / f"{stem}.xml"
            if xml_path.exists():
                ann = self._read(xml_path, lambda: VocIO.read(xml_path))
                return self._from_file(ann, filename)
        elif self._format == AnnotationFormat.COCO:
            # COCO loads all at once
            return self.load_all([filename], {}, class_list).get(filename)
        return None

    @staticmethod
    def _from_file(ann: ImageAnnotation | None, filename: str) -> ImageAnnotation | None:
        if ann:
            ann.image_filename = filename
            ann.in_source = True
        return ann

    def load_all(self, image_list: list[str], image_sizes: dict[str, tuple[int, int]], class_list: list[str]) -> dict[str, ImageAnnotation]:
        """Load all annotations for the current format."""
        folder = self.annotation_folder()
        if not folder.exists():
            return {}

        if self._format == AnnotationFormat.COCO:
            json_path = folder / "annotations.json"
            result = self._read(json_path, lambda: (
                CocoIO.read_all(json_path, class_list), CocoIO.read_metadata(json_path)
            ))
            loaded, self._coco_metadata = result or ({}, CocoMetadata())
            for ann in loaded.values():
                ann.in_source = True
            return loaded

        loaded = {}
        for filename in image_list:
            size = image_sizes.get(filename, (0, 0))
            if self._format == AnnotationFormat.YOLO and not all(size):
                continue  # the photo can't be read, and YOLO positions mean nothing without its size
            ann = self.load_annotation(filename, *size, class_list)
            if ann:
                loaded[filename] = ann
        return loaded

    @staticmethod
    def detect_existing_formats(base_folder: Path) -> list[AnnotationFormat]:
        """Check which annotation folders exist and contain files."""
        found = []
        for fmt, folder_name in ANNOTATION_FOLDER_NAMES.items():
            folder = base_folder / folder_name
            if folder.exists() and any(folder.iterdir()):
                found.append(fmt)
        return found
