"""Every documented feature, used the way a person would: what should happen, and does it?"""
import json
import re
import struct
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QImageReader, QPainter, QPixmap, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QTextBrowser

from alchemyannotate.services.io_yolo import YoloIO
from alchemyannotate.services.training_export import ExportOptions, export_training_data
from alchemyannotate.utils.constants import AnnotationFormat
from alchemyannotate.views.dialogs import ImportDialog, TrainingExportDialog

from tests.gui import Gui, add_photos, is_close

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def gui(monkeypatch, tmp_path):
    add_photos(tmp_path, "a.png", "b.png", "c.png")
    gui = Gui(monkeypatch, tmp_path)
    yield gui
    gui.close()


@pytest.fixture(params=["yolo", "voc", "coco"])
def fmt(request):
    return request.param


def _near(got, expected, tolerance=2):
    """Same classes, and positions within the precision of a mouse on screen."""
    assert [g[0] for g in got] == [e[0] for e in expected], (got, expected)
    for g, e in zip(got, expected):
        assert all(abs(a - b) <= tolerance for a, b in zip(g[1:], e[1:])), (got, expected)


# -- Opening --

def test_open_shows_the_first_photo_and_the_list(gui):
    gui.open("yolo")
    assert gui.photo == "a.png"
    assert gui.window._index_label.text() == "1 / 3"
    assert "3" in gui.window.sidebar._header.text()
    assert gui.class_rows() == ["cat", "dog"]


def test_every_listed_image_format_opens(gui):
    names = ["p1.jpg", "p2.jpeg", "p3.png", "p4.bmp", "p5.tif", "p6.tiff", "p7.webp", "p8.JPG", "p9.PNG"]
    add_photos(gui.folder, *names)
    (gui.folder / "notes.txt").write_text("not a photo")
    gui.open("yolo")
    assert set(names) <= set(gui.app._image_loader.image_list)
    assert "notes.txt" not in gui.app._image_loader.image_list
    for name in names:
        gui.go(name)
        assert gui.photo == name
        assert gui.canvas._pixmap_item.pixmap().width() == 400, name


