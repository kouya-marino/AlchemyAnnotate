from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from alchemyannotate.models.annotation import ImageAnnotation
from alchemyannotate.services.io_coco import STATUS_KEY, CocoIO, CocoMetadata
from alchemyannotate.services.io_yolo import YoloIO
from alchemyannotate.utils.rotation import Rotation, is_sideways, to_stored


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
    # YOLO positions are fractions of the photo, so they say nothing about its size
    relative: bool = False
    # Made by this app or AlchemyDetect, which count positions on the photo as stored
    fits_stored_photos: bool = False

    @property
    def has_confidence(self) -> bool:
        return any(b.confidence is not None for a in self.annotations.values() for b in a.objects)


@dataclass
class MatchResult:
    matched: dict[str, ImageAnnotation] = field(default_factory=dict)
    not_in_folder: list[str] = field(default_factory=list)
    wrong_size: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    # Has a rotation tag, in a file where some positions fit the turned photos and some don't
    unclear: list[str] = field(default_factory=list)
    # Matched photos with a rotation tag, and whether the positions in the file are those of
    # the turned photo. None if the file does not tell
    tagged: dict[str, Rotation] = field(default_factory=dict)
    fits_turned_photos: bool | None = None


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
    info = data.get("info")
    ours = any(STATUS_KEY in img for img in data["images"]) or (
        isinstance(info, dict) and info.get("description") == "AlchemyDetect predictions"
    )
    return ImportedData(annotations, class_list, metadata, fits_stored_photos=ours)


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
    return ImportedData(annotations, list(class_list), relative=True)


def _base_name(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def match_photos(
    data: ImportedData,
    image_list: Iterable[str],
    size_of: Callable[[str], tuple[int, int]],
    rotation_of: Callable[[str], Rotation] = lambda _name: Rotation.TransformationNone,
) -> MatchResult:
    """Match imported photos to the open folder by file name, ignoring their folders."""
    sideways = {"stored": [], "turned": []}  # what the sizes in the file say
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
            rotation = rotation_of(base)
            in_file = (ann.image_width, ann.image_height)
            turned = is_sideways(rotation) and not data.relative and in_file == size[::-1] != size
            if ann.image_width and in_file != size and not turned:
                # Resized: boxes would be misplaced
                result.wrong_size.append(name)
                continue
            if rotation != Rotation.TransformationNone:
                result.tagged[base] = rotation
                if is_sideways(rotation) and not data.relative and ann.image_width and size[0] != size[1]:
                    sideways["turned" if turned else "stored"].append(base)
            ann.image_filename = base
            ann.image_width, ann.image_height = size
            result.matched[base] = ann
            for box in ann.boxes:
                box.coco_id = None  # the number belongs to the other file

    # A photo on its side shows which way the whole file counts
    if sideways["turned"]:
        result.fits_turned_photos = True
        if sideways["stored"]:
            # A mix of both. The size tells for photos on their side, but not for the others
            for base, rotation in list(result.tagged.items()):
                if base not in sideways["turned"]:
                    del result.tagged[base]
                    if base not in sideways["stored"]:
                        del result.matched[base]
                        result.unclear.append(base)
    elif sideways["stored"] or data.fits_stored_photos:
        result.fits_turned_photos = False
    return result


def turn_to_stored(ann: ImageAnnotation, rotation: Rotation, relative: bool = False) -> bool:
    """Move annotations made on the turned photo to where they belong on the stored one.

    False, with nothing changed, if there is a mask the app can't turn.
    """
    width, height = ann.image_width, ann.image_height
    masks = [b.extra.get("segmentation") for b in ann.boxes]
    if any(isinstance(m, dict) for m in masks):
        return False

    def move(x: float, y: float) -> tuple[float, float]:
        if relative and is_sideways(rotation):
            # Read as fractions of the stored size, but meant for the turned one
            x, y = x / width * height, y / height * width
        return to_stored(x, y, rotation, width, height)

    for box, mask in zip(ann.boxes, masks):
        (x1, y1), (x2, y2) = move(box.xmin, box.ymin), move(box.xmax, box.ymax)
        box.xmin, box.xmax = sorted((x1, x2))
        box.ymin, box.ymax = sorted((y1, y2))
        box.points = [list(move(x, y)) for x, y in box.points]
        if mask:
            box.extra["segmentation"] = [
                [v for i in range(0, len(part) - 1, 2) for v in move(part[i], part[i + 1])]
                for part in mask
            ]
    return True
