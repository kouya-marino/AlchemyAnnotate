from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QSize
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class OverviewWidget(QWidget):
    """Small picture of the whole photo, with a box around the visible part."""

    moved_to = Signal(QPointF)  # point in the photo to center on
    released = Signal()

    MAX_SIDE = 200
    BORDER = 2
    MIN_MARKER = 8

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._source: QPixmap | None = None
        self._thumbnail: QPixmap | None = None
        self._visible_rect = QRectF()
        self.dragging = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click or drag to move around the photo. Hide or show with O")
        self.hide()

    def set_photo(self, pixmap: QPixmap | None) -> None:
        self._source = pixmap
        self._thumbnail = None
        self.dragging = False

    def set_visible_rect(self, rect: QRectF) -> None:
        """Set the part of the photo that is on screen, in photo pixels."""
        if rect != self._visible_rect:
            self._visible_rect = rect
            self.update()

    def fit_into(self, available: QSize) -> None:
        """Size the widget for the photo, using at most a third of the space."""
        if self._source is None:
            return
        side = min(self.MAX_SIDE, available.width() // 3, available.height() // 3)
        photo = self._source.size().scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio)
        border = 2 * self.BORDER
        self.resize(max(photo.width(), 1) + border, max(photo.height(), 1) + border)

    def marker_rect(self) -> QRectF:
        """The box around the visible part, in widget pixels."""
        photo = self._photo_rect()
        if self._source is None:
            return QRectF()
        sx = photo.width() / self._source.width()
        sy = photo.height() / self._source.height()
        r = self._visible_rect
        return QRectF(
            photo.x() + r.x() * sx, photo.y() + r.y() * sy, r.width() * sx, r.height() * sy
        )

    def _photo_rect(self) -> QRectF:
        b = self.BORDER
        return QRectF(self.rect()).adjusted(b, b, -b, -b)

    def _move_to(self, pos: QPointF) -> None:
        photo = self._photo_rect()
        if self._source is None or photo.isEmpty():
            return
        self.moved_to.emit(QPointF(
            (pos.x() - photo.x()) * self._source.width() / photo.width(),
            (pos.y() - photo.y()) * self._source.height() / photo.height(),
        ))

    def paintEvent(self, event) -> None:
        if self._source is None:
            return
        photo = self._photo_rect()
        ratio = self.devicePixelRatioF()
        wanted = (photo.size() * ratio).toSize()
        if self._thumbnail is None or self._thumbnail.size() != wanted:
            self._thumbnail = self._source.scaled(
                wanted, Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#202020"))
        painter.drawPixmap(photo.toRect(), self._thumbnail)

        # Dim what is off screen. Two outlines keep the box visible on any photo.
        marker = self.marker_rect()
        shade = QColor(0, 0, 0, 90)
        painter.fillRect(QRectF(photo.left(), photo.top(), photo.width(), marker.top() - photo.top()), shade)
        painter.fillRect(QRectF(photo.left(), marker.bottom(), photo.width(), photo.bottom() - marker.bottom()), shade)
        painter.fillRect(QRectF(photo.left(), marker.top(), marker.left() - photo.left(), marker.height()), shade)
        painter.fillRect(QRectF(marker.right(), marker.top(), photo.right() - marker.right(), marker.height()), shade)
        outline = marker.toRect()
        if min(outline.width(), outline.height()) < self.MIN_MARKER:  # zoomed in far
            center = outline.center()
            outline.setSize(outline.size().expandedTo(QSize(self.MIN_MARKER, self.MIN_MARKER)))
            outline.moveCenter(center)
        painter.setPen(QPen(QColor("black"), 4))
        painter.drawRect(outline)
        painter.setPen(QPen(QColor("#ffeb3b"), 2))
        painter.drawRect(outline)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self._move_to(event.position())
        event.accept()  # never draw on the photo underneath

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.dragging:
            self._move_to(event.position())
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.dragging:
            self.dragging = False
            self.released.emit()
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self.mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:
        event.accept()
