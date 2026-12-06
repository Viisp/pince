"""Mettre un élément sur le presse-papiers, et le coller dans l'application où l'utilisateur était."""
import threading
import time

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QGuiApplication, QImage

from . import winutil

MARKER = "application/x-pince"  # posé sur ce que Pince met lui-même : la capture l'ignore


def put_on_clipboard(item, plain=False):
    md = QMimeData()
    md.setData(MARKER, b"1")
    if item["kind"] == "image":
        md.setImageData(QImage(item["image_path"]))
    elif item["kind"] == "files":
        md.setUrls([QUrl.fromLocalFile(p) for p in item["files"]])
    else:
        md.setText(item["text"])
        if item.get("html") and not plain:
            md.setHtml(item["html"])
    QGuiApplication.clipboard().setMimeData(md)


def paste_into(hwnd, delay=0.06, done=None):
    """Redonne le focus à `hwnd` puis envoie Ctrl+V, sans bloquer l'interface.
    Sécurité : si Windows n'a pas rendu le focus à cette fenêtre, on ne colle PAS (le texte reste
    sur le presse-papiers) plutôt que de risquer de le coller dans une autre application.
    `done(bool)` est appelé à la fin : True si le collage a été envoyé."""

    def run():
        sent = False
        for _ in range(10):
            winutil.focus_window(hwnd)
            time.sleep(0.03)
            if winutil.foreground_window() == hwnd:
                time.sleep(delay)
                sent = winutil.send_ctrl_v()
                break
        if done:
            done(sent)

    threading.Thread(target=run, daemon=True).start()
