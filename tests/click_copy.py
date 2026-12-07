"""Un clic sur un élément copie (pastille « Copié ») et ferme le panneau, qu'il soit ouvert par Maj + V ou par l'icône.
Hors écran : presse-papiers interne à Qt, base temporaire, rien ne touche au vrai presse-papiers."""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
tmp = Path(tempfile.mkdtemp(prefix="pince-click-"))
os.environ["APPDATA"] = str(tmp)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pince.store import Store
from pince.ui.popup import Popup

app = QApplication([])
results = []


def check(name, cond, info=""):
    results.append(bool(cond))
    print(("OK   " if cond else "ÉCHEC"), name, info)


def pump(t):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


store = Store(str(tmp / "pince.db"))
for t in ("premier", "deuxième", "troisième"):
    store.add("text", text=t)
popup = Popup(store)
for label, hwnd in (("ouvert par Maj + V", 12345), ("ouvert par l'icône", 0)):
    QGuiApplication.clipboard().setText("avant")
    popup.show_popup(prev_hwnd=hwnd)
    pump(0.2)
    idx = popup.list.model().index(1, 0)
    item = idx.data(Qt.UserRole)
    QTest.mouseClick(popup.list.viewport(), Qt.LeftButton, Qt.NoModifier, popup.list.visualRect(idx).center())
    pump(0.1)
    check(f"{label} : un clic copie l'élément", QGuiApplication.clipboard().text() == item["text"], QGuiApplication.clipboard().text())
    check(f"{label} : pastille « Copié » affichée", popup.toast.isVisible() and popup.toast.text == "Copié")
    pump(0.9)
    check(f"{label} : le panneau se ferme ensuite", not popup.isVisible())
failed = results.count(False)
print(f"\n{len(results) - failed}/{len(results)} vérifications OK")
sys.stdout.flush()
os._exit(1 if failed else 0)              # sortie directe : évite un plantage de Qt à la fermeture du script
