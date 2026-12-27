"""Essai de bout en bout sous Windows : raccourci, recherche, collage, copie, capture, mots de passe ignorés.
Vrai clavier et vrai presse-papiers, base temporaire.   python essai.py chemin\\pince-rust.exe [dossier des images]"""
import ctypes
import ctypes.wintypes
import json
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


(tmp / "pince" / "config.json").write_text('{"hotkey": "shift+v", "max_items": 1000, "excluded_apps": "secretapp"}', "utf-8")


def config(key):
    return json.loads((data / "config.json").read_text("utf-8"))[key]


p = subprocess.Popen([exe, "--hidden"], env=env)
check("démarre", bool(o.wait_for(lambda: o.tray_window(p.pid), 20)))
pump(1)
check("reprend l'historique", query("SELECT COUNT(*) FROM items")[0][0] == 424)
check("reprend les réglages", (config("max_items"), config("excluded_apps")) == (1000, "secretapp"))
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

# --- la grande fenêtre
def main_window():
    return next((h for h, _, vis, (l, t, r, b) in o.windows(p.pid) if vis and r - l >= 850), None)


def click(x, y, right=False, bottom=False):
    """Clic dans la grande fenêtre ; right / bottom : compté depuis le bord opposé."""
    h = main_window()
    r = ctypes.wintypes.RECT()
    o.u.GetClientRect(ctypes.c_void_p(h), ctypes.byref(r))
    pt = ctypes.wintypes.POINT(r.right - x if right else x, r.bottom - y if bottom else y)
    o.u.ClientToScreen(ctypes.c_void_p(h), ctypes.byref(pt))
    o.u.SetCursorPos(pt.x, pt.y)
    pump(0.1)
    o.u.mouse_event(2, 0, 0, 0, 0)
    o.u.mouse_event(4, 0, 0, 0, 0)
    pump(0.4)


def size():
    r = ctypes.wintypes.RECT()
    o.u.GetClientRect(ctypes.c_void_p(main_window()), ctypes.byref(r))
    return r.right, r.bottom


def write(word):
    for c in word:
        o.keys(ord(c))
    pump(0.4)


before = o.memory(p.pid)
second = subprocess.run([exe], env=env, timeout=10)
pump(1.2)
check("un deuxième lancement ouvre la grande fenêtre", second.returncode == 0 and bool(main_window()))
print("      taille de la fenêtre", size(), "mémoire", before, "->", o.memory(p.pid), flush=True)
shot("5-fenetre")
click(100, 46, right=True)
write("BONJOUR")
shot("6-ecrire")
W, H = size()
click(W // 2 + 260 - 24 - 50, H // 2 + 186 - 20 - 18)
row = query("SELECT text, pinned, source FROM items ORDER BY id DESC LIMIT 1")[0]
check("écrit un texte à la main", row[0].lower() == "bonjour" and row[1:] == (1, "Écrit à la main"), row)
write("BONJOUR")
shot("7-cherche-et-apercu")
n = query("SELECT COUNT(*) FROM items")[0][0]
click(50, 42, right=True, bottom=True)
check("la corbeille efface l'élément choisi", query("SELECT COUNT(*) FROM items")[0][0] == n - 1)
o.keys(CTRL, 0x4B)
write("SUSPENDRE")
shot("8-ctrl-k")
o.keys(ENTER)
pump(0.5)
shot("9-reglages")
click(52, 94, right=True)
check("suspend la capture", config("capture_paused") is True)
root.clipboard_clear()
root.clipboard_append("copie pendant la pause")
pump(0.6)
check("rien n'est gardé pendant la pause", not query("SELECT 1 FROM items WHERE text LIKE '%pendant la pause%'"))
click(52, 94, right=True)
check("reprend la capture", config("capture_paused") is False)
click(184 + 60, 44)
click(90, 94, right=True)
o.keys(CTRL, ALT, 0x4B)
pump(0.6)
shot("10-raccourci")
check("change le raccourci", config("hotkey") == "ctrl+alt+k", config("hotkey"))
o.u.PostMessageW(main_window(), 0x10, 0, 0)
pump(1)
check("fermer la fenêtre ne quitte pas", not main_window() and p.poll() is None)
print("      mémoire une fois refermée", o.memory(p.pid), flush=True)
focus()
hotkey()
check("l'ancien raccourci ne fait plus rien", not opened())
o.keys(CTRL, ALT, 0x4B)
pump(0.7)
check("le nouveau raccourci ouvre le panneau", bool(opened()))
o.keys(ESC)
pump(0.3)
p.kill()
p.wait()

# --- mise à jour, servie par ce PC
import hashlib
import http.server
import shutil
import threading

app = tmp / "app"
app.mkdir()
target = app / "Pince Rust.exe"
shutil.copy(exe, target)
new = Path(exe).read_bytes() + b"nouvelle version"
served = []


class Server(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        served.append(self.path)
        port = self.server.server_port
        # une seule mise à jour proposée, sinon l'app relancée recommencerait
        body = new if self.path == "/exe" else json.dumps([] if served.count("/exe") else [{
            "tag_name": "rust-v99.0.0", "draft": False, "assets": [{
                "name": "Pince-Rust.exe", "size": len(new), "browser_download_url": f"http://127.0.0.1:{port}/exe",
                "digest": "sha256:" + (hashlib.sha256(new).hexdigest() if good else "0" * 64)}]}]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
data2 = tmp / "rust2"
data2.mkdir()
(data2 / "config.json").write_text('{"auto_update": true, "imported": true, "hotkey": "ctrl+alt+k"}', "utf-8")
env2 = {**env, "PINCE_RUST_DATA": str(data2), "PINCE_RUST_UPDATES": f"http://127.0.0.1:{server.server_port}/liste"}
good = False
p = subprocess.Popen([str(target), "--hidden"], env=env2)
o.wait_for(lambda: "/exe" in served, 15, 0.1)
pump(2)
check("refuse une mise à jour abîmée", "/exe" in served and p.poll() is None and target.read_bytes() != new)
p.kill()
p.wait()
served.clear()
good = True
p = subprocess.Popen([str(target), "--hidden"], env=env2)
o.wait_for(lambda: p.poll() is not None, 25, 0.1)
pump(5)
tasks = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Pince Rust.exe"], capture_output=True, text=True).stdout
check("se met à jour et se rouvre", target.read_bytes() == new and tasks.count("Pince Rust.exe") == 1, (served, tasks))
check("nettoie derrière elle", [f.name for f in app.iterdir()] == ["Pince Rust.exe"], [f.name for f in app.iterdir()])
subprocess.run(["taskkill", "/F", "/IM", "Pince Rust.exe"], capture_output=True)
print("échecs :", fails)
sys.exit(1 if fails else 0)
