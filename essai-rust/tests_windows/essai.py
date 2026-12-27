"""Essai de bout en bout sous Windows : raccourci, recherche, collage, copie, capture, mots de passe ignorés.
Vrai clavier et vrai presse-papiers, base temporaire.   python essai.py chemin\\pince-rust.exe [dossier des images]"""
import ctypes
import ctypes.wintypes
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

import outils as o

exe = sys.argv[1]
shots = Path(sys.argv[2]) if len(sys.argv) > 2 else None
tmp = Path(tempfile.mkdtemp())
schema = re.search(r'SCHEMA = """(.*?)"""', (Path(__file__).parents[2] / "pince/store.py").read_text("utf-8"), re.S)[1]
o.seed(tmp / "pince", schema)
data = tmp / "rust"
env = {**os.environ, "PINCE_DATA": str(tmp / "pince"), "PINCE_RUST_DATA": str(data), "PINCE_RUST_TEST": "1"}
CTRL, ALT, SHIFT, ENTER, ESC, DEL, DOWN = 0x11, 0x12, 0x10, 0x0D, 0x1B, 0x2E, 0x28
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(("OK    " if ok else "ÉCHEC ") + name, detail if not ok else "", flush=True)


root = tk.Tk()
root.geometry("300x200+20+20")
box = tk.Text(root)
box.pack()


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.005)


def focus():
    box.delete("1.0", "end")
    root.lift()
    o.keys(0xE8)
    root.focus_force()
    box.focus_force()
    pump(0.4)


def shot(name):
    if shots:
        from PIL import ImageGrab
        shots.mkdir(exist_ok=True)
        ImageGrab.grab().save(shots / f"{name}.png")


def query(sql):
    db = sqlite3.connect(data / "pince.db")
    try:
        return db.execute(sql).fetchall()
    finally:
        db.close()


def opened():
    return o.popup(p.pid)


def hotkey():
    o.keys(SHIFT, 0x56)
    pump(0.7)


data.mkdir()
(data / "config.json").write_text('{"hotkey": "shift+v"}', "utf-8")
p = subprocess.Popen([exe], env=env)
check("démarre", bool(o.wait_for(lambda: o.tray_window(p.pid), 20)))
pump(1)
check("reprend l'historique", query("SELECT COUNT(*) FROM items")[0][0] == 424)
check("images copiées chez lui", str(data) in query("SELECT image_path FROM items WHERE kind='image'")[0][0])

focus()
hotkey()
check("le raccourci ouvre le panneau", bool(opened()))
check("le panneau est devant", bool(opened()) and o.u.GetForegroundWindow() == opened()[0])
shot("1-ouvert")
for c in "REUNION":
    o.keys(ord(c))
pump(0.5)
shot("2-recherche")
o.keys(ENTER)
pump(0.8)
check("Entrée ferme le panneau", not opened())
check("colle dans la fenêtre d'avant", box.get("1.0", "end").startswith("Compte rendu de la réunion"), repr(box.get("1.0", "end")))

focus()
hotkey()
hotkey()
check("le raccourci referme le panneau", not opened())
check("aucune touche ne fuit", box.get("1.0", "end").strip() == "", repr(box.get("1.0", "end")))

hotkey()
o.keys(DOWN)
o.keys(CTRL, 0x50)
pump(0.4)
check("Ctrl + P épingle", query("SELECT COUNT(*) FROM items WHERE pinned=1")[0][0] == 2)
o.keys(DEL)
pump(0.3)
check("Suppr efface", query("SELECT COUNT(*) FROM items")[0][0] == 423)
shot("3-epingle")
o.keys(ESC)
pump(0.3)
check("Échap ferme", not opened())

hotkey()
_, r = opened()
s = (r[2] - r[0]) / 500
o.u.SetCursorPos(int(r[0] + 200 * s), int(r[1] + (101 + 58 * 2 + 29) * s))
o.u.mouse_event(2, 0, 0, 0, 0)
o.u.mouse_event(4, 0, 0, 0, 0)
pump(0.35)
shot("4-copie")
pump(0.8)
check("un clic copie puis ferme", not opened())
hotkey()
o.u.SetCursorPos(150, 120)
o.u.mouse_event(2, 0, 0, 0, 0)
o.u.mouse_event(4, 0, 0, 0, 0)
pump(0.5)
check("un clic ailleurs ferme", not opened())

root.clipboard_clear()
root.clipboard_append("copié depuis ailleurs é€")
pump(0.8)
row = query("SELECT text, kind FROM items ORDER BY used DESC LIMIT 1")[0]
check("garde une nouvelle copie", row == ("copié depuis ailleurs é€", "text"), row)

u, k = o.u, o.k
k.GlobalAlloc.restype = k.GlobalLock.restype = ctypes.c_void_p
k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]


def put(fmt, raw):
    h = k.GlobalAlloc(2, len(raw))
    ctypes.memmove(k.GlobalLock(h), raw, len(raw))
    k.GlobalUnlock(h)
    u.SetClipboardData(fmt, h)


u.OpenClipboard(root.winfo_id())
u.EmptyClipboard()
put(13, "motdepasse-secret\0".encode("utf-16-le"))
put(u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing"), b"\0\0\0\0")
u.CloseClipboard()
pump(0.8)
check("ignore les mots de passe", not query("SELECT 1 FROM items WHERE text LIKE '%secret%'"))

root.attributes("-fullscreen", True)
focus()
hotkey()
check("rien ne s'ouvre pendant un jeu en plein écran", not opened())
check("le jeu reçoit bien la touche", box.get("1.0", "end").strip().lower() == "v", repr(box.get("1.0", "end")))
root.attributes("-fullscreen", False)
focus()
o.u.ClipCursor(ctypes.byref(ctypes.wintypes.RECT(30, 60, 200, 200)))
hotkey()
check("rien ne s'ouvre quand un jeu fenêtré tient la souris", not opened())
o.u.ClipCursor(None)
focus()
hotkey()
check("remarche hors du jeu", bool(opened()))
o.keys(ESC)
pump(0.3)

second = subprocess.run([exe], env=env, timeout=10)
pump(0.6)
check("un deuxième lancement ouvre le premier", second.returncode == 0 and bool(opened()))
o.keys(ESC)
pump(0.3)
check("toujours en vie", p.poll() is None)
p.kill()
print("échecs :", fails)
sys.exit(1 if fails else 0)
