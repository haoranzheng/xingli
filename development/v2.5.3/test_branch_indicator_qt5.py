# coding: utf-8
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QPoint, QRect, QSize, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPalette, QPixmap, QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import QApplication, QStyledItemDelegate, QStyle, QTreeView

from branch_indicator_qt5 import arrow_colors, branch_indicator, _contrast

APP = QApplication.instance() or QApplication([])


def pixels(pix):
    image = pix.toImage().convertToFormat(QImage.Format_ARGB32)
    return [(x, y) for y in range(image.height()) for x in range(image.width())
            if image.pixelColor(x, y).alpha() > 64]


class ArrowTests(unittest.TestCase):
    def setUp(self):
        self.palette = QPalette()
        self.palette.setColor(QPalette.Text, QColor("#202020"))
        self.palette.setColor(QPalette.Base, QColor("#ffffff"))
        self.palette.setColor(QPalette.Highlight, QColor("#438bd5"))
        self.palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))

    def test_open_and_closed_visible_and_directional(self):
        closed = branch_indicator(QSize(20, 20), False, False, self.palette)
        opened = branch_indicator(QSize(20, 20), True, False, self.palette)
        for p in (closed, opened):
            self.assertGreater(len(pixels(p)), 10)
        def span(p):
            points = pixels(p)
            return (max(x for x, y in points) - min(x for x, y in points),
                    max(y for x, y in points) - min(y for x, y in points))
        w, h = span(closed)
        self.assertGreater(h, w)
        w, h = span(opened)
        self.assertGreater(w, h)
        self.assertNotEqual(closed.toImage(), opened.toImage())

    def test_dark_and_selected_contrast(self):
        for bg in ("#ffffff", "#17191c", "#438bd5", "#777777", "#e0c0a0"):
            for selected in (True, False):
                color, background = arrow_colors(self.palette, selected, QColor(bg))
                self.assertGreaterEqual(_contrast(color, background), 4.5)
                self.assertGreater(len(pixels(branch_indicator(
                    QSize(18, 20), True, selected, self.palette, background=QColor(bg)))), 6)

    def test_dpi_and_narrow_slots(self):
        for size in (QSize(4, 16), QSize(8, 16), QSize(20, 22)):
            for dpr in (1.0, 1.25, 1.5, 2.0):
                for opened in (True, False):
                    p = branch_indicator(size, opened, False, self.palette, dpr=dpr)
                    self.assertEqual(p.devicePixelRatioF(), dpr)
                    self.assertTrue(pixels(p), (size, dpr, opened))
        self.assertTrue(branch_indicator(QSize(0, 20), False, False, self.palette).isNull())

    def test_cache_includes_palette_selection_and_dpi(self):
        cache = {}
        size = QSize(20, 20)
        a = branch_indicator(size, True, False, self.palette, cache=cache)
        b = branch_indicator(size, True, False, self.palette, cache=cache)
        self.assertIs(a, b)
        c = branch_indicator(size, True, False, self.palette, dpr=2.0, cache=cache)
        d = branch_indicator(size, False, True, self.palette, cache=cache)
        self.assertIsNot(a, c)
        self.assertIsNot(a, d)
        self.palette.setColor(QPalette.Text, QColor("#d10000"))
        self.assertIsNot(a, branch_indicator(size, True, False, self.palette, cache=cache))

    def test_hidden_native_branch_style_still_renders_root_and_nested(self):
        view = QTreeView()
        view.resize(420, 220)
        view.setRootIsDecorated(True)
        view.setIndentation(22)
        view.setPalette(self.palette)
        view.setStyleSheet("QTreeView::branch { image: none; border-image: none; }")
        model = QStandardItemModel(view)
        model.setHorizontalHeaderLabels(["Name"])
        parent = QStandardItem("Category")
        child = QStandardItem("Subcategory")
        child.appendRow(QStandardItem("MOD"))
        parent.appendRow(child)
        model.appendRow(parent)
        model.appendRow(QStandardItem("Empty"))
        view.setModel(model)
        seen = {}
        class Delegate(QStyledItemDelegate):
            def paint(self, painter, option, index):
                super().paint(painter, option, index)
                if not index.model().hasChildren(index):
                    return
                rect = QRect(option.rect.left() - view.indentation(), option.rect.top(),
                             view.indentation(), option.rect.height())
                pix = branch_indicator(rect.size(), view.isExpanded(index),
                                       bool(option.state & QStyle.State_Selected),
                                       option.palette, view.devicePixelRatioF())
                painter.drawPixmap(rect.topLeft(), pix)
                seen[index.data()] = rect
        delegate = Delegate(view)
        view.setItemDelegate(delegate)
        view.show()
        view.expandAll()
        APP.processEvents()
        image = view.viewport().grab().toImage()
        for name in ("Category", "Subcategory"):
            r = seen[name]
            scale = view.devicePixelRatioF()
            colors = {image.pixelColor(x, y).rgb()
                      for x in range(max(0, int(r.left()*scale)), min(image.width(), int((r.right()+1)*scale)))
                      for y in range(max(0, int(r.top()*scale)), min(image.height(), int((r.bottom()+1)*scale)))}
            self.assertGreater(len(colors), 1, (name, r))
        self.assertNotIn("Empty", seen)
        seen.clear()
        view.collapse(parent.index())
        APP.processEvents()
        view.viewport().grab()
        self.assertIn("Category", seen)
        self.assertNotIn("Subcategory", seen)
        view.close()

    def test_qt5_path_overload(self):
        # Record whether the legacy Python-list overload is supported on this binding.
        from PyQt5.QtCore import QPointF
        pix = QPixmap(20, 20)
        painter = QPainter(pix)
        try:
            try:
                painter.drawPolyline([QPointF(2, 2), QPointF(8, 8), QPointF(12, 3)])
            except TypeError:
                print("LEGACY_LIST_OVERLOAD=TypeError")
            else:
                print("LEGACY_LIST_OVERLOAD=accepted")
        finally:
            painter.end()
        self.assertGreater(len(pixels(branch_indicator(QSize(20,20), True, False, self.palette))), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
