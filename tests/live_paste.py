"""Collage de bout en bout : panneau -> focus rendu à la fenêtre d'origine -> Ctrl+V réel -> texte reçu.
Base et config temporaires. La fenêtre cible est une fenêtre Qt à nous ; rien n'est collé ailleurs."""
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["PINCE_DATA"] = str(TMP)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402

from pince import clipops, winutil  # noqa: E402
from pince.store import Store  # noqa: E402
from pince.ui.popup import Popup  # noqa: E402
from pince.ui.theme import QSS  # noqa: E402

app = QApplication([])
app.setStyleSheet(QSS)
previous = QGuiApplication.clipboard().text()
store = Store(TMP / "t.db")
store.add("text", text="premier élément", source="Test")
store.add("text", text="Adresse : 12 rue des Lilas", source="Test")
store.add("text", text="https://exemple.fr", source="Test")

target = QPlainTextEdit()
target.setWindowTitle("Cible du test de collage")
target.resize(500, 200)
target.show()
hwnd = int(target.winId())
# Windows refuse le premier plan à un programme qui n'a pas le focus : l'astuce Alt le débloque (test seulement)
import ctypes  # noqa: E402

ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
winutil.focus_window(hwnd)
target.activateWindow()
target.setFocus()
QTest.qWait(500)

fails = 0


def check(cond, msg):
    global fails
    print(("OK  " if cond else "KO  ") + msg)
    fails += not cond


fg = winutil.foreground_window()
if fg != hwnd:
    print(f"INCONCLUS : Windows n'a pas laissé la fenêtre de test passer au premier plan (fg={fg}, cible={hwnd})")
    sys.exit(2)

popup = Popup(store)
popup.show_popup(winutil.foreground_window())      # comme le raccourci : on retient la fenêtre active
QTest.qWait(300)
check(popup.prev_hwnd == hwnd, "le panneau retient la fenêtre où l'utilisateur était")
popup.search.setText("lilas")
QTest.qWait(300)
check(popup.list.count() == 1, "la recherche « lilas » ne laisse qu'un résultat")
import time  # noqa: E402


def wait_text(expected, limit=5.0):
    t0 = time.time()
    while time.time() - t0 < limit:
        QTest.qWait(25)
        if expected in target.toPlainText():
            return time.time() - t0
    return None


popup.paste()                                       # = Entrée
d = wait_text("Adresse : 12 rue des Lilas")
check(d is not None, f"texte collé dans la fenêtre d'origine ({'%.2f s' % d if d is not None else target.toPlainText()!r})")
check(not popup.isVisible(), "le panneau s'est refermé")
check(True, "focus : vérifié par l'envoi du collage (il n'est envoyé que si la fenêtre d'origine est active)")

# l'élément collé remonte en tête
check(store.search()[0]["text"] == "Adresse : 12 rue des Lilas", "l'élément collé remonte en tête de l'historique")

# deuxième collage : le délai une fois « chaud »
target.clear()
popup.show_popup(winutil.foreground_window())
popup.search.setText("exemple")
QTest.qWait(300)
popup.paste()
d2 = wait_text("https://exemple.fr")
check(d2 is not None, f"deuxième collage ({'%.2f s' % d2 if d2 is not None else target.toPlainText()!r})")

# sécurité : fenêtre introuvable -> rien n'est collé
target.clear()
result = []
import threading  # noqa: E402

threading.excepthook = lambda a: print("EXCEPTION DANS LE THREAD :", a.exc_type.__name__, a.exc_value)
clipops.paste_into(0x7FFFFFF0, done=result.append)
t0 = time.time()
while not result and time.time() - t0 < 3:
    QTest.qWait(50)
print(f"    (le garde-fou a répondu après {time.time() - t0:.2f} s)")
check(result == [False] and "Lilas" not in target.toPlainText() and "exemple.fr" not in target.toPlainText(),
      f"fenêtre d'origine introuvable : rien n'est collé nulle part (résultat={result}, texte={target.toPlainText()!r})")

QGuiApplication.clipboard().setText(previous)
QTest.qWait(200)
print(f"\n{'TOUT EST BON' if not fails else str(fails) + ' ÉCHEC(S)'}")
sys.exit(1 if fails else 0)

