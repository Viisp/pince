"""Fenêtre complète : historique avec aperçu, textes épinglés, réglages."""
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import clipops, winutil
from ..config import ASSETS
from ..hotkey import hotkey_text, key_labels
from ..version import VERSION
from . import icons
from .itemlist import ItemList, meta_of, title_of
from .popup import FILTERS
from .theme import C
from .widgets import Card, KeyCaps, Row, Segmented, Select, Toast, Toggle, button, label


def _divider():
    d = QFrame()
    d.setObjectName("divider")
    d.setFixedHeight(1)
    return d


class SnippetDialog(QDialog):
    """Écrire ou modifier un texte épinglé (adresse, phrase type...)."""

    def __init__(self, title="", text="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Texte épinglé")
        self.setModal(True)
        self.setFixedWidth(520)
        self.setStyleSheet(f"QDialog {{ background: {C.bg}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(8)
        lay.addWidget(label("Nom (facultatif)", "h2"))
        self.title = QLineEdit(title)
        self.title.setPlaceholderText("Mon adresse")
        lay.addWidget(self.title)
        lay.addSpacing(8)
        lay.addWidget(label("Texte", "h2"))
        self.text = QPlainTextEdit(text)
        self.text.setPlaceholderText("Le texte qui sera collé")
        self.text.setFixedHeight(160)
        lay.addWidget(self.text)
        lay.addSpacing(12)
        row = QHBoxLayout()
        row.addStretch()
        cancel = button("Annuler", "ghost")
        cancel.clicked.connect(self.reject)
        self.save = button("Enregistrer", "primary")
        self.save.clicked.connect(self.accept)
        self.save.setEnabled(bool(text.strip()))
        self.text.textChanged.connect(lambda: self.save.setEnabled(bool(self.text.toPlainText().strip())))
        row.addWidget(cancel)
        row.addWidget(self.save)
        lay.addLayout(row)

    def showEvent(self, e):
        super().showEvent(e)
        winutil.style_titlebar(int(self.winId()))

    def values(self):
        return self.title.text().strip(), self.text.toPlainText()


class Preview(QWidget):
    """Contenu complet de l'élément choisi."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.title = label("", "h2")
        self.meta = label("", "mono")
        lay.addWidget(self.title)
        lay.addWidget(self.meta)
        lay.addSpacing(6)
        self.stack = QStackedWidget()
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setStyleSheet(f"background: {C.bg}; border: 1px solid {C.line2}; border-radius: 4px;")
        self.stack.addWidget(self.text)
        self.stack.addWidget(self.image)
        lay.addWidget(self.stack, 1)
        self._pixmap = None

    def show_item(self, item):
        if not item:
            self.title.setText("")
            self.meta.setText("")
            self.text.setPlainText("")
            self.stack.setCurrentWidget(self.text)
            return
        self.title.setText(title_of(item))
        self.meta.setText(meta_of(item))
        if item["kind"] == "image":
            self._pixmap = QPixmap(item["image_path"])
            self.stack.setCurrentWidget(self.image)
            self._fit()
        else:
            self._pixmap = None
            self.text.setPlainText("\n".join(item["files"]) if item["kind"] == "files" else item["text"])
            self.stack.setCurrentWidget(self.text)

    def _fit(self):
        if self._pixmap and not self._pixmap.isNull():
            self.image.setPixmap(self._pixmap.scaled(self.image.size() - QSize(16, 16), Qt.KeepAspectRatio,
                                                     Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.stack.currentWidget() is self.image:
            self._fit()


class ClipboardPage(QWidget):
    changed = Signal()

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 28, 32, 24)
        outer.setSpacing(14)

        head = QHBoxLayout()
        head.addWidget(label("Presse-papiers", "h1"))
        head.addStretch()
        self.count = label("", "faint")
        head.addWidget(self.count)
        head.addSpacing(12)
        new = button("Nouveau texte épinglé", "secondary", "plus")
        new.clicked.connect(self.new_snippet)
        head.addWidget(new)
        outer.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher")
        self.search.textChanged.connect(lambda _=None: self.reload())
        bar.addWidget(self.search, 1)
        self.filters = Segmented(FILTERS, "all")
        self.filters.changed.connect(lambda _=None: self.reload())
        bar.addWidget(self.filters)
        outer.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(16)
        left = QFrame()
        left.setObjectName("card")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(4, 6, 4, 6)
        self.list = ItemList()
        self.list.setMinimumWidth(330)
        self.list.clicked.connect(self._click_copy)   # un clic copie l'élément
        self.list.selectionModel().currentChanged.connect(lambda *_: self._show())
        self.list.chosen.connect(self.copy)
        ll.addWidget(self.list)
        self.toast = Toast(self.list.viewport())
        body.addWidget(left, 6)

        right = QVBoxLayout()
        right.setSpacing(12)
        self.preview = Preview()
        right.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy_btn = button("Copier", "primary", None)
        self.copy_btn.clicked.connect(lambda: self.copy())
        self.pin_btn = button("Épingler", "secondary", "pin")
        self.pin_btn.clicked.connect(self.toggle_pin)
        self.edit_btn = button("Modifier", "secondary", "pencil")
        self.edit_btn.clicked.connect(self.edit)
        self.del_btn = button("", "danger", "trash", C.accent)
        self.del_btn.setFixedSize(36, 36)
        self.del_btn.setStyleSheet("padding: 0;")
        self.del_btn.setToolTip("Supprimer")
        self.del_btn.clicked.connect(self.delete)
        for b in (self.copy_btn, self.pin_btn, self.edit_btn):
            actions.addWidget(b)
        actions.addStretch()
        actions.addWidget(self.del_btn)
        right.addLayout(actions)
        body.addLayout(right, 5)
        outer.addLayout(body, 1)

    def showEvent(self, e):
        super().showEvent(e)
        self.reload()

    def reload(self):
        item = self.list.current_item()
        mode = next((k for k, b in self.filters.buttons.items() if b.isChecked()), "all")
        self.list.load(self.store.search(self.search.text(), mode), item["id"] if item else None)
        total = self.store.count()
        self.count.setText(f"{total} élément" + ("s" if total > 1 else "") + f" · {self.store.count(pinned=True)} épinglé(s)")
        self._show()

    def _show(self):
        item = self.list.current_item()
        self.preview.show_item(item)
        has = item is not None
        for b in (self.copy_btn, self.pin_btn, self.del_btn):
            b.setEnabled(has)
        self.edit_btn.setVisible(has and item["kind"] == "text" and item["pinned"])
        self.pin_btn.setText("Détacher" if has and item["pinned"] else "Épingler")

    def copy(self, item=None, reorder=True):
        item = item if isinstance(item, dict) else self.list.current_item()
        if item:
            clipops.put_on_clipboard(item)
            self.store.touch(item["id"])
            self.copy_btn.setText("Copié")
            QTimer.singleShot(1200, lambda: self.copy_btn.setText("Copier"))
            if reorder:
                self.reload()
            self.changed.emit()

    def _click_copy(self, index):
        """Clic sur une ligne : copie tout de suite, sans faire remonter la ligne sous la souris, et le dit."""
        self._show()
        item = index.data(Qt.UserRole)
        if not item:
            return
        self.copy(item, reorder=False)
        rect = self.list.visualRect(index)
        right = rect.right() - (78 if item["pinned"] else 54)   # à droite de la ligne, sans cacher le titre
        self.toast.show_at(QPoint(right, rect.center().y()))

    def toggle_pin(self):
        item = self.list.current_item()
        if item:
            self.store.pin(item["id"], not item["pinned"])
            self.reload()
            self.changed.emit()

    def delete(self):
        item = self.list.current_item()
        if item:
            self.store.delete(item["id"])
            self.reload()
            self.changed.emit()

    def new_snippet(self):
        dlg = SnippetDialog(parent=self)
        if dlg.exec():
            title, text = dlg.values()
            self.store.add_snippet(title, text)
            self.reload()
            self.changed.emit()

    def edit(self):
        item = self.list.current_item()
        if item and item["kind"] == "text":
            dlg = SnippetDialog(item["title"], item["text"], self)
            if dlg.exec():
                title, text = dlg.values()
                self.store.update_text(item["id"], title, text)
                self.reload()
                self.changed.emit()


class SettingsPage(QWidget):
    def __init__(self, store, cfg, hotkey, capture, parent=None):
        super().__init__(parent)
        self.store, self.cfg, self.hotkey, self.capture = store, cfg, hotkey, capture
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        page = QWidget()
        scroll.setWidget(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(16)
        lay.addWidget(label("Réglages", "h1"))
        lay.addWidget(label("Tout reste sur ce PC, dans une base de données locale. Rien n'est envoyé.", "muted"))
        lay.addSpacing(8)

        card = Card()
        cell = QWidget()
        cl = QHBoxLayout(cell)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)
        self.keys = KeyCaps(key_labels(cfg["hotkey"]), px=14, height=36)
        cl.addWidget(self.keys)
        self.change = button("Modifier", "secondary", "keyboard")
        self.change.clicked.connect(self.start_capture)
        cl.addWidget(self.change)
        hk_box = QWidget()
        hl = QVBoxLayout(hk_box)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        hl.addWidget(cell)
        self.warn = label("", "muted", wrap=True)   # raccourci pris par une autre application
        self.warn.setStyleSheet(f"color: {C.accent};")
        self.warn.setMaximumWidth(360)
        self.warn.hide()
        hl.addWidget(self.warn)
        card.add_row(Row("Raccourci", "Ouvre le panneau depuis n'importe quelle application. Avec Shift + V, un V majuscule tapé "
                         "avec Shift ne s'écrit plus (avec Verr. Maj, il s'écrit normalement).", hk_box))
        self._show_hotkey()

        self.paused = Toggle(cfg["capture_paused"])
        self.paused.toggled.connect(lambda v: cfg.set("capture_paused", v))
        card.add_row(Row("Suspendre la capture", "Plus rien n'est ajouté à l'historique tant que c'est activé", self.paused))

        self.sensitive = Toggle(cfg["ignore_sensitive"])
        self.sensitive.toggled.connect(lambda v: cfg.set("ignore_sensitive", v))
        card.add_row(Row("Ignorer les mots de passe",
                         "Ne garde pas ce que les gestionnaires de mots de passe demandent à Windows de ne pas conserver",
                         self.sensitive))

        self.excluded = QPlainTextEdit(cfg["excluded_apps"])
        self.excluded.setFixedHeight(96)
        self.excluded.textChanged.connect(lambda: cfg.set("excluded_apps", self.excluded.toPlainText()))
        card.add_row(Row("Applications ignorées", "Une par ligne : ce qu'elles copient n'est jamais gardé",
                         self.excluded, vertical=True))

        self.images = Toggle(cfg["keep_images"])
        self.images.toggled.connect(lambda v: cfg.set("keep_images", v))
        card.add_row(Row("Garder les images", "Les images copiées sont enregistrées en PNG sur ce PC", self.images))

        self.size = Select([(f"{n} éléments", n) for n in (100, 300, 500, 1000, 2000)], cfg["max_items"])
        self.size.setFixedWidth(180)
        self.size.currentIndexChanged.connect(self._on_size)
        card.add_row(Row("Taille de l'historique", "Les éléments épinglés ne comptent pas et ne sont jamais effacés", self.size))

        self.auto = Toggle(winutil.autostart_enabled())
        self.auto.toggled.connect(self._on_autostart)
        card.add_row(Row("Lancer au démarrage de Windows", "Pince démarre réduite près de l'horloge", self.auto))

        upd = Toggle(cfg["auto_update"])
        upd.toggled.connect(lambda v: cfg.set("auto_update", v))
        card.add_row(Row("Mettre à jour automatiquement",
                         f"Activé : s'installe toute seule. Désactivé : Pince demande d'abord. Version {VERSION}", upd))

        self.purge = button("Effacer l'historique", "danger", "trash", C.accent)
        self.purge.clicked.connect(self._on_purge)
        card.add_row(Row("Effacer l'historique", "Supprime tout sauf les éléments épinglés", self.purge))
        lay.addWidget(card)
        lay.addStretch()
        self._confirm = QTimer(self)
        self._confirm.setSingleShot(True)
        self._confirm.timeout.connect(lambda: self.purge.setText("Effacer l'historique"))
        capture.captured.connect(self.on_captured)

    def sync(self):
        self.paused.set_checked(self.cfg["capture_paused"])
        self._show_hotkey()

    def _show_hotkey(self, refused=""):
        """Affiche la combinaison vraiment active, et prévient si ce n'est pas celle choisie."""
        wanted, active = self.cfg["hotkey"], self.hotkey.combo
        self.keys.set_keys(key_labels(active or wanted))
        if refused:
            text = f"{hotkey_text(refused)} est déjà prise par une autre application : le raccourci ne change pas."
        elif not active:
            text = f"{hotkey_text(wanted)} est déjà prise par une autre application, et aucun raccourci de secours n'est libre. " \
                   "Choisis-en un autre avec « Modifier »."
        elif active != wanted:
            text = f"{hotkey_text(wanted)} est déjà prise par une autre application : Pince utilise {hotkey_text(active)} à la place."
        else:
            text = ""
        self.warn.setText(text)
        self.warn.setVisible(bool(text))

    def start_capture(self):
        self.change.setEnabled(False)
        self.keys.set_keys(["Appuie sur la combinaison"])
        self.capture.start()

    def on_captured(self, combo):
        self.change.setEnabled(True)
        refused = ""
        if combo:
            previous = self.hotkey.combo
            if self.hotkey.set(combo):
                self.cfg.set("hotkey", combo)
            else:
                refused = combo
                if previous:
                    self.hotkey.set(previous)
        self._show_hotkey(refused)

    def _on_size(self):
        self.cfg.set("max_items", self.size.currentData())
        self.store.trim(self.size.currentData())

    def _on_autostart(self, on):
        import sys
        from ..config import APP_DIR, FROZEN

        cmd = f'"{sys.executable}" --hidden' if FROZEN else \
            f'"{APP_DIR / ".venv" / "Scripts" / "pythonw.exe"}" "{APP_DIR / "main.py"}" --hidden'
        try:
            winutil.set_autostart(on, cmd)
        except OSError:
            pass
        self.cfg.set("autostart", on)

    def _on_purge(self):
        if self._confirm.isActive():  # deuxième clic : on confirme
            self._confirm.stop()
            n = self.store.clear(keep_pinned=True)
            self.purge.setText(f"{n} élément(s) effacé(s)")
            self._confirm.start(2000)
        else:
            self.purge.setText("Cliquer pour confirmer")
            self._confirm.start(4000)


class MainWindow(QMainWindow):
    hidden_to_tray = Signal()

    def __init__(self, store, cfg, hotkey, capture):
        super().__init__()
        self.setWindowTitle("Pince")
        self.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
        self.resize(1040, 700)
        self.setMinimumSize(900, 600)
        self.quitting = False

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(232)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 20, 16, 16)
        sl.setSpacing(2)
        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 0, 0)
        brand.setSpacing(10)
        logo = QLabel()
        pm = QPixmap(str(ASSETS / "logo.png")).scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        logo.setFixedSize(28, 28)
        brand.addWidget(logo)
        name = label("Pince", "h2")
        name.setStyleSheet("font-size: 15px;")
        brand.addWidget(name)
        brand.addStretch()
        sl.addLayout(brand)
        sl.addSpacing(24)

        self.stack = QStackedWidget()
        self.clips = ClipboardPage(store)
        self.settings = SettingsPage(store, cfg, hotkey, capture)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for i, (text, ic, page) in enumerate([("Presse-papiers", "copy", self.clips), ("Réglages", "sliders", self.settings)]):
            b = QPushButton(text)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(icons.icon(ic, C.t2, C.t1))
            b.setIconSize(QSize(16, 16))
            b.setChecked(i == 0)
            b.clicked.connect(lambda _=False, idx=i: self.stack.setCurrentIndex(idx))
            self.group.addButton(b)
            sl.addWidget(b)
            self.stack.addWidget(page)
        sl.addStretch()
        sl.addWidget(label("Historique stocké sur ce PC", "faint"))
        lay.addWidget(side)
        lay.addWidget(self.stack, 1)

    def refresh(self):
        if self.isVisible():
            self.clips.reload()
            self.settings.sync()

    def showEvent(self, e):
        super().showEvent(e)
        winutil.style_titlebar(int(self.winId()))
        self.refresh()

    def closeEvent(self, e):
        if self.quitting:
            e.accept()
        else:
            e.ignore()
            self.hide()
            self.hidden_to_tray.emit()
