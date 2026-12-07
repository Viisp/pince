"""Le panneau qui s'ouvre avec le raccourci : on cherche, on choisit, on colle là où on était."""
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QVBoxLayout, QWidget

from .. import clipops, winutil
from . import icons
from .itemlist import ItemList
from .theme import C
from .widgets import Segmented, Toast, button, label

WIDTH, HEIGHT = 500, 610
FILTERS = [("all", "Tout"), ("pinned", "Épinglés"), ("images", "Images"), ("links", "Liens")]


class Popup(QWidget):
    open_window = Signal()
    changed = Signal()  # un élément a été épinglé, supprimé ou collé
    visibility_changed = Signal(bool)

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.prev_hwnd = 0   # fenêtre où l'utilisateur était : c'est là qu'on colle
        self.can_paste = True
        # Popup : se ferme toute seule au clic ailleurs
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(WIDTH, HEIGHT)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QFrame()
        root.setObjectName("popup")
        outer.addWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(16, 6, 8, 6)
        top.setSpacing(10)
        glass = QLabel()
        glass.setPixmap(icons.pixmap("search", C.t3, 16))
        top.addWidget(glass)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Rechercher dans le presse-papiers")
        self.search.textChanged.connect(lambda _=None: self.reload())
        self.search.installEventFilter(self)
        top.addWidget(self.search, 1)
        win_btn = button("", "ghost", "sliders")
        win_btn.setFixedSize(36, 36)
        win_btn.setStyleSheet("padding: 0;")
        win_btn.setToolTip("Ouvrir la fenêtre")
        win_btn.clicked.connect(self._open_window)
        top.addWidget(win_btn)
        lay.addLayout(top)
        lay.addWidget(self._divider())

        bar = QHBoxLayout()
        bar.setContentsMargins(12, 10, 12, 6)
        self.filters = Segmented(FILTERS, "all")
        self.filters.changed.connect(lambda _=None: self.reload())
        bar.addWidget(self.filters)
        bar.addStretch()
        lay.addLayout(bar)

        self.list = ItemList()
        self.list.chosen.connect(lambda item: self.paste(item))
        self.list.context.connect(self._context_menu)
        self.list.clicked.connect(self._click_copy)
        self.toast = Toast(self.list.viewport())
        lay.addWidget(self.list, 1)

        lay.addWidget(self._divider())
        self.hint = label("", "faint")
        self.hint.setContentsMargins(16, 10, 16, 12)
        lay.addWidget(self.hint)

    @staticmethod
    def _divider():
        d = QFrame()
        d.setObjectName("divider")
        d.setFixedHeight(1)
        return d

    def showEvent(self, e):
        super().showEvent(e)
        self.visibility_changed.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.visibility_changed.emit(False)

    # --- ouverture
    def show_popup(self, prev_hwnd=0, near_cursor=False):
        self.prev_hwnd = prev_hwnd
        self.can_paste = bool(prev_hwnd)
        self.hint.setText("↵ Coller   Shift+↵ Sans mise en forme   Ctrl+P Épingler   Suppr Effacer" if self.can_paste
                          else "↵ Copier   Ctrl+P Épingler   Suppr Effacer")
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.filters.set_value("all")
        self.reload()
        area = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        if near_cursor:
            pos = QCursor.pos()
            x = min(max(pos.x() - WIDTH // 2, area.left() + 8), area.right() - WIDTH - 8)
            y = min(max(pos.y() - HEIGHT - 12, area.top() + 8), area.bottom() - HEIGHT - 8)
        else:
            x = area.center().x() - WIDTH // 2
            y = area.top() + int((area.height() - HEIGHT) * 0.35)
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()

    def reload(self, keep_id=None):
        mode = next((k for k, b in self.filters.buttons.items() if b.isChecked()), "all")
        self.list.load(self.store.search(self.search.text(), mode), keep_id)

    # --- actions sur l'élément choisi
    def paste(self, item=None, plain=False):
        item = item or self.list.current_item()
        if not item:
            return
        clipops.put_on_clipboard(item, plain)
        self.store.touch(item["id"])
        self.hide()
        if self.can_paste:
            clipops.paste_into(self.prev_hwnd)
        self.changed.emit()

    def _click_copy(self, index):
        """Ouvert depuis l'icône (rien où coller) : un clic copie l'élément, le dit, puis ferme le panneau.
        Ouvert avec le raccourci, un clic choisit seulement (double-clic ou Entrée pour coller)."""
        item = index.data(Qt.UserRole)
        if self.can_paste or not item:
            return
        clipops.put_on_clipboard(item)
        self.store.touch(item["id"])
        rect = self.list.visualRect(index)
        self.toast.show_at(QPoint(rect.right() - (78 if item["pinned"] else 54), rect.center().y()))
        QTimer.singleShot(650, self.hide)
        self.changed.emit()

    def toggle_pin(self, item=None):
        item = item or self.list.current_item()
        if item:
            self.store.pin(item["id"], not item["pinned"])
            self.reload(keep_id=item["id"])
            self.changed.emit()

    def delete(self, item=None):
        item = item or self.list.current_item()
        if item:
            row = self.list.currentIndex().row()
            self.store.delete(item["id"])
            self.reload()
            if self.list.count():
                self.list.move(0) if row <= 0 else self.list.setCurrentIndex(
                    self.list.model().index(min(row, self.list.count() - 1)))
            self.changed.emit()

    def _open_window(self):
        self.hide()
        self.open_window.emit()

    def _context_menu(self, item, global_pos):
        menu = QMenu(self)
        menu.addAction("Coller" if self.can_paste else "Copier", lambda: self.paste(item))
        if item["kind"] == "text":
            menu.addAction("Coller sans mise en forme" if self.can_paste else "Copier sans mise en forme",
                           lambda: self.paste(item, plain=True))
        menu.addAction("Détacher" if item["pinned"] else "Épingler", lambda: self.toggle_pin(item))
        menu.addSeparator()
        menu.addAction("Supprimer", lambda: self.delete(item))
        menu.exec(global_pos)

    # --- clavier : tout se fait depuis la zone de recherche
    def eventFilter(self, obj, event):
        if obj is self.search and event.type() == QEvent.KeyPress:
            key, mods = event.key(), event.modifiers()
            if key in (Qt.Key_Down, Qt.Key_Up):
                self.list.move(1 if key == Qt.Key_Down else -1)
                return True
            if key in (Qt.Key_PageDown, Qt.Key_PageUp):
                self.list.move(8 if key == Qt.Key_PageDown else -8)
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self.paste(plain=bool(mods & Qt.ShiftModifier))
                return True
            if key == Qt.Key_P and mods & Qt.ControlModifier:
                self.toggle_pin()
                return True
            if key == Qt.Key_Delete and not self.search.text():
                self.delete()
                return True
            if key == Qt.Key_Escape:
                self.hide()
                return True
            if Qt.Key_1 <= key <= Qt.Key_9 and mods & Qt.ControlModifier:
                index = self.list.model().index(key - Qt.Key_1)
                if index.isValid():
                    self.list.setCurrentIndex(index)
                    self.paste()
                return True
        return super().eventFilter(obj, event)

