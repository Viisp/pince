"""Captures du panneau et de la fenêtre avec des données fictives, dans une base temporaire (jamais la vraie)."""
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["PINCE_DATA"] = str(TMP)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "tests" / "out"
OUT.mkdir(exist_ok=True)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pince.config import IMAGES_DIR, Config  # noqa: E402
from pince.hotkey import GlobalHotkey, HotkeyCapture  # noqa: E402
from pince.store import Store  # noqa: E402
from pince.ui.popup import Popup  # noqa: E402
from pince.ui.theme import QSS  # noqa: E402
from pince.ui.window import MainWindow  # noqa: E402

app = QApplication([])
app.setStyle("Fusion")
f = QFont("Segoe UI Variable Text")
f.setPixelSize(13)
app.setFont(f)
app.setStyleSheet(QSS)

cfg = Config(TMP / "config.json")
store = Store(TMP / "t.db")

# données fictives, plausibles
store.add("text", text="Salut Tom, peux-tu m'envoyer le devis avant midi ? Je le valide dès que je l'ai reçu.", source="WhatsApp")
store.add("text", text="https://github.com/Viisp/pince", source="Chrome")
store.add("text", text="def collate(items):\n    return sorted(items, key=lambda i: i.created)", source="VS Code")
store.add("files", files=[r"C:\Users\Tom\Desktop\facture-octobre.pdf", r"C:\Users\Tom\Desktop\devis.docx"], source="Explorateur", info="2 fichier(s)")
store.add("text", text="Réunion jeudi 14 h, salle B. Apporter les plans du chantier et le planning à jour.", source="Outlook")
img = QImage(160, 100, QImage.Format_RGB32)
img.fill(QColor("#2a2a2a"))
p = QPainter(img)
p.setBrush(QColor("#f2542d"))
p.drawEllipse(30, 20, 60, 60)
p.end()
path = IMAGES_DIR / "demo.png"
img.save(str(path))
store.add("image", image_path=str(path), source="Capture d'écran", info="1280 × 720", digest="demo")
store.add("text", text="npm run build && npm run preview", source="Terminal")
store.add_snippet("Mon adresse", "12 rue des Lilas\n75012 Paris")
store.add_snippet("Réponse type", "Bonjour, merci pour votre message. Je reviens vers vous dans la journée.")
for i in store.search("devis"):
    store.pin(i["id"], True)

hotkey = GlobalHotkey()
popup = Popup(store)
win = MainWindow(store, cfg, hotkey, HotkeyCapture(hotkey))
popup.show_popup(0)
QTimer.singleShot(500, lambda: step1())


def step1():
    popup.grab().save(str(OUT / "popup.png"))
    popup.search.setText("adresse")
    QTimer.singleShot(300, step2)


def step2():
    popup.grab().save(str(OUT / "popup_search.png"))
    popup.hide()
    win.show()
    QTimer.singleShot(600, step3)


def step3():
    win.grab().save(str(OUT / "window.png"))
    win.stack.setCurrentIndex(1)
    win.group.buttons()[1].setChecked(True)
    QTimer.singleShot(400, step4)


def step4():
    win.grab().save(str(OUT / "settings.png"))
    app.quit()


app.exec()
print("done")
