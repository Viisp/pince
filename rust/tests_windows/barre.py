"""Pince ne doit avoir un bouton dans la barre des tâches que lorsque sa grande fenêtre est ouverte.
    python barre.py chemin.exe     (demande le paquet uiautomation)"""
import os
import subprocess
import sys
import tempfile
import time

import uiautomation as auto

import outils as o


def buttons():
    """Boutons de Pince réellement présents dans la barre des tâches de Windows."""
    bar = auto.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
    return [c.Name for c, _ in auto.WalkControl(bar, maxDepth=12)
            if "TaskListButton" in c.ClassName and "pince" in c.Name.lower()]


def big(pid):
    return next((h for h, _, vis, (l, _t, r, _b) in o.windows(pid) if vis and r - l >= 850), None)


def step(name, expected):
    global fails
    time.sleep(1.5)
    got = buttons()
    ok = len(got) == expected
    fails += not ok
    print("OK   " if ok else "ÉCHEC", name, got, flush=True)


fails = 0
exe = sys.argv[1]
tmp = tempfile.mkdtemp()
env = {**os.environ, "PINCE_RUST_DATA": tmp, "PINCE_DATA": tmp, "PINCE_RUST_TEST": "1"}
p = subprocess.Popen([exe, "--hidden"], env=env)
o.wait_for(lambda: o.tray_window(p.pid), 20)
step("au démarrage", 0)
for n in (1, 2, 3):
    o.click_tray(p.pid)
    step(f"panneau ouvert ({n})", 0)
    o.keys(0x1B)
    step(f"panneau fermé ({n})", 0)
for n in (1, 2):
    subprocess.run([exe], env=env, timeout=10)
    step(f"grande fenêtre ouverte ({n})", 1)
    o.u.PostMessageW(big(p.pid), 0x10, 0, 0)
    step(f"grande fenêtre fermée ({n})", 0)
    o.click_tray(p.pid)
    step(f"panneau ouvert après la fenêtre ({n})", 0)
    o.keys(0x1B)
    step(f"panneau refermé ({n})", 0)
p.kill()
sys.exit(1 if fails else 0)
