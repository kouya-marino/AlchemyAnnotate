"""Zooming and moving around a photo, also in the middle of drawing."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication, QLineEdit

from alchemyannotate.views.canvas import AnnotationCanvas

LEFT, MIDDLE, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.NoButton
MOVE, PRESS, RELEASE = QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease
AT = QPoint(450, 300)


def _mouse(widget, kind, pos, button=NONE, held=NONE):
    pos = QPointF(pos)
    event = QMouseEvent(
        kind, pos, QPointF(widget.mapToGlobal(pos)), button, held, Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def _drag(widget, start, end, button=LEFT):
    _mouse(widget, PRESS, start, button, button)
    _mouse(widget, MOVE, end, NONE, button)
    _mouse(widget, RELEASE, end, button, NONE)


def _wheel(canvas, pos, dy, dx=0, times=1):
    view = canvas.viewport()
    for _ in range(times):
        QApplication.sendEvent(view, QWheelEvent(
            QPointF(pos), QPointF(view.mapToGlobal(pos)), QPoint(), QPoint(dx, dy), NONE,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        ))


def _scale(canvas):
    return canvas.transform().m11()


def _photo(width, height):
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor("gray"))
    return pixmap


def _close(a, b, canvas, pixels=2):
    """Same point, give or take some screen pixels."""
    limit = pixels / _scale(canvas)
    return abs(a.x() - b.x()) <= limit and abs(a.y() - b.y()) <= limit


@pytest.fixture
def canvas():
    app = QApplication.instance() or QApplication([])
    canvas = AnnotationCanvas()
    canvas.resize(1000, 800)
    canvas.show()
    canvas.set_image(_photo(3000, 4000))
    app.processEvents()
    yield canvas
    canvas.close()
    canvas.deleteLater()


@pytest.fixture
def zoomed(canvas):
    _wheel(canvas, AT, 120, times=8)
    return canvas


# -- Zooming --

def test_wheel_zooms_at_the_cursor(canvas):
    _wheel(canvas, AT, 120, times=6)
    before, scale = canvas.mapToScene(AT), _scale(canvas)
    _wheel(canvas, AT, 120, times=5)
    assert _scale(canvas) > scale
    assert _close(canvas.mapToScene(AT), before, canvas)


def test_sideways_scroll_does_not_zoom(zoomed):
    scale = _scale(zoomed)
    _wheel(zoomed, AT, 0, dx=120)
    assert _scale(zoomed) == scale


def test_small_wheel_steps_add_up_to_one_notch(canvas):
    start = _scale(canvas)
    _wheel(canvas, AT, 12, times=10)
    assert _scale(canvas) / start == pytest.approx(canvas.WHEEL_STEP)


def test_zoom_stops_at_whole_photo_and_at_the_maximum(canvas):
    whole = _scale(canvas)
    _wheel(canvas, AT, 120, times=80)
    assert _scale(canvas) == pytest.approx(canvas.MAX_SCALE)
    _wheel(canvas, AT, -120, times=160)
    assert _scale(canvas) == pytest.approx(whole, rel=0.02)
    assert canvas._overview.isHidden()


def test_small_photo_can_be_zoomed_out_to_full_size(canvas):
    canvas.set_image(_photo(40, 30))
    _wheel(canvas, AT, -120, times=80)
    assert _scale(canvas) == pytest.approx(1.0)


def test_zoom_without_a_photo_does_nothing():
    QApplication.instance() or QApplication([])
    canvas = AnnotationCanvas()
    canvas.zoom_in()
    _wheel(canvas, QPoint(5, 5), 120)
    assert _scale(canvas) == 1.0


def test_next_photo_is_shown_whole(zoomed):
    zoomed.set_image(_photo(3000, 4000))
    assert zoomed._overview.isHidden()
    assert zoomed.horizontalScrollBar().maximum() == zoomed.horizontalScrollBar().minimum()


# -- Zooming while annotating --

def test_zoom_while_drawing_a_box(zoomed):
    drawn = []
    zoomed.box_drawn.connect(drawn.append)
    start, end, last = QPoint(450, 300), QPoint(600, 500), QPoint(650, 520)
    first_corner = zoomed.mapToScene(start)
    _mouse(zoomed.viewport(), PRESS, start, LEFT, LEFT)
    _mouse(zoomed.viewport(), MOVE, end, NONE, LEFT)
    under_cursor = zoomed.mapToScene(end)
    _wheel(zoomed, end, 120, times=5)
    assert _close(zoomed.mapToScene(end), under_cursor, zoomed)

    _mouse(zoomed.viewport(), MOVE, last, NONE, LEFT)
    second_corner = zoomed.mapToScene(last)
    _mouse(zoomed.viewport(), RELEASE, last, LEFT)
    assert len(drawn) == 1
    assert _close(drawn[0].topLeft(), first_corner, zoomed)
    assert _close(drawn[0].bottomRight(), second_corner, zoomed)


@pytest.mark.parametrize("grab", ["corner", "middle"])
def test_zoom_while_resizing_or_moving_a_box(zoomed, grab):
    rect = QRectF(zoomed.mapToScene(QPoint(300, 200)), zoomed.mapToScene(QPoint(500, 400)))
    zoomed.add_box("a", rect, QColor("red"))
    zoomed.highlight_box("a")
    changed = []
    zoomed.box_geometry_changed.connect(lambda _id, new: changed.append(QRectF(new)))
    start = QPoint(500, 400) if grab == "corner" else QPoint(400, 300)
    end = start + QPoint(80, 60)
    grabbed = zoomed.mapToScene(start)

    _mouse(zoomed.viewport(), PRESS, start, LEFT, LEFT)
    _mouse(zoomed.viewport(), MOVE, end, NONE, LEFT)
    under_cursor = zoomed.mapToScene(end)
    _wheel(zoomed, end, 120, times=4)
    assert _close(zoomed.mapToScene(end), under_cursor, zoomed)
    _mouse(zoomed.viewport(), RELEASE, end, LEFT)

    moved = under_cursor - grabbed
    assert _close(changed[0].bottomRight(), rect.bottomRight() + moved, zoomed, 4)
    if grab == "corner":
        assert changed[0].topLeft() == rect.topLeft()
    else:
        assert changed[0].width() == pytest.approx(rect.width())


def test_zoom_and_move_while_drawing_a_polygon(zoomed):
    drawn = []
    zoomed.polygon_drawn.connect(drawn.append)
    zoomed.set_polygon_mode(True)
    view, wanted = zoomed.viewport(), []
    for pos in (QPoint(300, 200), QPoint(500, 250), QPoint(400, 450)):
        wanted.append(zoomed.mapToScene(pos))
        _mouse(view, PRESS, pos, LEFT, LEFT)
        _mouse(view, RELEASE, pos, LEFT)
        _wheel(zoomed, pos, 120)
        _drag(view, QPoint(400, 300), QPoint(380, 310), MIDDLE)
        zoomed._set_space_held(True)
        _drag(view, QPoint(400, 300), QPoint(410, 320))
        zoomed._set_space_held(False)
    zoomed._finish_polygon()
    assert len(drawn) == 1 and len(drawn[0]) == 3
    assert all(_close(a, b, zoomed) for a, b in zip(drawn[0], wanted))


# -- Moving around --

@pytest.mark.parametrize("way", ["middle", "space", "drawing off"])
def test_drag_moves_the_photo_without_drawing(zoomed, way):
    drawn = []
    zoomed.box_drawn.connect(drawn.append)
    zoomed._set_space_held(way == "space")
    zoomed.set_draw_enabled(way != "drawing off")
    start, end = QPoint(400, 300), QPoint(330, 220)
    grabbed = zoomed.mapToScene(start)
    _drag(zoomed.viewport(), start, end, MIDDLE if way == "middle" else LEFT)
    assert _close(zoomed.mapToScene(end), grabbed, zoomed)
    assert drawn == [] and zoomed._draw_rect_item is None

    # Released: moving the mouse no longer moves the photo
    still = zoomed.mapToScene(start)
    _mouse(zoomed.viewport(), MOVE, start)
    assert zoomed.mapToScene(start) == still


def test_space_is_left_alone_while_typing(zoomed, monkeypatch):
    def press(kind=QEvent.Type.KeyPress):
        event = QKeyEvent(kind, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
        return zoomed.eventFilter(zoomed, event)

    monkeypatch.setattr(zoomed, "isActiveWindow", lambda: True)
    field = QLineEdit()
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: field))
    assert not press() and not zoomed._space_held
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: None))
    assert press() and zoomed._space_held
    assert press(QEvent.Type.KeyRelease) and not zoomed._space_held


# -- Overview --

def _visible(canvas):
    view = canvas.viewport().rect()
    return QRectF(canvas.mapToScene(QPoint(0, 0)), canvas.mapToScene(QPoint(view.width(), view.height())))


def test_overview_marks_the_visible_part(canvas):
    assert canvas._overview.isHidden()
    _wheel(canvas, AT, 120, times=10)
    overview = canvas._overview
    assert not overview.isHidden()
    for _ in range(2):
        visible, marker = _visible(canvas), overview.marker_rect()
        ratio = (overview.width() - 2 * overview.BORDER) / 3000
        assert marker.x() - overview.BORDER == pytest.approx(visible.x() * ratio, abs=1)
        assert marker.y() - overview.BORDER == pytest.approx(visible.y() * ratio, abs=1)
        assert marker.width() == pytest.approx(visible.width() * ratio, abs=1)
        _drag(canvas.viewport(), QPoint(400, 300), QPoint(250, 200), MIDDLE)


def test_click_and_drag_in_the_overview(canvas):
    drawn = []
    canvas.box_drawn.connect(drawn.append)
    _wheel(canvas, AT, 120, times=14)
    overview = canvas._overview
    middle = QPointF(overview.width() / 2, overview.height() / 2)
    _mouse(overview, PRESS, middle, LEFT, LEFT)
    assert _close(_visible(canvas).center(), QPointF(1500, 2000), canvas, 20)
    _mouse(overview, MOVE, QPointF(middle.x(), overview.height() * 0.7), NONE, LEFT)
    assert _visible(canvas).center().y() > 2500
    _mouse(overview, RELEASE, middle, LEFT)
    assert drawn == [] and not overview.dragging


def test_overview_never_covers_the_end_of_the_photo(zoomed):
    h, v = zoomed.horizontalScrollBar(), zoomed.verticalScrollBar()
    overview = zoomed._overview
    v.setValue(v.minimum())
    corner = overview.pos()
    assert corner.y() > zoomed.height() / 2
    h.setValue(h.maximum())
    v.setValue(v.maximum())
    assert overview.y() < zoomed.height() / 2
    v.setValue(v.minimum())
    assert overview.pos() == corner


def test_overview_can_be_turned_off(zoomed):
    zoomed.set_overview_enabled(False)
    _wheel(zoomed, AT, 120)
    assert zoomed._overview.isHidden()
    zoomed.set_overview_enabled(True)
    assert not zoomed._overview.isHidden()
    zoomed.clear_canvas()
    assert zoomed._overview.isHidden()
