"""Drives the real main window: mouse, shortcuts, menus and dialogs."""
import json

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QColor, QImage, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox

from alchemyannotate.controllers.app_controller import AppController
from alchemyannotate.views import canvas as canvas_module
from alchemyannotate.views.dialogs import (
    AnnotationDetectedDialog, ClassInUseDialog, ClassSelectDialog, FormatSwitchDialog,
)

WIDTH, HEIGHT = 400, 300


def add_photos(folder, *names, size=(WIDTH, HEIGHT), color="white"):
    for name in names:
        image = QImage(*size, QImage.Format.Format_RGB32)
        image.fill(QColor(color))
        assert image.save(str(folder / name)), name


class Gui:
    """The app in a shown window. Coordinates are photo pixels."""

    def __init__(self, monkeypatch, folder):
        self.folder = folder
        self.messages = []       # (title, text) of every message box
        self.answer_box = QMessageBox.StandardButton.Yes
        self.class_choice = "cat"   # None cancels the class dialog
        self.menu_choice = None
        self.on_detected = "load"   # load, new or cancel
        self.on_switch = "export"   # export, new or cancel
        self.on_class_in_use = "cancel"  # delete, cancel, or the class to move to
        self.item_choice = None     # for Set Group
        self.new_name = None        # for Rename Class
        self.picked_path = str(folder)
        self.dialogs = []
        gui = self

        for kind in ("information", "warning", "critical", "question"):
            monkeypatch.setattr(
                QMessageBox, kind, lambda *a, **k: gui.messages.append((a[1], a[2])) or gui.answer_box
            )

        def class_dialog(dialog):
            gui.dialogs.append(dialog)
            if gui.class_choice is None:
                dialog.reject()
            elif dialog._combo.findText(gui.class_choice) >= 0:
                dialog._combo.setCurrentText(gui.class_choice)
                dialog._ok_btn.click()
            else:
                dialog._new_input.setText(gui.class_choice)
                dialog._ok_btn.click()
            return dialog.result()

        def radio_dialog(choice, buttons):
            def run(dialog):
                gui.dialogs.append(dialog)
                getattr(dialog, buttons[getattr(gui, choice)]).setChecked(True)
                dialog.accept()
                return dialog.result()
            return run

        def class_in_use(dialog):
            gui.dialogs.append(dialog)
            if gui.on_class_in_use == "cancel":
                dialog.reject()
                return dialog.result()
            if gui.on_class_in_use == "delete":
                dialog._radio_delete.setChecked(True)
            else:
                dialog._target.setCurrentText(gui.on_class_in_use)
            dialog._delete_btn.click()
            return dialog.result()

        monkeypatch.setattr(ClassInUseDialog, "exec", class_in_use)
        monkeypatch.setattr(ClassSelectDialog, "exec", class_dialog)
        monkeypatch.setattr(AnnotationDetectedDialog, "exec", radio_dialog(
            "on_detected", {"load": "_radio_load", "new": "_radio_new", "cancel": "_radio_cancel"}))
        monkeypatch.setattr(FormatSwitchDialog, "exec", radio_dialog(
            "on_switch", {"export": "_radio_export", "new": "_radio_new", "cancel": "_radio_cancel"}))
        monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (
            (gui.item_choice, True) if gui.item_choice is not None else ("", False)))
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (
            (gui.new_name, True) if gui.new_name is not None else ("", False)))
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: gui.picked_path)
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (gui.picked_path, ""))

        class Menu(QMenu):
            def exec(self, *_args):
                return next((x for x in self.actions() if x.text() == gui.menu_choice), None)

        monkeypatch.setattr(canvas_module, "QMenu", Menu)

        self.app = None
        self.start()

    def start(self):
        """A new app, as after closing and starting it again."""
        self.close()
        self.app = AppController()
        self.window = self.app.main_window
        self.window.resize(1200, 800)
        self.window.show()
        self.canvas = self.window.canvas
        self.process()
        return self

    def close(self):
        if self.app:
            self.window.close()
            self.app = None

    def open(self, fmt=None, classes=("cat", "dog"), **project):
        if fmt:
            (self.folder / "alchemyannotate_project.json").write_text(json.dumps(
                {"annotation_format": fmt, "class_list": list(classes), **project}))
        self.picked_path = str(self.folder)
        self.press("Ctrl+O")
        self.process()
        return self

    def process(self):
        QApplication.processEvents()

    # -- Input --

    def actions_for(self, keys):
        wanted = QKeySequence(keys)
        return [a for a in self.window.findChildren(QAction) if wanted in a.shortcuts()]

    def press(self, keys):
        """Trigger the action of a shortcut. Independent of which window is active."""
        (action,) = self.actions_for(keys)
        assert action.isEnabled(), f"{keys} is disabled"
        action.trigger()
        self.process()

    def menu(self, text):
        (action,) = [a for a in self.window.findChildren(QAction) if a.text().replace("&", "") == text]
        action.trigger()
        self.process()

    def at(self, x, y) -> QPoint:
        return self.canvas.viewportTransform().map(QPointF(x, y)).toPoint()

    def drag(self, x1, y1, x2, y2, button=Qt.MouseButton.LeftButton):
        view, start, end = self.canvas.viewport(), self.at(x1, y1), self.at(x2, y2)
        QTest.mousePress(view, button, pos=start)
        QTest.mouseMove(view, (start + end) / 2)
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, button, pos=end)
        self.process()

    def click(self, x, y, button=Qt.MouseButton.LeftButton):
        QTest.mouseClick(self.canvas.viewport(), button, pos=self.at(x, y))
        self.process()

    def double_click(self, x, y):
        QTest.mouseDClick(self.canvas.viewport(), Qt.MouseButton.LeftButton, pos=self.at(x, y))
        self.process()

    def right_click_menu(self, x, y, choice):
        from PySide6.QtGui import QContextMenuEvent
        self.menu_choice = choice
        pos = self.at(x, y)
        view = self.canvas.viewport()
        QApplication.sendEvent(view, QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, pos, view.mapToGlobal(pos)))
        self.process()

    def draw(self, name, x1, y1, x2, y2):
        self.class_choice = name
        self.drag(x1, y1, x2, y2)

    def polygon(self, name, *points):
        self.class_choice = name
        for point in points:
            self.click(*point)
        self.double_click(*points[-1])

    def go(self, name):
        self.app._nav_ctrl.go_to_image(name)
        self.process()

    # -- State --

    @property
    def photo(self):
        return self.app._nav_ctrl.current_filename

    def annotation(self, name=None):
        return self.app._annotation_store.get(name or self.photo)

    def boxes(self, name=None):
        ann = self.annotation(name)
        return list(ann.boxes) if ann else []

    def summary(self, name=None):
        """[(class, xmin, ymin, xmax, ymax)], rounded."""
        return [
            (b.class_name, *(round(v) for v in (b.xmin, b.ymin, b.xmax, b.ymax)))
            for b in self.boxes(name)
        ]

    def status(self, name=None):
        return self.app._annotation_store.status(name or self.photo).value

    def save(self):
        self.press("Ctrl+S")

    def project(self):
        return json.loads((self.folder / "alchemyannotate_project.json").read_text())

    def coco(self):
        return json.loads((self.folder / "annotations_coco" / "annotations.json").read_text())

    def list_rows(self):
        panel = self.window.box_list_panel._list
        return [panel.item(i).text() for i in range(panel.count())]

    def select_row(self, row):
        self.window.box_list_panel._list.setCurrentRow(row)
        self.process()

    def class_rows(self):
        panel = self.window.class_panel._list
        return [panel.item(i).data(Qt.ItemDataRole.UserRole) for i in range(panel.count())]

    def select_class(self, name):
        self.window.class_panel._list.setCurrentRow(self.class_rows().index(name))
        self.process()

    def delete_class(self, name):
        self.select_class(name)
        self.window.class_panel._delete_btn.click()
        self.process()

    def rename_class(self, old, new):
        self.new_name = new
        self.select_class(old)
        self.window.class_panel._rename_btn.click()
        self.process()

    def status_message(self):
        return self.window.statusBar().currentMessage()

    def color_at(self, x, y) -> QColor:
        """Color on screen at a photo position."""
        self.process()
        return self.canvas.viewport().grab().toImage().pixelColor(self.at(x, y))

    def check_in_sync(self):
        """The canvas, the list and the store must show the same annotations."""
        boxes = self.boxes()
        items = self.canvas._box_items
        assert set(items) == {b.id for b in boxes}
        panel = self.window.box_list_panel
        assert panel._box_ids == [b.id for b in boxes]
        for box in boxes:
            rect = items[box.id].rect() if box.annotation_type == "bbox" else items[box.id].polygon().boundingRect()
            shown = [rect.left(), rect.top(), rect.right(), rect.bottom()]
            stored = [box.xmin, box.ymin, box.xmax, box.ymax]
            assert all(abs(a - b) < 0.01 for a, b in zip(shown, stored)), (shown, stored)


def is_close(color, expected, tolerance=40):
    expected = QColor(expected)
    return all(abs(a - b) <= tolerance for a, b in zip(color.getRgb()[:3], expected.getRgb()[:3]))


__all__ = ["Gui", "QDialog", "add_photos", "is_close", "WIDTH", "HEIGHT"]
