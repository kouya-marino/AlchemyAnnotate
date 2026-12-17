from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from alchemyannotate.models.annotation import ImageAnnotation
from alchemyannotate.services.io_coco import CocoIO, CocoMetadata
from alchemyannotate.services.io_yolo import YoloIO


class ImportFileError(Exception):
    """The chosen file can't be imported. The message is shown to the user."""


class NeedsReferenceError(ImportFileError):
    """A bare COCO results list, which has no photo or class names of its own."""


@dataclass
class ImportedData:
    """Annotations read from a file, not yet matched to the photos in the open folder."""

    annotations: dict[str, ImageAnnotation]
    class_list: list[str]
    metadata: CocoMetadata = field(default_factory=CocoMetadata)

    @property
    def has_confidence(self) -> bool:
        return any(b.confidence is not None for a in self.annotations.values() for b in a.objects)


@dataclass
class MatchResult:
    matched: dict[str, ImageAnnotation] = field(default_factory=dict)
    not_in_folder: list[str] = field(default_factory=list)
    wrong_size: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ImportFileError(f"{path.name} could not be read: {e}") from e


def read_coco_file(path: Path, reference: Path | None = None) -> ImportedData:
    """Read a COCO file, or a COCO results list plus the dataset file it refers to."""
    data = _load_json(path)
    if isinstance(data, list):
        if reference is None:
            raise NeedsReferenceError(f"{path.name} is a COCO results list.")
        dataset = _load_json(reference)
        if not isinstance(dataset, dict):
            raise ImportFileError(f"{reference.name} is not a COCO dataset file.")
        data = {
            "images": dataset.get("images", []),
            "categories": dataset.get("categories", []),
            "annotations": [r for r in data if isinstance(r, dict) and len(r.get("bbox", [])) == 4],
        }
    if not isinstance(data, dict) or not data.get("images"):
        raise ImportFileError(f"{path.name} is not a COCO file with photos in it.")

    class_list: list[str] = []
    try:
        annotations = CocoIO.parse(data, class_list)
        metadata = CocoIO.parse_metadata(data)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as e:
        raise ImportFileError(f"{path.name} has an entry that could not be read: {e!r}") from e
    return ImportedData(annotations, class_list, metadata)


def find_yolo_classes(folder: Path) -> list[str]:
    """Class names from a classes.txt in the folder or next to it."""
    return YoloIO.read_classes_txt(folder) or YoloIO.read_classes_txt(folder.parent)


def read_yolo_folder(
    folder: Path,
    image_list: Iterable[str],
    size_of: Callable[[str], tuple[int, int]],
    class_list: list[str],
) -> ImportedData:
    """Read the YOLO .txt file of each photo. YOLO files hold class numbers, not names."""
    annotations = {}
    for name in image_list:
        txt = folder / f"{Path(name).stem}.txt"
        if txt.is_file():
            try:
                annotations[name] = YoloIO.read(txt, *size_of(name), class_list)
            except ValueError as e:
                raise ImportFileError(f"{txt.name} could not be read: {e}") from e
    if not annotations:
        raise ImportFileError("No .txt file in this folder matches a photo.")
    return ImportedData(annotations, list(class_list))


def _base_name(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def match_photos(
    data: ImportedData,
    image_list: Iterable[str],
    size_of: Callable[[str], tuple[int, int]],
) -> MatchResult:
    """Match imported photos to the open folder by file name, ignoring their folders."""
    result = MatchResult()
    photos = set(image_list)
    counts = Counter(_base_name(n) for n in data.annotations)
    for name, ann in data.annotations.items():
        base = _base_name(name)
        if base not in photos:
            result.not_in_folder.append(name)
        elif counts[base] > 1:
            result.ambiguous.append(name)
        else:
            size = size_of(base)
            if ann.image_width and (ann.image_width, ann.image_height) != size:
                # Resized, or rotated by a tag this app does not apply: boxes would be misplaced
                result.wrong_size.append(name)
                continue
            ann.image_filename = base
            ann.image_width, ann.image_height = size
            result.matched[base] = ann
    return result
