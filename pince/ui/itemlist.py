"""Liste des éléments du presse-papiers : modèle + dessin des lignes (miniature, titre, application, heure)."""
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from . import icons
from .theme import C
from .widgets import mono_font

ROW_H = 58


def ago(ts):
    s = max(0, time.time() - ts)
    if s < 45:
        return "à l'instant"
    if s < 3600:
        return f"il y a {int(s // 60) or 1} min"
    if s < 86400:
        return f"il y a {int(s // 3600)} h"
    days = datetime.fromtimestamp(ts).date()
    delta = (datetime.now().date() - days).days
    return "hier" if delta == 1 else days.strftime("%d/%m")


def title_of(item):
    if item["title"]:
        return item["title"]
    if item["kind"] == "image":
        return "Image"
    if item["kind"] == "files":
        return ", ".join(Path(f).name for f in item["files"]) or "Fichiers"
    for line in item["text"].splitlines():
        line = " ".join(line.split())
        if line:
            return line[:200]
    return "(espaces)"


def meta_of(item):
    parts = [item["source"]] if item["source"] else []
    parts.append(ago(item["used"]))
    if item["kind"] == "text":
        parts.append(f"{len(item['text'])} car.")
    elif item["info"]:
        parts.append(item["info"])
    return "  ·  ".join(parts)


def icon_name(item):
    text = item["text"].strip()
    if item["kind"] == "image":
        return "image"
    if item["kind"] == "files":
        return "folder"
    if text.startswith(("http://", "https://", "www.")) and "\n" not in text:
        return "link"
    return "file-text"


class ItemsModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items = []

    def rowCount(self, parent=QModelIndex()):
        return len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.UserRole:
            return item
        if role == Qt.DisplayRole:
            return title_of(item)
        return None

    def set_items(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()


class ItemDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._thumbs = {}
        self._icons = {}

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_H)

    def _icon(self, name, color):
        key = (name, color)
        if key not in self._icons:
            self._icons[key] = icons.pixmap(name, color, 16)
        return self._icons[key]

    def _thumb(self, path):
        if path not in self._thumbs:
            pm = QPixmap(path)
            self._thumbs[path] = pm.scaled(72, 72, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) \
                if not pm.isNull() else None
        return self._thumbs[path]

    def paint(self, p, option, index):
        item = index.data(Qt.UserRole)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(6, 2, -6, -2)
        if option.state & QStyle.State_Selected:
            p.setPen(QPen(QColor(C.line2), 1))
            p.setBrush(QColor(C.raised))
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        elif option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#1f1f1f"))
            p.drawRoundedRect(r, 8, 8)

        # pastille de gauche : miniature de l'image, ou icône du type
        box = QRectF(r.left() + 10, r.center().y() - 18, 36, 36)
        thumb = self._thumb(item["image_path"]) if item["kind"] == "image" else None
        if thumb is not None:
            clip = QPainterPath()
            clip.addRoundedRect(box, 6, 6)
            p.setClipPath(clip)
            sx, sy = (thumb.width() - 72) / 2, (thumb.height() - 72) / 2
            p.drawPixmap(box.toRect(), thumb.copy(int(sx), int(sy), 72, 72))
            p.setClipping(False)
        else:
            p.setPen(QPen(QColor(C.line), 1))
            p.setBrush(QColor("#1b1b1b"))
            p.drawRoundedRect(box, 6, 6)
            pm = self._icon(icon_name(item), C.t2)
            p.drawPixmap(int(box.center().x() - 8), int(box.center().y() - 8), pm)

        right = r.right() - 10
        if item["pinned"]:
            p.drawPixmap(int(right - 14), int(r.center().y() - 7), self._icon("pin", C.accent))
            right -= 24
        left = box.right() + 12
        width = max(10, int(right - left))

        p.setPen(QColor(C.t1))
        f = p.font()
        f.setPixelSize(13)
        p.setFont(f)
        title = p.fontMetrics().elidedText(title_of(item), Qt.ElideRight, width)
        p.drawText(QRect(int(left), int(r.top() + 9), width, 20), Qt.AlignLeft | Qt.AlignVCenter, title)

        p.setPen(QColor(C.t3))
        p.setFont(mono_font(11))
        meta = p.fontMetrics().elidedText(meta_of(item), Qt.ElideRight, width)
        p.drawText(QRect(int(left), int(r.top() + 30), width, 18), Qt.AlignLeft | Qt.AlignVCenter, meta)
        p.restore()


class ItemList(QListView):
    chosen = Signal(dict)            # double-clic sur une ligne
    context = Signal(dict, QPoint)   # clic droit

    def __init__(self):
        super().__init__()
        self._model = ItemsModel()
        self.setModel(self._model)
        self.setItemDelegate(ItemDelegate(self))
        self.setFrameShape(QListView.NoFrame)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.doubleClicked.connect(lambda i: self.chosen.emit(i.data(Qt.UserRole)))
        self.customContextMenuRequested.connect(self._on_context)

    def _on_context(self, pos):
        index = self.indexAt(pos)
        if index.isValid():
            self.setCurrentIndex(index)
            self.context.emit(index.data(Qt.UserRole), self.viewport().mapToGlobal(pos))

    def current_item(self):
        index = self.currentIndex()
        return index.data(Qt.UserRole) if index.isValid() else None

    def load(self, items, keep_id=None):
        """Remplace le contenu ; garde la sélection sur `keep_id` si l'élément est encore là, sinon le premier."""
        self._model.set_items(items)
        row = 0
        if keep_id is not None:
            row = next((i for i, it in enumerate(items) if it["id"] == keep_id), 0)
        if items:
            self.setCurrentIndex(self._model.index(row))
            self.scrollTo(self.currentIndex())

    def move(self, delta):
        count = self._model.rowCount()
        if not count:
            return
        row = min(max(self.currentIndex().row() + delta, 0), count - 1) if self.currentIndex().isValid() else 0
        self.setCurrentIndex(self._model.index(row))
        self.scrollTo(self.currentIndex())

    def count(self):
        return self._model.rowCount()