@pytest.mark.parametrize("what", ["folder", "file"])
def test_drop_opens_a_folder(gui, what):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(gui.folder if what == "folder" else gui.folder / "b.png"))])
    gui.window.dropEvent(QDropEvent(
        QPointF(5, 5), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert gui.app._image_loader.folder == gui.folder


def test_folder_without_photos_is_refused(gui, tmp_path_factory):
    gui.open("yolo")
    gui.picked_path = str(tmp_path_factory.mktemp("empty"))
    gui.press("Ctrl+O")
    assert gui.app._image_loader.folder == gui.folder
    assert "No images" in gui.status_message()


def test_cancelled_open_changes_nothing(gui):
    gui.open("yolo")
    gui.picked_path = ""
    gui.press("Ctrl+O")
    assert gui.photo == "a.png"


def test_session_is_restored(gui, fmt):
    gui.open(fmt)
    gui.draw("bird", 50, 50, 120, 110)
    gui.go("b.png")
    gui.start().open()
    assert gui.photo == "b.png"
    assert gui.class_rows() == ["cat", "dog", "bird"]
    assert gui.window._format_combo.currentData() == fmt
    _near(gui.summary("a.png"), [("bird", 50, 50, 120, 110)])


# -- Navigation --

@pytest.mark.parametrize("forward, back", [("D", "A"), ("Right", "Left")])
def test_next_and_previous_stop_at_the_ends(gui, forward, back):
    gui.open("yolo")
    seen = []
    for keys in (back, forward, forward, forward, back):
        gui.press(keys)
        seen.append(gui.photo[0])
    assert "".join(seen) == "abccb"


def test_sidebar_click_opens_the_photo(gui):
    gui.open("yolo")
    photos = gui.window.sidebar._list
    QTest.mouseClick(photos.viewport(), Qt.MouseButton.LeftButton, pos=photos.visualItemRect(photos.item(2)).center())
    assert gui.photo == "c.png" and gui.window._index_label.text() == "3 / 3"


def test_unreadable_photo_does_not_take_over_the_previous_one(gui):
    """A box drawn while a broken file is selected must not land on another photo."""
    (gui.folder / "b.png").write_bytes(b"this is not an image")
    gui.open("yolo")
    gui.draw("cat", 20, 20, 60, 60)
    gui.press("D")
    assert gui.photo == "b.png"
    gui.draw("dog", 100, 100, 160, 160)
    assert [b[0] for b in gui.summary("a.png")] == ["cat"]
    assert "b.png" in gui.status_message()
    gui.press("D")
    assert gui.photo == "c.png"


@pytest.mark.parametrize("keys", ["C", "V"])
def test_unreadable_photo_cannot_be_marked(gui, keys):
    """Nobody has seen it, so it must never become a clean example."""
    gui.open("coco")
    gui.go("b.png")
    gui.draw("cat", 20, 20, 60, 60)
    gui.save()
    data = gui.coco()
    data["annotations"] = []
    data["images"][0]["alchemyannotate_status"] = "todo" if keys == "C" else "draft"
    (gui.folder / "annotations_coco" / "annotations.json").write_text(json.dumps(data))
    project = gui.project()
    gui.close()
    (gui.folder / "alchemyannotate_project.json").write_text(json.dumps({**project, "review_status": {}}))
    (gui.folder / "b.png").write_bytes(b"this is not an image")
    gui.start().open()
    assert gui.photo == "b.png"
    before = gui.status()
    (gui.window.checked_clean_requested if keys == "C" else gui.window.approve_requested).emit()
    assert gui.status() == before == ("todo" if keys == "C" else "draft")
    assert not gui.window._clean_action.isChecked()


def test_typing_a_class_name_does_not_trigger_shortcuts(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 50, 100, 100)
    gui.window.activateWindow()
    field = gui.window.class_panel._name_input
    field.setFocus()
    gui.process()
    if not gui.window.isActiveWindow() or QApplication.focusWidget() is not field:
        pytest.skip("this system does not give the window the keyboard")
    QTest.keyClicks(field, "dabcpvie")
    QTest.keyClick(field, Qt.Key.Key_Delete)
    assert field.text() == "dabcpvie"
    assert gui.photo == "a.png" and len(gui.boxes()) == 1 and gui.window._draw_action.isChecked()

    gui.canvas.setFocus()
    QTest.keyClick(gui.canvas, Qt.Key.Key_D)  # the same key does work on the photo
    assert gui.photo == "b.png"


# -- Classes --

def test_add_class_with_enter_and_button(gui):
    gui.open("yolo", classes=())
    panel = gui.window.class_panel
    panel._name_input.setText("  cat ")
    QTest.keyClick(panel._name_input, Qt.Key.Key_Return)
    panel._name_input.setText("dog")
    panel._add_btn.click()
    panel._name_input.setText("cat")
    panel._add_btn.click()
    assert gui.class_rows() == ["cat", "dog"]
    assert "already exists" in gui.status_message()
    assert gui.project()["class_list"] == ["cat", "dog"]


def test_class_names_with_odd_characters_are_refused(gui):
    gui.open("yolo")
    for name in ("a/b", "50%"):
        gui.window.class_panel._name_input.setText(name)
        gui.window.class_panel._add_btn.click()
    gui.draw("a/b", 50, 50, 100, 100)
    assert gui.class_rows() == ["cat", "dog"] and gui.boxes() == []
    assert "letters" in gui.status_message() and "letters" in gui.messages[-1][1]


def test_selected_class_is_preset_when_drawing(gui):
    gui.open("yolo")
    gui.select_class("dog")
    gui.class_choice = None
    gui.drag(50, 50, 100, 100)
    assert gui.dialogs[-1]._combo.currentText() == "dog"
    assert gui.boxes() == []


def test_selected_class_stays_selected_after_drawing_and_moving_on(gui):
    gui.open("yolo")
    gui.select_class("dog")
    gui.draw("dog", 50, 50, 100, 100)
    gui.press("D")
    current = gui.window.class_panel._list.currentItem()
    assert current is not None and current.data(Qt.ItemDataRole.UserRole) == "dog"


def test_class_colors_stay_different_after_deleting_one(gui):
    gui.open("yolo", classes=("cat", "dog", "bird"))
    gui.select_class("cat")
    gui.window.class_panel._delete_btn.click()
    gui.window.class_panel.class_added.emit("fish")
    colors = [gui.app._class_registry.get_color(c).name() for c in gui.class_rows()]
    assert len(set(colors)) == 3, colors


def test_set_group(gui):
    gui.open("coco")
    gui.draw("cat", 50, 50, 100, 100)
    gui.select_class("cat")
    gui.item_choice = "animal"
    gui.window.class_panel._group_btn.click()
    gui.save()
    assert {c["name"]: c.get("supercategory") for c in gui.coco()["categories"]}["cat"] == "animal"
    assert "animal" in gui.window.class_panel._list.item(0).text()


def test_deleting_an_unused_class_keeps_other_labels(gui, fmt):
    """YOLO files hold class numbers, so removing a class must not change what they mean."""
    gui.open(fmt, classes=("cat", "dog", "bird"))
    gui.draw("dog", 50, 50, 100, 100)
    gui.go("b.png")
    gui.draw("bird", 60, 60, 110, 110)
    gui.save()
    gui.start().open()
    gui.select_class("cat")
    gui.window.class_panel._delete_btn.click()
    gui.go("b.png")
    gui.draw("bird", 200, 200, 250, 250)
    gui.save()
    gui.start().open()
    assert [b[0] for b in gui.summary("a.png")] == ["dog"]
    assert [b[0] for b in gui.summary("b.png")] == ["bird", "bird"]


def _class_used_on_two_photos(gui, fmt):
    gui.open(fmt, classes=("cat", "dog", "bird"))
    gui.draw("cat", 50, 50, 100, 100)
    gui.draw("dog", 150, 50, 200, 100)
    gui.go("b.png")
    gui.draw("cat", 50, 50, 100, 100)
    gui.go("c.png")
    gui.draw("bird", 60, 60, 110, 110)
    gui.save()
    return gui.start().open()


def _names(gui):
    return [[b[0] for b in gui.summary(n)] for n in ("a.png", "b.png", "c.png")]


@pytest.mark.parametrize("choice, expected, classes", [
    ("cancel", [["cat", "dog"], ["cat"], ["bird"]], ["cat", "dog", "bird"]),
    ("delete", [["dog"], [], ["bird"]], ["dog", "bird"]),
    ("bird", [["bird", "dog"], ["bird"], ["bird"]], ["dog", "bird"]),
])
def test_deleting_a_class_in_use_asks(gui, fmt, choice, expected, classes):
    _class_used_on_two_photos(gui, fmt).on_class_in_use = choice
    gui.delete_class("cat")
    text = gui.dialogs[-1].findChildren(QLabel)[0].text()
    assert "2 annotations" in text and "2 photos" in text
    gui.check_in_sync()
    for _ in range(2):
        assert _names(gui) == expected
        assert gui.class_rows() == classes
        gui.save()
        gui.start().open()
    if choice == "delete":
        assert gui.status("b.png") == "todo"


def test_rename_class_on_every_photo(gui, fmt):
    _class_used_on_two_photos(gui, fmt)
    color = gui.app._class_registry.get_color("cat").name()
    gui.rename_class("cat", "kitten")
    expected = [["kitten", "dog"], ["kitten"], ["bird"]]
    assert gui.class_rows() == ["kitten", "dog", "bird"]
    assert gui.app._class_registry.get_color("kitten").name() == color
    assert any(r.startswith("kitten: (") for r in gui.list_rows()) or gui.photo == "c.png"
    for _ in range(2):
        assert _names(gui) == expected
        assert gui.class_rows() == ["kitten", "dog", "bird"]
        gui.start().open()
    assert gui.project()["class_list"] == ["kitten", "dog", "bird"]


def test_rename_by_double_click(gui):
    gui.open("yolo")
    gui.new_name = "kitten"
    rows = gui.window.class_panel._list
    pos = rows.visualItemRect(rows.item(0)).center()
    QTest.mouseClick(rows.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseDClick(rows.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    gui.process()
    assert gui.class_rows() == ["kitten", "dog"]


def test_rename_keeps_group_filter_undo_copy_and_coco_fields(gui):
    (gui.folder / "annotations_coco").mkdir()
    (gui.folder / "annotations_coco" / "annotations.json").write_text(json.dumps({
        "images": [{"id": 1, "file_name": "a.png", "width": 400, "height": 300}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [50, 50, 80, 60], "score": 0.5}],
        "categories": [{"id": 1, "name": "cat", "supercategory": "animal", "code": 7}],
    }))
    gui.open("coco", classes=())
    chosen = gui.window.sidebar._class_filter
    chosen.setCurrentIndex(chosen.findData("cat"))
    gui.click(80, 80)
    gui.press("Ctrl+C")
    gui.press("Delete")
    gui.rename_class("cat", "kitten")
    gui.press("Ctrl+Z")
    gui.press("Ctrl+V")
    gui.save()
    assert [b[0] for b in gui.summary()] == ["kitten", "kitten"] and gui.class_rows() == ["kitten"]
    assert chosen.currentData() == "kitten" and gui.project()["class_groups"] == {"kitten": "animal"}
    data = gui.coco()
    assert data["categories"] == [{"id": 1, "name": "kitten", "supercategory": "animal", "code": 7}]
    assert data["annotations"][0]["score"] == 0.5


@pytest.mark.parametrize("new", [None, "", "  ", "cat", " cat ", "a/b"])
def test_rename_to_nothing_the_same_or_an_odd_name_changes_nothing(gui, new):
    gui.open("yolo")
    gui.draw("cat", 50, 50, 100, 100)
    gui.rename_class("cat", new)
    assert gui.class_rows() == ["cat", "dog"] and gui.summary()[0][0] == "cat"
    assert bool(gui.messages) is (new == "a/b")


def test_rename_to_an_existing_class_asks_to_merge(gui, fmt):
    _class_used_on_two_photos(gui, fmt).answer_box = QMessageBox.StandardButton.Cancel
    gui.rename_class("cat", "bird")
    title, text = gui.messages[-1]
    assert title == "Merge Classes" and "2 annotations on 2 photos" in text
    assert _names(gui) == [["cat", "dog"], ["cat"], ["bird"]]
    gui.answer_box = QMessageBox.StandardButton.Yes
    gui.rename_class("cat", "bird")
    for _ in range(2):
        assert _names(gui) == [["bird", "dog"], ["bird"], ["bird"]]
        assert gui.class_rows() == ["dog", "bird"]
        gui.start().open()


def test_failed_rename_changes_nothing(gui, monkeypatch):
    _class_used_on_two_photos(gui, "yolo")
    monkeypatch.setattr(YoloIO, "write_classes_txt", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    gui.rename_class("cat", "kitten")
    assert gui.messages[-1][0] == "Class Not Renamed"
    assert gui.class_rows() == ["cat", "dog", "bird"] and _names(gui)[0] == ["cat", "dog"]


def test_undo_cannot_bring_back_a_deleted_class(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 50, 100, 100)
    gui.press("Ctrl+C")
    gui.on_class_in_use = "delete"
    gui.delete_class("cat")
    gui.press("Ctrl+Z")
    gui.press("Ctrl+V")
    assert gui.boxes() == [] and gui.class_rows() == ["dog"]


def test_class_stays_if_a_label_file_without_a_photo_uses_it(gui):
    gui.open("yolo")
    gui.draw("dog", 50, 50, 100, 100)
    gui.save()
    labels = gui.folder / "annotations_yolo"
    (labels / "gone.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    before = (labels / "a.txt").read_text()
    gui.delete_class("cat")
    assert "gone.txt" in gui.messages[-1][1]
    assert gui.class_rows() == ["cat", "dog"]
    assert (labels / "a.txt").read_text() == before


@pytest.mark.parametrize("choice", ["delete", "bird"])
@pytest.mark.parametrize("broken", ["a.txt", "c.txt", "classes.txt"])
def test_failed_class_deletion_changes_nothing(gui, monkeypatch, choice, broken):
    _class_used_on_two_photos(gui, "yolo").on_class_in_use = choice
    labels = gui.folder / "annotations_yolo"
    before = {p.name: p.read_text() for p in labels.iterdir()}
    real = Path.write_text

    def fail(path, *args, **kwargs):
        if path.name == broken:
            raise OSError("disk full")
        return real(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail)
        gui.delete_class("cat")
    assert gui.messages[-1][0] == "Class Not Deleted"
    expected = [["cat", "dog"], ["cat"], ["bird"]]
    assert _names(gui) == expected and gui.class_rows() == ["cat", "dog", "bird"]
    gui.check_in_sync()
    gui.save()
    assert {p.name: p.read_text() for p in labels.iterdir()} == before
    gui.start().open()
    assert _names(gui) == expected


def test_nothing_is_asked_if_the_class_cannot_be_deleted(gui):
    _class_used_on_two_photos(gui, "yolo").on_class_in_use = "delete"
    (gui.folder / "annotations_yolo" / "gone.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    asked = len(gui.dialogs)
    gui.delete_class("cat")
    assert "gone.txt" in gui.messages[-1][1] and len(gui.dialogs) == asked
    assert _names(gui) == [["cat", "dog"], ["cat"], ["bird"]]


# -- Drawing --

def test_draw_box(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    _near(gui.summary(), [("cat", 50, 40, 150, 120)])
    assert gui.list_rows()[0].startswith("cat: (")
    assert gui.status() == "has_boxes"
    gui.check_in_sync()


def test_draw_box_from_any_corner_and_past_the_edge(gui):
    gui.open("yolo")
    gui.draw("cat", 150, 120, 50, 40)
    gui.draw("dog", 300, 200, 500, 400)
    _near(gui.summary(), [("cat", 50, 40, 150, 120), ("dog", 300, 200, 400, 300)])
    gui.check_in_sync()


def test_cancelled_class_and_tiny_drag_add_nothing(gui):
    gui.open("yolo")
    gui.draw(None, 50, 40, 150, 120)
    gui.class_choice = "cat"
    gui.drag(50, 50, 51, 51)
    assert gui.boxes() == [] and gui.status() == "todo"
    assert gui.canvas._draw_rect_item is None


def test_new_class_from_the_draw_dialog(gui):
    gui.open("yolo")
    gui.draw("red fox", 50, 40, 150, 120)
    assert gui.class_rows() == ["cat", "dog", "red fox"]


def test_draw_polygon(gui):
    gui.open("yolo")
    gui.press("P")
    gui.polygon("cat", (50, 50), (150, 60), (100, 150))
    (box,) = gui.boxes()
    assert box.annotation_type == "polygon" and len(box.points) == 3
    _near(gui.summary(), [("cat", 50, 50, 150, 150)])
    assert "polygon (3 pts)" in gui.list_rows()[0]
    gui.check_in_sync()


@pytest.mark.parametrize("how", ["escape", "right click", "two points"])
def test_cancel_polygon(gui, how):
    gui.open("yolo")
    gui.press("P")
    gui.click(50, 50)
    gui.click(150, 60)
    if how == "escape":
        QTest.keyClick(gui.canvas, Qt.Key.Key_Escape)
    elif how == "right click":
        gui.click(200, 200, Qt.MouseButton.RightButton)
    else:
        gui.double_click(150, 60)
    assert gui.boxes() == [] and not gui.canvas._drawing_polygon
    assert gui.canvas._polygon_preview_items == []


def test_drawing_tools_exclude_each_other(gui):
    gui.open("yolo")
    gui.press("P")
    assert gui.window._polygon_action.isChecked() and not gui.window._draw_action.isChecked()
    gui.press("B")
    assert gui.window._draw_action.isChecked() and not gui.window._polygon_action.isChecked()
    gui.press("B")
    gui.drag(50, 50, 120, 120)
    assert gui.boxes() == []


# -- Selecting, moving, resizing --

@pytest.fixture
def two_boxes(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 50, 120, 110)
    gui.draw("dog", 200, 150, 300, 230)
    return gui


def test_click_selects_and_delete_removes(two_boxes):
    two_boxes.click(80, 80)
    assert two_boxes.window.box_list_panel._list.currentRow() == 0
    two_boxes.press("Delete")
    assert [b[0] for b in two_boxes.summary()] == ["dog"]
    two_boxes.check_in_sync()


def test_delete_key_removes_the_annotation_selected_in_the_list(two_boxes):
    two_boxes.click(250, 190)
    two_boxes.select_row(0)
    two_boxes.press("Delete")
    assert [b[0] for b in two_boxes.summary()] == ["dog"]


def test_delete_button_under_the_list(two_boxes):
    two_boxes.select_row(1)
    two_boxes.window.box_list_panel._delete_btn.click()
    assert [b[0] for b in two_boxes.summary()] == ["cat"]


def test_nothing_is_deleted_without_a_selection(two_boxes):
    two_boxes.press("B")
    two_boxes.click(10, 290)
    two_boxes.press("Delete")
    two_boxes.window.box_list_panel._delete_btn.click()
    assert len(two_boxes.boxes()) == 2


def test_move_box(two_boxes):
    two_boxes.click(80, 80)
    two_boxes.drag(80, 80, 110, 100)
    _near(two_boxes.summary()[:1], [("cat", 80, 70, 150, 130)])
    two_boxes.check_in_sync()
    assert two_boxes.window.box_list_panel._list.currentRow() == 0


def test_move_past_the_edge_keeps_screen_and_file_the_same(two_boxes):
    two_boxes.click(80, 80)
    two_boxes.drag(80, 80, 5, 5)
    _near(two_boxes.summary()[:1], [("cat", 0, 0, 70, 60)])
    two_boxes.check_in_sync()
    two_boxes.drag(30, 30, 399, 299)
    _near(two_boxes.summary()[:1], [("cat", 330, 240, 400, 300)])
    two_boxes.check_in_sync()


def test_resize_past_the_edge_stops_there(two_boxes):
    two_boxes.click(250, 190)
    two_boxes.drag(300, 230, 450, 340)
    _near(two_boxes.summary()[1:], [("dog", 200, 150, 400, 300)])
    two_boxes.check_in_sync()


def test_paste_near_the_edge_keeps_the_size(gui):
    gui.open("yolo")
    gui.draw("cat", 330, 240, 395, 295)
    gui.press("Ctrl+C")
    gui.press("Ctrl+V")
    first, second = gui.boxes()
    assert second.width == pytest.approx(first.width) and second.height == pytest.approx(first.height)
    assert (second.xmin, second.ymin) != (first.xmin, first.ymin)
    gui.check_in_sync()


@pytest.mark.parametrize("handle, start, expected", [
    ("tl", (50, 50), (60, 65, 120, 110)), ("tr", (120, 50), (50, 65, 130, 110)),
    ("bl", (50, 110), (60, 50, 120, 125)), ("br", (120, 110), (50, 50, 130, 125)),
    ("t", (85, 50), (50, 65, 120, 110)), ("b", (85, 110), (50, 50, 120, 125)),
    ("l", (50, 80), (60, 50, 120, 110)), ("r", (120, 80), (50, 50, 130, 110)),
])
def test_resize_with_every_handle(two_boxes, handle, start, expected):
    two_boxes.click(80, 80)
    two_boxes.drag(*start, start[0] + 10, start[1] + 15)
    _near(two_boxes.summary()[:1], [("cat", *expected)], 3)
    two_boxes.check_in_sync()


def test_move_polygon_and_its_points(gui):
    gui.open("yolo")
    gui.press("P")
    gui.polygon("cat", (50, 50), (150, 60), (100, 150))
    gui.drag(150, 60, 180, 40)
    _near(gui.summary(), [("cat", 50, 40, 180, 150)])
    gui.drag(105, 80, 125, 90)
    _near(gui.summary(), [("cat", 70, 50, 200, 160)], 3)
    gui.check_in_sync()


# -- Changing the class --

def test_edit_class_with_e(two_boxes):
    two_boxes.click(80, 80)
    two_boxes.class_choice = "dog"
    two_boxes.press("E")
    assert [b[0] for b in two_boxes.summary()] == ["dog", "dog"]


def test_edit_class_of_the_annotation_selected_in_the_list(two_boxes):
    two_boxes.click(250, 190)
    two_boxes.select_row(0)
    two_boxes.class_choice = "dog"
    two_boxes.press("E")
    assert [b[0] for b in two_boxes.summary()] == ["dog", "dog"]


def test_class_box_under_the_list_follows_the_selection(two_boxes):
    combo = two_boxes.window.box_list_panel._class_combo
    two_boxes.click(250, 190)
    assert combo.currentText() == "dog"
    two_boxes.click(80, 80)
    assert combo.currentText() == "cat"


def test_change_class_with_the_class_box(two_boxes):
    two_boxes.click(250, 190)
    two_boxes.window.box_list_panel._class_combo.setCurrentText("cat")
    assert [b[0] for b in two_boxes.summary()] == ["cat", "cat"]
    two_boxes.check_in_sync()


@pytest.mark.parametrize("how", ["E", "double-click", "class box"])
def test_change_class_to_a_new_one(two_boxes, how):
    two_boxes.class_choice = "red fox"
    two_boxes.click(80, 80)
    if how == "E":
        two_boxes.press("E")
    elif how == "double-click":
        two_boxes.double_click(80, 80)
    else:
        combo = two_boxes.window.box_list_panel._class_combo
        combo.setCurrentIndex(combo.count() - 1)
    assert two_boxes.dialogs[-1].windowTitle() == "Edit Class"
    assert [b[0] for b in two_boxes.summary()] == ["red fox", "dog"]
    assert two_boxes.class_rows() == ["cat", "dog", "red fox"]
    assert two_boxes.window.box_list_panel._class_combo.currentText() == "red fox"
    two_boxes.check_in_sync()
    two_boxes.press("Ctrl+Z")
    assert [b[0] for b in two_boxes.summary()] == ["cat", "dog"]


def test_edit_class_starts_at_the_current_class_and_can_be_cancelled(two_boxes):
    two_boxes.class_choice = None
    two_boxes.click(250, 190)
    two_boxes.press("E")
    assert two_boxes.dialogs[-1]._combo.currentText() == "dog"
    combo = two_boxes.window.box_list_panel._class_combo
    combo.setCurrentIndex(combo.count() - 1)
    assert combo.currentText() == "dog"
    assert [b[0] for b in two_boxes.summary()] == ["cat", "dog"]


def test_mouse_wheel_does_not_change_the_class_or_format(two_boxes):
    two_boxes.click(80, 80)
    for combo in (two_boxes.window.box_list_panel._class_combo, two_boxes.window._format_combo):
        pos = QPointF(10, 10)
        for step in (120, -120, -120):
            QApplication.sendEvent(combo, QWheelEvent(
                pos, QPointF(combo.mapToGlobal(pos)), QPoint(), QPoint(0, step), Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert [b[0] for b in two_boxes.summary()] == ["cat", "dog"]
    assert two_boxes.window._format_combo.currentData() == "yolo"


def test_clicking_a_box_is_not_a_change(gui):
    """It must not add an undo step, or drop a mask the app can't edit."""
    mask = {"size": [300, 400], "counts": "abc"}
    (gui.folder / "annotations_coco").mkdir()
    (gui.folder / "annotations_coco" / "annotations.json").write_text(json.dumps({
        "images": [{"id": 1, "file_name": "a.png", "width": 400, "height": 300}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [50, 50, 80, 60], "segmentation": mask}],
        "categories": [{"id": 1, "name": "cat"}],
    }))
    gui.open("coco", classes=())
    for _ in range(3):
        gui.click(80, 80)
    gui.click(50, 50)  # a handle
    assert gui.boxes()[0].extra["segmentation"] == mask
    assert not gui.app._canvas_ctrl.can_undo


# -- Right-click menu --

def test_context_menu(two_boxes):
    two_boxes.class_choice = "dog"
    two_boxes.right_click_menu(80, 80, "Edit Class")
    assert [b[0] for b in two_boxes.summary()] == ["dog", "dog"]
    two_boxes.right_click_menu(80, 80, "Copy Annotation")
    two_boxes.press("Ctrl+V")
    _near(two_boxes.summary()[2:], [("dog", 65, 65, 135, 125)])
    two_boxes.right_click_menu(250, 190, "Delete")
    assert len(two_boxes.boxes()) == 2
    two_boxes.check_in_sync()


# -- Copy and paste --

def test_copy_and_paste_on_this_and_another_photo(two_boxes):
    two_boxes.click(80, 80)
    two_boxes.press("Ctrl+C")
    two_boxes.press("Ctrl+V")
    two_boxes.press("D")
    two_boxes.press("Ctrl+V")
    _near(two_boxes.summary("a.png")[2:], [("cat", 65, 65, 135, 125)])
    _near(two_boxes.summary("b.png"), [("cat", 65, 65, 135, 125)])
    two_boxes.check_in_sync()


def test_copy_the_annotation_selected_in_the_list(two_boxes):
    two_boxes.click(250, 190)
    two_boxes.select_row(0)
    two_boxes.press("Ctrl+C")
    two_boxes.press("Ctrl+V")
    assert two_boxes.summary()[-1][0] == "cat"


def test_paste_outside_a_smaller_photo_makes_no_empty_box(two_boxes):
    add_photos(two_boxes.folder, "small.png", size=(100, 80))
    two_boxes.open()
    two_boxes.go("a.png")
    two_boxes.click(250, 190)
    two_boxes.press("Ctrl+C")
    two_boxes.go("small.png")
    two_boxes.press("Ctrl+V")
    assert all(b.width > 0 and b.height > 0 for b in two_boxes.boxes())


# -- Undo and redo --

def test_undo_and_redo_every_kind_of_change(two_boxes):
    states = [two_boxes.summary()]
    two_boxes.click(80, 80)
    two_boxes.drag(80, 80, 110, 100)
    states.append(two_boxes.summary())
    two_boxes.class_choice = "dog"
    two_boxes.press("E")
    states.append(two_boxes.summary())
    two_boxes.press("Ctrl+C")
    two_boxes.press("Ctrl+V")
    states.append(two_boxes.summary())
    two_boxes.press("Delete")
    states.append(two_boxes.summary())
    for expected in reversed(states[:-1]):
        two_boxes.press("Ctrl+Z")
        assert two_boxes.summary() == expected
        two_boxes.check_in_sync()
    for expected in states[1:]:
        two_boxes.press("Ctrl+Shift+Z")
        assert two_boxes.summary() == expected
        two_boxes.check_in_sync()


# -- Review status --

def test_clean_draft_and_ignore_buttons(gui):
    gui.open("coco")
    gui.press("C")
    assert gui.status() == "clean" and gui.window._clean_action.isChecked()
    gui.press("C")
    assert gui.status() == "todo" and not gui.window._clean_action.isChecked()
    gui.press("C")
    gui.press("I")
    gui.drag(50, 50, 120, 120)
    assert gui.boxes()[0].ignore and gui.status() == "clean"
    assert gui.list_rows()[0].startswith("Ignore region")
    gui.press("I")
    gui.draw("cat", 200, 100, 260, 160)
    assert gui.status() == "has_boxes" and not gui.window._clean_action.isChecked()
    assert not gui.window._approve_action.isEnabled()


@pytest.mark.parametrize("how", ["class box", "E"])
def test_giving_an_ignore_region_a_class_updates_the_status(gui, how):
    gui.open("coco")
    gui.press("C")
    gui.press("I")
    gui.drag(50, 50, 120, 120)
    if how == "E":
        gui.class_choice = "dog"
        gui.press("E")
    else:
        gui.window.box_list_panel._class_combo.setCurrentText("dog")
    assert gui.status() == "has_boxes"
    assert not gui.window._clean_action.isChecked()
    assert "a.png" not in gui.project()["review_status"] or gui.project()["review_status"]["a.png"] != "clean"


# -- Saving --

def test_autosave_writes_the_file(gui, fmt):
    gui.open(fmt)
    gui.draw("dog", 100, 60, 200, 120)
    folder = gui.folder / f"annotations_{fmt}"
    path = folder / {"yolo": "a.txt", "voc": "a.xml", "coco": "annotations.json"}[fmt]
    for _ in range(30):
        if path.exists():
            break
        QTest.qWait(50)
    text = path.read_text()
    if fmt == "yolo":
        number, *values = text.split()
        assert number == "1" and (folder / "classes.txt").read_text().split() == ["cat", "dog"]
        assert [float(v) for v in values] == pytest.approx([0.375, 0.3, 0.25, 0.2], abs=0.01)
    elif fmt == "voc":
        assert "<name>dog</name>" in text and "<width>400</width>" in text
    else:
        (found,) = json.loads(text)["annotations"]
        assert found["bbox"] == pytest.approx([100, 60, 100, 60], abs=2)


def test_everything_survives_a_restart(gui, fmt):
    gui.open(fmt)
    gui.draw("cat", 50, 40, 150, 120)
    gui.go("b.png")
    gui.press("P")
    gui.polygon("dog", (50, 50), (150, 60), (100, 150))
    gui.go("c.png")
    gui.press("C")
    gui.start().open()
    _near(gui.summary("a.png"), [("cat", 50, 40, 150, 120)])
    _near(gui.summary("b.png"), [("dog", 50, 50, 150, 150)])
    assert [gui.status(n) for n in ("a.png", "b.png", "c.png")] == ["has_boxes", "has_boxes", "clean"]


def test_export_all_reports_a_failed_write(gui, monkeypatch):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.save()

    def refuse(*_args, **_kwargs):
        raise PermissionError("read-only folder")

    monkeypatch.setattr(gui.app._io_router, "save_all", refuse)
    gui.menu("Export All...")
    assert "read-only" in gui.status_message() + str(gui.messages)


# -- Formats --

@pytest.mark.parametrize("fmt, new", [
    ("yolo", "voc"), ("yolo", "coco"), ("voc", "yolo"), ("voc", "coco"), ("coco", "yolo"), ("coco", "voc"),
])
def test_switch_format_converts_everything(gui, fmt, new):
    gui.open(fmt)
    gui.draw("cat", 50, 40, 150, 120)
    gui.go("b.png")
    gui.draw("dog", 100, 60, 200, 120)
    gui.window._format_combo.setCurrentIndex(gui.window._format_combo.findData(new))
    gui.start().open()
    assert gui.window._format_combo.currentData() == new
    _near(gui.summary("a.png"), [("cat", 50, 40, 150, 120)])
    _near(gui.summary("b.png"), [("dog", 100, 60, 200, 120)])


def test_cancelled_format_switch_changes_nothing(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.on_switch = "cancel"
    gui.window._format_combo.setCurrentIndex(gui.window._format_combo.findData("coco"))
    assert gui.window._format_combo.currentData() == "yolo"
    assert not (gui.folder / "annotations_coco").exists()


def test_start_new_after_a_format_switch_begins_empty(gui):
    """"Start new annotations (keep existing)": nothing is carried over, nothing is lost."""
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.go("b.png")
    gui.on_switch = "new"
    gui.window._format_combo.setCurrentIndex(gui.window._format_combo.findData("coco"))
    assert gui.summary("a.png") == []
    gui.draw("dog", 100, 60, 200, 120)
    gui.save()
    assert len(gui.coco()["annotations"]) == 1
    assert (gui.folder / "annotations_yolo" / "a.txt").read_text().startswith("0 ")


def test_start_new_keeps_older_annotations_of_that_format(gui):
    gui.open("coco")
    gui.draw("cat", 50, 40, 150, 120)
    combo = gui.window._format_combo
    combo.setCurrentIndex(combo.findData("yolo"))
    gui.on_switch = "new"
    combo.setCurrentIndex(combo.findData("coco"))
    assert gui.boxes() == []
    kept = json.loads((gui.folder / "annotations_coco_backup_1" / "annotations.json").read_text())
    assert len(kept["annotations"]) == 1


def test_failed_format_switch_is_reported_and_stays_in_the_old_format(gui, monkeypatch):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.save()

    def refuse(*_args, **_kwargs):
        raise PermissionError("read-only folder")

    monkeypatch.setattr(gui.app._io_router, "save_all", refuse)
    gui.window._format_combo.setCurrentIndex(gui.window._format_combo.findData("coco"))
    assert "read-only" in gui.status_message() + str(gui.messages)
    assert gui.window._format_combo.currentData() == "yolo"
    assert gui.app._io_router.format.value == "yolo"


def test_polygons_warn_before_voc(gui):
    gui.open("yolo")
    gui.press("P")
    gui.polygon("cat", (50, 50), (150, 60), (100, 150))
    gui.answer_box = gui.answer_box.No
    gui.window._format_combo.setCurrentIndex(gui.window._format_combo.findData("voc"))
    assert gui.messages[-1][0] == "Polygon Data Loss"
    assert gui.window._format_combo.currentData() == "yolo"


# -- Existing annotations --

def _with_existing(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.save()
    return gui.start()


def test_create_new_does_not_load_or_change_the_existing_ones(gui):
    _with_existing(gui).on_detected = "new"
    before = (gui.folder / "annotations_yolo" / "a.txt").read_text()
    gui.open()
    assert gui.boxes() == []
    assert "annotations_yolo_backup_1" in gui.status_message()
    gui.draw("dog", 200, 100, 260, 160)
    gui.save()
    assert (gui.folder / "annotations_yolo_backup_1" / "a.txt").read_text() == before
    assert (gui.folder / "annotations_yolo" / "a.txt").read_text().startswith("1 ")

    gui.start().open()  # and once more: the first backup stays
    assert (gui.folder / "annotations_yolo_backup_1" / "a.txt").read_text() == before
    assert (gui.folder / "annotations_yolo_backup_2" / "a.txt").exists()
    assert gui.class_rows() == ["cat", "dog"]


def test_create_new_also_puts_the_clean_marks_aside(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.go("b.png")
    gui.press("C")
    gui.start().on_detected = "new"
    gui.open()
    assert {gui.status(n) for n in ("a.png", "b.png", "c.png")} == {"todo"}
    kept = json.loads((gui.folder / "alchemyannotate_project_backup_1.json").read_text())
    assert kept["review_status"] == {"b.png": "clean"}


def test_cancel_does_not_open_the_folder(gui):
    _with_existing(gui).on_detected = "cancel"
    gui.open()
    assert gui.photo is None


def test_cancel_stays_in_the_folder_that_is_open(gui, tmp_path_factory):
    _with_existing(gui)
    first, other = gui.folder, tmp_path_factory.mktemp("other")
    add_photos(other, "z.png")
    gui.folder = other
    gui.open("yolo")
    gui.on_detected, gui.folder = "cancel", first
    gui.open()
    assert gui.photo == "z.png" and gui.app._image_loader.folder == other


# -- View --

def test_labels_on_the_photo(gui):
    gui.open("yolo")
    gui.draw("cat", 50, 40, 150, 120)
    gui.press("L")
    assert [t.text() for t in gui.canvas._label_items.values()] == ["cat"]
    gui.press("D")
    assert gui.canvas._label_items == {}
    gui.press("A")
    assert len(gui.canvas._label_items) == 1
    gui.press("L")
    assert gui.canvas._label_items == {}


def test_statistics(gui):
    gui.open("coco")
    gui.draw("cat", 50, 40, 150, 120)
    gui.draw("cat", 200, 40, 250, 120)
    gui.press("D")
    gui.press("C")
    gui.menu("Annotation Statistics...")
    title, text = gui.messages[-1]
    plain = re.sub("<[^>]+>|&nbsp;", "", text.replace("<br>", "\n"))
    assert "Images: 2 finished / 3 total" in plain
    assert "Checked and clean: 1" in plain and "To do: 1" in plain
    assert "Annotations: 2 (2 boxes, 0 polygons)" in plain and "cat: 2" in plain


def test_statistics_count_photos_that_were_not_opened(gui):
    """Counts must be right after a restart too, whatever was chosen at the start."""
    _with_existing(gui).open()
    gui.menu("Annotation Statistics...")
    assert "Annotations:</b> 1" in gui.messages[-1][1]


# -- Shortcuts and help --

def _help_text(gui, monkeypatch):
    shown = []
    monkeypatch.setattr(QDialog, "exec", lambda d: shown.append(d.findChild(QTextBrowser).toPlainText()))
    gui.press("F1")
    return shown[0]


SHORTCUTS = [
    "Ctrl+O", "Ctrl+S", "Ctrl+Q", "Ctrl+I", "Delete", "B", "P", "I", "C", "V", "E", "L", "O", "A", "D", "Left",
    "Right", "Ctrl+0", "Ctrl++", "Ctrl+-", "Ctrl+Z", "Ctrl+Shift+Z", "Ctrl+C", "Ctrl+V", "F1",
]


@pytest.mark.parametrize("keys", SHORTCUTS)
def test_shortcut_belongs_to_exactly_one_action(gui, keys):
    assert len(gui.actions_for(keys)) == 1


def test_help_and_readme_list_every_shortcut(gui, monkeypatch):
    help_text = _help_text(gui, monkeypatch)
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    table = readme.split("### Keyboard Shortcuts")[1].split("---\n\n## Project File")[0]
    for text, name in ((help_text, "help"), (table, "README")):
        words = set(re.findall(r"Ctrl\+Shift\+Z|Ctrl\+[+\-0A-Z]|F1|\w+", text))
        missing = [k for k in SHORTCUTS if k not in words]
        assert not missing, f"{name} does not list {missing}"


def test_shortcuts_do_not_act_before_a_folder_is_open(gui):
    for keys in SHORTCUTS:
        if keys not in ("Ctrl+O", "Ctrl+Q", "F1", "V"):  # V is off without a draft
            gui.press(keys)
    gui.menu("Export All...")
    gui.menu("Export Training Data...")
    gui.menu("Annotation Statistics...")
    assert gui.photo is None


# -- What is on screen --

def test_colors_on_screen(gui):
    gui.open("coco")
    gui.draw("cat", 50, 50, 150, 150)
    gui.draw("dog", 200, 50, 300, 150)
    cat, dog = (gui.app._class_registry.get_color(n) for n in ("cat", "dog"))
    boxes = gui.summary()
    assert is_close(gui.color_at(boxes[0][1], 100), cat)
    assert not is_close(gui.color_at(250, 100), "#ffffff", 10)  # the selected box is tinted
    assert is_close(gui.color_at(100, 100), "#ffffff", 5)
    gui.class_choice = "cat"
    gui.press("E")
    gui.click(100, 100)
    assert is_close(gui.color_at(boxes[1][1], 100), cat) and not is_close(cat, dog)


def test_overview_shows_the_photo_and_the_zoomed_part(gui):
    picture = QPixmap(400, 300)
    picture.fill(QColor("white"))
    painter = QPainter(picture)
    painter.fillRect(0, 0, 200, 300, QColor("#d02020"))
    painter.end()
    picture.save(str(gui.folder / "a.png"))
    gui.open("yolo")
    for _ in range(6):
        gui.press("Ctrl++")
    overview = gui.canvas._overview
    assert overview.isVisible()
    image = overview.grab().toImage()
    left, right = (image.pixelColor(int(image.width() * x), int(image.height() * 0.1)) for x in (0.1, 0.9))
    assert left.red() > left.green() + 60 and abs(right.red() - right.green()) < 15
    marker = overview.marker_rect()
    edge = image.pixelColor(round(marker.left()), round(marker.center().y()))
    assert edge.red() > 180 and edge.green() > 160 and edge.blue() < 120


# -- COCO ids --

def _coco_with_ids(gui):
    (gui.folder / "annotations_coco").mkdir()
    (gui.folder / "annotations_coco" / "annotations.json").write_text(json.dumps({
        "images": [
            {"id": 70, "file_name": "c.png", "width": 400, "height": 300},
            {"id": 12, "file_name": "b.png", "width": 400, "height": 300},
        ],
        "annotations": [
            {"id": 900, "image_id": 70, "category_id": 8, "bbox": [10, 10, 50, 50]},
            {"id": 31, "image_id": 12, "category_id": 0, "bbox": [20, 20, 50, 50]},
            {"id": 32, "image_id": 12, "category_id": 8, "bbox": [90, 90, 50, 50]},
        ],
        "categories": [{"id": 8, "name": "cat"}, {"id": 0, "name": "dog"}],
    }))
    return gui.open("coco", classes=())


def _ids(gui):
    data = gui.coco()
    photos = {i["id"]: i["file_name"] for i in data["images"]}
    names = {c["id"]: c["name"] for c in data["categories"]}
    found = {a["id"]: (photos[a["image_id"]], names[a["category_id"]]) for a in data["annotations"]}
    assert len(found) == len(data["annotations"]) and len(photos) == len(data["images"])
    return photos, names, found


def test_coco_ids_stay_the_same(gui):
    """Other tools and prediction files refer to these numbers."""
    _coco_with_ids(gui)
    gui.go("a.png")
    gui.draw("bird", 50, 50, 100, 100)
    gui.save()
    photos = {70: "c.png", 12: "b.png", 71: "a.png"}
    names = {8: "cat", 0: "dog", 9: "bird"}
    found = {900: ("c.png", "cat"), 31: ("b.png", "dog"), 32: ("b.png", "cat"), 901: ("a.png", "bird")}
    assert _ids(gui) == (photos, names, found)

    gui.start().open()
    gui.go("b.png")
    gui.click(40, 40)
    gui.press("Delete")
    gui.rename_class("cat", "kitten")
    gui.save()
    del found[31]
    names[8] = "kitten"
    assert _ids(gui) == (photos, names, {i: (p, c.replace("cat", "kitten")) for i, (p, c) in found.items()})
    gui.press("Ctrl+Z")
    gui.save()
    assert _ids(gui)[2][31] == ("b.png", "dog")


def test_pasted_and_imported_annotations_get_their_own_ids(gui, monkeypatch):
    _coco_with_ids(gui)
    gui.go("c.png")
    gui.click(30, 30)
    gui.press("Ctrl+C")
    gui.press("Ctrl+V")
    other = gui.folder / "other.json"
    other.write_text(json.dumps({
        "images": [{"id": 70, "file_name": "a.png", "width": 400, "height": 300}],
        "annotations": [{"id": 900, "image_id": 70, "category_id": 8, "bbox": [10, 10, 50, 50], "score": 0.5}],
        "categories": [{"id": 8, "name": "dog"}],
    }))
    monkeypatch.setattr(ImportDialog, "exec", lambda d: ImportDialog.DialogCode.Accepted)
    gui.picked_path = str(other)
    gui.press("Ctrl+I")
    gui.save()
    photos, names, found = _ids(gui)
    assert photos == {70: "c.png", 12: "b.png", 71: "a.png"} and names == {8: "cat", 0: "dog"}
    assert found[900] == ("c.png", "cat") and len(found) == 5
    assert ("a.png", "dog") in found.values()


def test_training_export_leaves_the_working_ids_alone(gui):
    _coco_with_ids(gui)
    gui.save()
    before = [(b.coco_id, b.class_name) for n in ("b.png", "c.png") for b in gui.boxes(n)]
    result = export_training_data(
        gui.app._annotation_store.annotations_to_save(), gui.app._image_loader.image_list, gui.folder,
        gui.folder / "out", ["cat", "dog"], {}, ExportOptions(), gui.app._io_router.coco_metadata)
    data = json.loads((result.folder / "annotations.json").read_text())
    assert [(c["id"], c["name"]) for c in data["categories"]] == [(1, "cat"), (2, "dog")]
    assert {i["id"] for i in data["images"]} == {70, 12}
    assert [(b.coco_id, b.class_name) for n in ("b.png", "c.png") for b in gui.boxes(n)] == before
    assert gui.app._io_router.coco_metadata.category_ids == {"cat": 8, "dog": 0}


# -- Importing labels for photos with a rotation tag --

STORED = (30, 20, 110, 60)  # the red area, in stored pixels of a 400 x 300 photo


def _tagged_photo(path, orientation):
    """A photo with a red area and a rotation tag. Returns the size and area on the turned photo."""
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.fillRect(STORED[0], STORED[1], STORED[2] - STORED[0], STORED[3] - STORED[1], QColor("red"))
    painter.end()
    image.save(str(path), quality=100)
    entry = struct.pack("<HHIHH", 0x112, 3, 1, orientation, 0)
    exif = b"Exif\0\0II*\0\x08\0\0\0" + struct.pack("<H", 1) + entry + b"\0" * 4
    data = path.read_bytes()
    path.write_bytes(data[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + data[2:])

    reader = QImageReader(str(path))
    reader.setAutoTransform(True)  # what other programs show
    turned = reader.read()
    red = [(x, y) for x in range(0, turned.width()) for y in range(0, turned.height())
           if turned.pixelColor(x, y).green() < 120]
    xs, ys = [p[0] for p in red], [p[1] for p in red]
    return (turned.width(), turned.height()), (min(xs), min(ys), max(xs) + 1, max(ys) + 1)


def _import(gui, monkeypatch, path, answer=None, yolo=False):
    """Import a file. Returns the dialog."""
    shown = []

    def run(dialog):
        shown.append(dialog)
        for button in dialog._rotation_group.buttons():
            if answer:
                button.setChecked(button.property("choice") == answer)
        return ImportDialog.DialogCode.Accepted

    monkeypatch.setattr(ImportDialog, "exec", run)
    gui.picked_path = str(path)
    gui.menu("Import YOLO Labels Folder..." if yolo else "Import COCO File...")
    return shown[0] if shown else None


def _labels(path, photos, **extra):
    """A COCO file. photos: {name: (size, box)}"""
    path.write_text(json.dumps({
        "images": [{"id": i, "file_name": n, "width": s[0], "height": s[1]} for i, (n, (s, _)) in enumerate(photos.items())],
        "annotations": [
            {"id": i, "image_id": i, "category_id": 1, "bbox": [b[0], b[1], b[2] - b[0], b[3] - b[1]],
             "segmentation": [[b[0], b[1], b[2], b[1], b[2], b[3]]]}
            for i, (_, (_, b)) in enumerate(photos.items())
        ],
        "categories": [{"id": 1, "name": "cat"}], **extra,
    }))
    return path


@pytest.mark.parametrize("orientation", range(2, 9))
@pytest.mark.parametrize("yolo", [False, True])
def test_labels_made_on_the_turned_photo_are_turned_to_fit(gui, monkeypatch, orientation, yolo):
    size, area = _tagged_photo(gui.folder / "r.jpg", orientation)
    gui.open("coco")
    if yolo:
        labels = gui.folder / "labels"
        labels.mkdir()
        cx, cy = (area[0] + area[2]) / 2 / size[0], (area[1] + area[3]) / 2 / size[1]
        (labels / "r.txt").write_text(f"0 {cx} {cy} {(area[2] - area[0]) / size[0]} {(area[3] - area[1]) / size[1]}\n")
        (labels / "classes.txt").write_text("cat\n")
        dialog = _import(gui, monkeypatch, labels, "turned", yolo=True)
    else:
        dialog = _import(gui, monkeypatch, _labels(gui.folder / "x.json", {"r.jpg": (size, area)}), "turned")
    # The size in a COCO file gives photos on their side away, so nothing needs to be asked
    assert bool(dialog._rotation_group.buttons()) is (yolo or orientation < 5)
    (found,) = gui.summary("r.jpg")
    assert all(abs(a - b) <= 2 for a, b in zip(found[1:], STORED)), found
    box = gui.boxes("r.jpg")[0]
    assert all(STORED[0] - 2 <= x <= STORED[2] + 2 and STORED[1] - 2 <= y <= STORED[3] + 2 for x, y in box.points)


@pytest.mark.parametrize("answer, expected", [("stored", 1), ("skip", 0), (None, 0)])
def test_upside_down_photo_asks_and_skips_by_default(gui, monkeypatch, answer, expected):
    _tagged_photo(gui.folder / "r.jpg", 3)
    gui.open("coco")
    path = _labels(gui.folder / "x.json", {"r.jpg": ((400, 300), STORED), "a.png": ((400, 300), STORED)})
    dialog = _import(gui, monkeypatch, path, answer)
    assert "1 photo has a rotation tag" in " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert len(gui.boxes("r.jpg")) == expected and len(gui.boxes("a.png")) == 1
    if expected:
        assert gui.summary("r.jpg")[0][1:] == STORED


@pytest.mark.parametrize("why", ["AlchemyDetect", "AlchemyAnnotate", "a photo on its side"])
def test_labels_made_on_stored_photos_are_used_as_they_are(gui, monkeypatch, why):
    _tagged_photo(gui.folder / "r.jpg", 3)
    _tagged_photo(gui.folder / "s.jpg", 6)
    gui.open("coco")
    photos, extra = {"r.jpg": ((400, 300), STORED)}, {}
    if why == "AlchemyDetect":
        extra = {"info": {"description": "AlchemyDetect predictions"}}
    elif why == "a photo on its side":
        photos["s.jpg"] = ((400, 300), STORED)
    path = _labels(gui.folder / "x.json", photos, **extra)
    if why == "AlchemyAnnotate":
        data = json.loads(path.read_text())
        data["images"][0]["alchemyannotate_status"] = "has_boxes"
        path.write_text(json.dumps(data))
    dialog = _import(gui, monkeypatch, path)
    assert not dialog._rotation_group.buttons()
    assert gui.summary("r.jpg")[0][1:] == STORED


def test_file_with_both_ways_of_counting_skips_what_is_unclear(gui, monkeypatch):
    _tagged_photo(gui.folder / "r.jpg", 3)
    _tagged_photo(gui.folder / "s.jpg", 6)
    size, area = _tagged_photo(gui.folder / "t.jpg", 6)
    gui.open("coco")
    dialog = _import(gui, monkeypatch, _labels(gui.folder / "x.json", {
        "r.jpg": ((400, 300), STORED), "s.jpg": ((400, 300), STORED), "t.jpg": (size, area)}))
    assert "r.jpg" in dialog.findChildren(QLabel)[0].text()
    assert gui.boxes("r.jpg") == []
    for name in ("s.jpg", "t.jpg"):
        assert all(abs(a - b) <= 2 for a, b in zip(gui.summary(name)[0][1:], STORED)), name


def test_mask_that_cannot_be_turned_skips_the_photo(gui, monkeypatch):
    _tagged_photo(gui.folder / "r.jpg", 3)
    gui.open("coco")
    path = _labels(gui.folder / "x.json", {"r.jpg": ((400, 300), STORED)})
    data = json.loads(path.read_text())
    data["annotations"][0]["segmentation"] = {"size": [300, 400], "counts": "abc"}
    path.write_text(json.dumps(data))
    _import(gui, monkeypatch, path, "turned")
    assert gui.boxes("r.jpg") == [] and "r.jpg" in gui.messages[-1][1]


# -- Damaged or unusual files --

@pytest.mark.parametrize("fmt, name, content", [
    ("yolo", "a.txt", "zero 0.5 0.5 0.1 0.1\n"),
    ("voc", "a.xml", "<annotation><object>"),
    ("coco", "annotations.json", "{ not json"),
])
def test_damaged_annotation_file_is_reported_and_never_overwritten(gui, fmt, name, content):
    folder = gui.folder / f"annotations_{fmt}"
    folder.mkdir()
    (folder / name).write_text(content)
    gui.open(fmt)
    assert name in gui.status_message() + str(gui.messages)
    if gui.photo == "a.png":
        gui.draw("cat", 50, 40, 150, 120)
        gui.save()
    kept = [p.read_text() for p in folder.iterdir() if p.name.startswith(name)]
    assert content in kept


@pytest.mark.parametrize("name", ["R&D <new>", "\u732b", "a b-c_1"])
def test_unusual_class_names_survive(gui, fmt, name):
    """Such names come from files made elsewhere."""
    gui.open(fmt, classes=(name,))
    gui.draw(name, 50, 40, 150, 120)
    gui.save()
    gui.start().open()
    assert [b[0] for b in gui.summary()] == [name]




def test_damaged_project_file_is_kept(gui):
    path = gui.folder / "alchemyannotate_project.json"
    path.write_text('{"review_status": {"a.png": "clean"')
    gui.picked_path = str(gui.folder)
    gui.press("Ctrl+O")
    assert gui.photo == "a.png"
    assert "clean" in (gui.folder / "alchemyannotate_project.json.damaged").read_text()


@pytest.mark.parametrize("regions", [False, True])
def test_export_ticks_copying_for_ignore_regions(gui, regions):
    dialog = TrainingExportDialog(AnnotationFormat.COCO, 3, 0, "", regions)
    assert dialog.options.copy_photos is regions


def test_headings_can_be_read_in_both_themes(gui):
    gui.open("yolo")
    panels = (gui.window.sidebar, gui.window.class_panel, gui.window.box_list_panel)
    for dark in (True, False):
        gui.window._dark_action.setChecked(dark)
        gui.process()
        for panel in panels:
            image = panel._header.grab().toImage()
            shades = [image.pixelColor(x, y).lightness() for x in range(image.width()) for y in range(image.height())]
            assert max(shades) - min(shades) > 120, (type(panel).__name__, dark)


def test_empty_checkbox_can_be_seen_in_both_themes(gui):
    box = gui.window.sidebar._confidence_check
    for dark in (True, False):
        gui.window._dark_action.setChecked(dark)
        gui.process()
        image = box.grab().toImage()
        row = [image.pixelColor(x, image.height() // 2).lightness() for x in range(14)]
        # The box against the empty space right of it
        assert max(row) - min(row) > 40, (dark, row)


@pytest.mark.parametrize("fmt, warned", [("yolo", True), ("voc", True), ("coco", False)])
def test_photos_with_the_same_name_are_reported(gui, fmt, warned):
    add_photos(gui.folder, "a.jpg")
    gui.open(fmt)
    assert [t for t, _ in gui.messages] == ["Photos With the Same Name"] * warned
    if warned:
        assert "a.jpg and a.png" in gui.messages[0][1] and "b.png" not in gui.messages[0][1]
    else:
        gui.draw("cat", 50, 50, 100, 100)
        gui.window._format_combo.setCurrentIndex(gui.window._format_combo.findData("yolo"))
        assert gui.messages[-1][0] == "Photos With the Same Name"


# -- Known problems. A test that starts to pass fails the run, so this list stays right --

@pytest.mark.xfail(strict=True, reason="both photos use a.txt, so the last one saved wins")
def test_photos_that_differ_only_in_extension(gui):
    add_photos(gui.folder, "a.jpg")
    gui.open("yolo")
    gui.go("a.png")
    gui.draw("cat", 50, 50, 100, 100)
    gui.go("a.jpg")
    gui.draw("dog", 150, 50, 200, 100)
    gui.save()
    gui.start().open()
    assert [b[0] for b in gui.summary("a.png")] == ["cat"]
    assert [b[0] for b in gui.summary("a.jpg")] == ["dog"]
