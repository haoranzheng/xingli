# coding: utf-8
"""Verify that visible text is actually rasterized in the released settings UI."""
import os, sys, pathlib, tempfile, zipfile, unittest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontDatabase
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QLabel, QPushButton

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "visual-qa"
OUTPUT.mkdir(exist_ok=True)
TMP = tempfile.TemporaryDirectory()
work = pathlib.Path(TMP.name)
with zipfile.ZipFile(ROOT / "update/releases/xingli_Little_assistant_v2.5.4_update.zip") as z:
    assert z.testzip() is None
    z.extractall(work)
with zipfile.ZipFile(pathlib.Path(__file__).with_name("integration_overlay.zip")) as z:
    source = z.read("tests/test_qt_settings.py").decode("utf-8")
    (work / "test_qt_settings.py").write_text(source, encoding="utf-8")
sys.path.insert(0, str(work))
sys.argv = [sys.argv[0], str(work / "xingli_Little_assistant")]
import test_qt_settings as fixture

def dark_pixels(widget):
    image = widget.grab().toImage()
    count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.alpha() > 200 and max(c.red(), c.green(), c.blue()) < 145:
                count += 1
    return count

class VisualTest(fixture.Tests):
    def test_rasterized_title_and_labels(self):
        d = self.dialog
        d.resize(950, 690)
        d.show()
        fixture.app.processEvents()
        QTest.qWait(150)
        print("QT_PLATFORM", fixture.app.platformName())
        print("FONT", d.font().family(), "font families", len(QFontDatabase().families()))
        title = next(label for label in d.findChildren(QLabel)
                     if label.text() == "MO2 增强设置")
        self.assertTrue(title.isVisible())
        self.assertTrue(d.grab().save(str(OUTPUT / "settings.png")))
        count = dark_pixels(title)
        print("TITLE_INK", count)
        self.assertGreater(count, 20, "title text did not render")
        # Detect ink in the visible smart-divider label area, excluding checkbox.
        check = d.checks["smart_dividers"]
        self.assertTrue(check.isVisible())
        pix = check.grab().toImage()
        count = sum(1 for y in range(pix.height()) for x in range(min(30, pix.width()), pix.width())
                    if pix.pixelColor(x,y).alpha() > 200
                    and max(pix.pixelColor(x,y).red(), pix.pixelColor(x,y).green(), pix.pixelColor(x,y).blue()) < 145)
        print("CHECKBOX_TEXT_INK", count)
        self.assertGreater(count, 10, "checkbox label did not render")
    # Only the additional visual test is required; core behavior was release-gated.

if __name__ == "__main__":
    suite = unittest.TestSuite([VisualTest("test_rasterized_title_and_labels")])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    TMP.cleanup()
    sys.exit(0 if result.wasSuccessful() else 1)
