"""Rotation tags, as phones add them: other programs turn or mirror such a photo, this app does not."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QImageIOHandler, QImageReader

Rotation = QImageIOHandler.Transformation

# For a photo of w x h stored pixels: from a position on the turned photo to the stored one
_TO_STORED = {
    Rotation.TransformationNone: lambda x, y, w, h: (x, y),
    Rotation.TransformationMirror: lambda x, y, w, h: (w - x, y),
    Rotation.TransformationFlip: lambda x, y, w, h: (x, h - y),
    Rotation.TransformationRotate180: lambda x, y, w, h: (w - x, h - y),
    Rotation.TransformationRotate90: lambda x, y, w, h: (y, h - x),
    Rotation.TransformationMirrorAndRotate90: lambda x, y, w, h: (w - y, h - x),
    Rotation.TransformationFlipAndRotate90: lambda x, y, w, h: (y, x),
    Rotation.TransformationRotate270: lambda x, y, w, h: (w - y, x),
}
_SIDEWAYS = {
    Rotation.TransformationRotate90,
    Rotation.TransformationMirrorAndRotate90,
    Rotation.TransformationFlipAndRotate90,
    Rotation.TransformationRotate270,
}


def rotation_of(photo: Path) -> Rotation:
    return QImageReader(str(photo)).transformation()


def has_rotation_tag(photo: Path) -> bool:
    """Whether other tools turn or flip this photo. Annotations refer to the stored pixels."""
    return rotation_of(photo) != Rotation.TransformationNone


def is_sideways(rotation: Rotation) -> bool:
    """Whether width and height change places."""
    return rotation in _SIDEWAYS


def to_stored(x: float, y: float, rotation: Rotation, width: int, height: int) -> tuple[float, float]:
    """Convert a position on the turned photo. width and height are those of the stored photo."""
    return _TO_STORED[rotation](x, y, width, height)
