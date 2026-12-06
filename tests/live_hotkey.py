"""Le raccourci global s'ouvre vraiment : on appuie sur la combinaison (API Windows) et on vérifie le signal.
Et la combinaison n'atteint pas l'application active (aucun « v » ne s'écrit).
La fenêtre de test reprend le focus avant chaque frappe simulée (si l'utilisateur tape en même temps, le test reste fiable)."""
import ctypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402

from pince import winutil  # noqa: E402
from pince.hotkey import GlobalHotkey  # noqa: E402

app = QApplication([])
target = QPlainTextEdit()
target.show()
hwnd = int(target.winId())

ALT, SHIFT, CTRL, V, KEY_A = 0x12, 0x10, 0x11, 0x56, 0x41
hk = GlobalHotkey()
fired = []
hk.triggered.connect(lambda: fired.append(1))
fails = 0


def check(cond, msg):
    global fails
    print(("OK  " if cond else "KO  ") + msg)
    fails += not cond


def focus():
    """Redonne le focus à la fenêtre de test (l'astuce Alt débloque la règle « premier plan » de Windows)."""
    for _ in range(6):
        ctypes.windll.user32.keybd_event(ALT, 0, 0, 0)
        ctypes.windll.user32.keybd_event(ALT, 0, 2, 0)
        winutil.focus_window(hwnd)
        target.activateWindow()
        target.setFocus()
        QTest.qWait(120)
        if winutil.foreground_window() == hwnd:
            return True
    return False


def press(*vks):
    seq = [winutil._key(v) for v in vks] + [winutil._key(v, True) for v in reversed(vks)]
    arr = (winutil._Input * len(seq))(*seq)
    winutil.user32.SendInput(len(seq), arr, ctypes.sizeof(winutil._Input))


def typed(*vks, wait=300):
    """Appuie sur les touches fenêtre au premier plan, rien d'autre ne traîne ; renvoie (déclenchements, texte)."""
    focus()
    target.clear()
    fired.clear()
    press(*vks)
    QTest.qWait(wait)
    return len(fired), target.toPlainText()


check(focus(), "fenêtre de test au premier plan")

# --- combinaison classique (API officielle)
check(hk.set("alt+shift+v"), "Alt + Shift + V enregistré auprès de Windows")
n, text = typed(ALT, SHIFT, V)
check(n == 1, f"se déclenche une fois (déclenchements : {n})")
check("v" not in text.lower(), f"la combinaison n'atteint pas l'application active ({text!r})")
n, text = typed(CTRL, V)
check(n == 0, "un Ctrl+V ordinaire ne déclenche rien")

# --- Shift + V seul (écoute ciblée)
hk.ignore_injected = False   # le test simule les touches : on accepte celles qui sont « injectées »
check(hk.set("shift+v"), "Shift + V accepté (écoute ciblée, Windows refuse l'enregistrement classique)")
n, text = typed(SHIFT, V)
check(n == 1, f"Shift + V ouvre le panneau, une seule fois (déclenchements : {n})")
check("v" not in text.lower(), f"aucun V écrit dans l'application active ({text!r})")
n, text = typed(V)
check(n == 0 and "v" in text.lower(), f"un « v » minuscule s'écrit normalement et ne déclenche rien ({text!r})")
n, text = typed(SHIFT, KEY_A)
check(n == 0 and "a" in text.lower(), f"Shift + A (autre touche) s'écrit normalement ({text!r})")
n, _ = typed(CTRL, V)
n2, _ = typed(CTRL, SHIFT, V)
check(n == 0 and n2 == 0, "Ctrl + V et Ctrl + Shift + V ne déclenchent rien")
n, _ = typed(ALT, SHIFT, V)
check(n == 0, "Alt + Shift + V ne déclenche pas non plus Shift + V")
hk.set_suspended(True)       # panneau ouvert : Shift + V doit écrire un V dans la recherche
n, text = typed(SHIFT, V)
check(n == 0 and "v" in text.lower(), f"panneau ouvert : Shift + V écrit un V au lieu de rouvrir ({text!r})")
hk.set_suspended(False)
n, text = typed(SHIFT, V)
check(n == 1 and "v" not in text.lower(), "panneau refermé : Shift + V ouvre de nouveau")

# --- changer de combinaison, nettoyer
check(hk.set("ctrl+shift+v") and hk.combo == "ctrl+shift+v", "on peut changer de combinaison")
n, _ = typed(SHIFT, V)
check(n == 0, "l'ancienne écoute Shift + V est bien arrêtée après le changement")
hk.clear()
n, _ = typed(CTRL, SHIFT, V)
check(n == 0, "après clear(), la combinaison ne fait plus rien")
print(f"\n{'TOUT EST BON' if not fails else str(fails) + ' ÉCHEC(S)'}")
sys.exit(1 if fails else 0)
