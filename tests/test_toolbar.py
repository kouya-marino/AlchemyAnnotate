"""The toolbar shows which tools are on."""
import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from alchemyannotate.views.main_window import MainWindow


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.resize(1300, 500)
    window.show()
    app.processEvents()
    yield window
    window._toggle_dark_theme(False)
    window.close()


def _lit(window):
    """Names of the buttons that glow."""
    return {
        action.text() for action in window._toolbar.actions()
        if (effect := window._toolbar.widgetForAction(action).graphicsEffect()) and effect.isEnabled()
    }


def test_only_tools_that_are_on_glow(window):
    assert _lit(window) == {"Draw Box"}
    window._polygon_action.trigger()
    window._ignore_action.trigger()
    assert _lit(window) == {"Draw Polygon", "Ignore Region"}
    window._draw_action.trigger()
    window._ignore_action.trigger()
    assert _lit(window) == {"Draw Box"}
    window._draw_action.trigger()
    assert _lit(window) == set()


def test_toolbar_follows_the_dark_theme(window):
    def brightness():
        QApplication.processEvents()
        picture = window._toolbar.grab().toImage()
        # The empty end of the toolbar
        return picture.pixelColor(picture.width() - 20, picture.height() // 2).lightness()

    light = brightness()
    window._toggle_dark_theme(True)
    dark = brightness()
    assert light > 180 and dark < 80
    button = window._toolbar.widgetForAction(window._draw_action)
    assert button.palette().color(QPalette.ColorRole.ButtonText).lightness() > 180
    window._toggle_dark_theme(False)
    assert brightness() == light
