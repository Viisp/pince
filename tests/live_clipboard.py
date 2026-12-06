"""Test sur le VRAI presse-papiers Windows : texte, image, fichiers, mots de passe, pause, applications ignorées.
Utilise une base et une config temporaires ; rétablit le texte du presse-papiers à la fin."""
import ctypes
import os
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["PINCE_DATA"] = str(TMP)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QMimeData, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pince import clipops  # noqa: E402
from pince.config import Config  # noqa: E402
from pince.monitor import ClipboardMonitor  # noqa: E402
from pince.store import Store  # noqa: E402

app = QApplication([])
cfg = Config(TMP / "config.json")
store = Store(TMP / "t.db")
monitor = ClipboardMonitor(store, cfg)
clip = QGuiApplication.clipboard()
previous = clip.text()

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32.OpenClipboard.argtypes = [wintypes.HWND]
u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
u32.SetClipboardData.restype = ctypes.c_void_p
u32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
u32.RegisterClipboardFormatW.restype = wintypes.UINT
k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
k32.GlobalAlloc.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]


def set_native(text, flags=None):
    """Comme un gestionnaire de mots de passe : texte + formats réservés posés directement via l'API Windows."""
    for _ in range(20):
        if u32.OpenClipboard(None):
            break
        QTest.qWait(30)
    u32.EmptyClipboard()

    def put(fmt, data):
        h = k32.GlobalAlloc(0x0042, len(data))
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        u32.SetClipboardData(fmt, h)

    put(13, (text + "\0").encode("utf-16-le"))
    for name, data in (flags or {}).items():
        put(u32.RegisterClipboardFormatW(name), data)
    u32.CloseClipboard()


def settle():
    QTest.qWait(450)


fails = 0


def check(cond, msg):
    global fails
    print(("OK  " if cond else "KO  ") + msg)
    fails += not cond


def newest():
    items = store.search()
    return items[0] if items else None


# 1. texte
clip.setText("Texte copié par le test")
settle()
it = newest()
check(it and it["kind"] == "text" and it["text"] == "Texte copié par le test", "texte capturé")
check(it and it["source"] != "", f"application d'origine reconnue : {it['source']!r}" if it else "source")

# 2. mise en forme conservée
md = QMimeData()
md.setText("Gras et normal")
md.setHtml("<b>Gras</b> et normal")
clip.setMimeData(md)
settle()
it = newest()
check(it and "Gras" in it["html"] and it["text"] == "Gras et normal", "texte avec mise en forme (HTML) conservé")

# 3. image
img = QImage(40, 30, QImage.Format_RGB32)
img.fill(QColor("#f2542d"))
clip.setImage(img)
settle()
it = newest()
check(it and it["kind"] == "image" and it["info"] == "40 × 30" and Path(it["image_path"]).exists(),
      "image capturée, enregistrée en PNG, dimensions lues")

# 4. fichiers
f = TMP / "exemple.txt"
f.write_text("x")
md = QMimeData()
md.setUrls([QUrl.fromLocalFile(str(f))])
clip.setMimeData(md)
settle()
it = newest()
check(it and it["kind"] == "files" and it["files"] == [str(f)], "fichier copié dans l'Explorateur capturé")

# 5. ce que Pince colle lui-même n'est pas recapturé
before = store.count()
clipops.put_on_clipboard(store.search("gras")[0])
settle()
check(store.count() == before, "ce que Pince remet sur le presse-papiers n'est pas capturé en double")

# 6. mots de passe : drapeaux posés comme le font les gestionnaires
before = store.count()
set_native("motdepasse-secret-1", {"ExcludeClipboardContentFromMonitorProcessing": b"\x01\x00\x00\x00"})
settle()
check(store.count() == before and not store.search("secret"), "drapeau « Exclude… » : le mot de passe n'est PAS gardé")

set_native("motdepasse-secret-2", {"CanIncludeInClipboardHistory": b"\x00\x00\x00\x00"})
settle()
check(not store.search("secret"), "drapeau « CanIncludeInClipboardHistory = 0 » : le mot de passe n'est PAS gardé")

set_native("texte-normal-natif", {"CanIncludeInClipboardHistory": b"\x01\x00\x00\x00"})
settle()
check(store.search("natif"), "même drapeau mais = 1 (autorisé) : le texte est gardé")

# 7. application ignorée
exe = Path(sys.executable).stem.lower()
cfg.data["excluded_apps"] = exe
clip.setText("copié par une application ignorée")
settle()
check(not store.search("ignoree"), f"application ignorée ({exe}) : rien n'est gardé")
cfg.data["excluded_apps"] = ""

# 8. pause
cfg.data["capture_paused"] = True
clip.setText("copié pendant la pause")
settle()
check(not store.search("pause"), "capture suspendue : rien n'est gardé")
cfg.data["capture_paused"] = False
clip.setText("copié après la pause")
settle()
check(store.search("apres la pause"), "capture reprise : le texte est gardé")

# 9. limite de taille
cfg.data["max_items"] = 3
for n in range(6):
    clip.setText(f"limite {n}")
    settle()
check(store.count(pinned=False) <= 3, f"historique limité à 3 : {store.count(pinned=False)} gardés")

clip.setText(previous)
QTest.qWait(200)
print(f"\n{'TOUT EST BON' if not fails else str(fails) + ' ÉCHEC(S)'}")
sys.exit(1 if fails else 0)
