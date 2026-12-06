"""Surveille le presse-papiers et garde ce qui est copié : texte (avec sa mise en forme), fichiers, images."""
import os

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from . import winutil
from .clipops import MARKER
from .config import IMAGES_DIR
from .store import digest_of

MAX_TEXT = 2_000_000
MAX_HTML = 300_000


def flagged_private(mime):
    """Vrai si l'application d'origine demande à Windows de ne pas garder ce contenu.
    Les gestionnaires de mots de passe posent ces drapeaux sur ce qu'ils copient."""
    for fmt in mime.formats():
        low = fmt.lower()
        if "excludeclipboardcontentfrommonitorprocessing" in low:
            return True
        if "canincludeinclipboardhistory" in low:
            data = bytes(mime.data(fmt))
            if len(data) >= 4 and int.from_bytes(data[:4], "little") == 0:
                return True
    return False


class ClipboardMonitor(QObject):
    captured = Signal(int)  # identifiant de l'élément ajouté ou remonté

    def __init__(self, store, cfg):
        super().__init__()
        self.store, self.cfg = store, cfg
        self.clipboard = QGuiApplication.clipboard()
        # dataChanged arrive parfois plusieurs fois, ou avant que l'application ait fini d'écrire : on attend un peu
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._read)
        self.clipboard.dataChanged.connect(self._timer.start)

    def _read(self):
        if self.cfg["capture_paused"]:
            return
        mime = self.clipboard.mimeData()
        if mime is None or mime.hasFormat(MARKER):  # ce que Pince a lui-même posé
            return
        name, exe = winutil.clipboard_owner()
        if self.cfg["ignore_sensitive"]:
            if flagged_private(mime):
                return
            excluded = [line.strip().lower() for line in self.cfg["excluded_apps"].splitlines() if line.strip()]
            if any(e in exe or e in name.lower() for e in excluded):
                return
        try:
            item_id = self._capture(mime, name)
        except Exception:
            return
        if item_id:
            self.store.trim(self.cfg["max_items"])
            self.captured.emit(item_id)

    def _capture(self, mime, source):
        # fichiers copiés dans l'Explorateur
        if mime.hasUrls():
            paths = [os.path.normpath(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
            if paths and len(paths) == len(mime.urls()):
                return self.store.add("files", files=paths, source=source, info=f"{len(paths)} fichier(s)")
        # texte : prioritaire, car un tableau copié depuis Excel fournit aussi une image
        if mime.hasText() and mime.text().strip():
            html = mime.html() if mime.hasHtml() else ""
            return self.store.add("text", text=mime.text()[:MAX_TEXT], html=html if len(html) <= MAX_HTML else "",
                                  source=source)
        if self.cfg["keep_images"] and mime.hasImage():
            image = self.clipboard.image()
            if image.isNull():
                return None
            data = QByteArray()
            buf = QBuffer(data)
            buf.open(QIODevice.WriteOnly)
            image.save(buf, "PNG")
            png = bytes(data)
            if len(png) > self.cfg["max_image_mb"] * 1_000_000:
                return None
            digest = digest_of("image", png)
            path = IMAGES_DIR / f"{digest}.png"
            if not path.exists():
                path.write_bytes(png)
            return self.store.add("image", image_path=str(path), source=source, digest=digest,
                                  info=f"{image.width()} × {image.height()}")
        return None
