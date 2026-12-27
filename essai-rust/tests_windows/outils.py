"""Petits outils communs aux essais sous Windows (bibliothèque standard seulement)."""
import ctypes
import sqlite3
import struct
import time
import zlib
from ctypes import wintypes as w

u = ctypes.WinDLL("user32", use_last_error=True)
k = ctypes.WinDLL("kernel32", use_last_error=True)
g = ctypes.WinDLL("gdi32")
u.SetProcessDPIAware()
ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
u.EnumWindows.argtypes = [ENUM, w.LPARAM]
u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
u.IsWindowVisible.argtypes = [w.HWND]
u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
u.GetDC.argtypes = [w.HWND]
u.GetDC.restype = w.HDC
u.ReleaseDC.argtypes = [w.HWND, w.HDC]
u.GetForegroundWindow.restype = w.HWND
g.GetPixel.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
g.GetPixel.restype = w.DWORD
k.OpenProcess.restype = w.HANDLE
k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4


def windows(pid):
    """[(hwnd, classe, visible, (gauche, haut, droite, bas))] des fenêtres d'un programme."""
    out = []

    def cb(h, _):
        p = w.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid:
            name = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(h, name, 256)
            r = w.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            out.append((h, name.value, bool(u.IsWindowVisible(h)), (r.left, r.top, r.right, r.bottom)))
        return True

    u.EnumWindows(ENUM(cb), 0)
    return out


def wait_for(f, timeout=20, step=0.002):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        r = f()
        if r:
            return r
        time.sleep(step)
    return None


def tray_window(pid):
    return next((h for h, c, _, _ in windows(pid) if c == "PinceRustEssai" or "TrayIconMessageWindow" in c), None)


def popup(pid):
    """Le panneau visible : une fenêtre haute et étroite (500 × 610, plus l'échelle de l'écran)."""
    for h, _, vis, (l, t, r, b) in windows(pid):
        if vis and r - l >= 490 and 1.18 < (b - t) / (r - l) < 1.26:
            return h, (l, t, r, b)
    return None


def painted(rect):
    """Vrai quand le fond du panneau est réellement à l'écran."""
    dc = u.GetDC(None)
    c = g.GetPixel(dc, (rect[0] + rect[2]) // 2, rect[1] + 5)
    u.ReleaseDC(None, dc)
    return c == 0x1A1A1A


def click_tray(pid):
    h = tray_window(pid)
    rust = any(c == "PinceRustEssai" for _, c, _, _ in windows(pid))
    if rust:
        u.PostMessageW(h, 0x8001, 0, 0x0202)
    else:  # Qt : WM_APP + 101, NIN_SELECT
        u.PostMessageW(h, 0x8000 + 101, 0, 0x0400)


class _KI(ctypes.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t),
                ("pad", ctypes.c_ulonglong)]


class _IN(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("ki", _KI)]


def keys(*vks):
    """Appuie sur les touches dans l'ordre puis les relâche."""
    seq = [(v, 0) for v in vks] + [(v, 2) for v in reversed(vks)]
    arr = (_IN * len(seq))(*[_IN(1, _KI(vk=v, flags=f)) for v, f in seq])
    return u.SendInput(len(seq), arr, ctypes.sizeof(_IN)) == len(seq)


class _MEM(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in (
        "peak_ws", "ws", "a", "b", "c", "d", "pagefile", "peak_pagefile", "private")] + [
        ("private_ws", ctypes.c_size_t), ("shared", ctypes.c_ulonglong)]


def memory(pid):
    """(mémoire du Gestionnaire des tâches, mémoire réservée) en Mo. La première vaut 0 si Windows ne la donne pas."""
    h = k.OpenProcess(0x1000, False, pid)
    m = _MEM()
    m.cb = ctypes.sizeof(m)
    if not k.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb):
        m.cb = _MEM.private_ws.offset
        k.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb)
    k.CloseHandle(h)
    return round(m.private_ws / 2**20, 1), round(m.private / 2**20, 1), round(m.ws / 2**20, 1)


def cpu_seconds(pid):
    h = k.OpenProcess(0x1000, False, pid)
    t = [ctypes.c_ulonglong() for _ in range(4)]
    k.GetProcessTimes(h, *[ctypes.byref(x) for x in t])
    k.CloseHandle(h)
    return (t[2].value + t[3].value) / 1e7


def png(path, width, height):
    raw = b"".join(b"\0" + b"".join(bytes((x % 256, 90, y % 256)) if (x // 40 + y // 40) % 2 else b"\x22\x22\x22"
                                    for x in range(width)) for y in range(height))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def seed(folder, schema):
    """Faux historique : 400 textes, 20 images, des fichiers, un lien, un épinglé."""
    (folder / "images").mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "pince.db")
    db.executescript(schema)
    now = time.time()
    sql = ("INSERT INTO items (kind, text, image_path, files, info, source, search, digest, created, used, pinned) "
           "VALUES (?,?,?,?,?,?,?,?,?,?,?)")
    rows = [("text", f"Ancien texte numéro {i}", "", "[]", "", "Bloc-notes", f"ancien texte numero {i}", 0)
            for i in range(400)]
    for i in range(20):
        p = folder / "images" / f"{i}.png"
        png(p, 1280, 720 + i)
        rows.append(("image", "", str(p), "[]", f"1280 × {720 + i}", "Capture d'écran", "capture", 0))
    rows += [("files", "", "", '["D:\\\\Videos\\\\démo.mp4"]', "1 fichier(s)", "Explorateur", "demo.mp4", 0),
             ("text", "https://github.com/Viisp/pince", "", "[]", "", "Chrome", "https://github.com/viisp/pince", 0),
             ("text", "Compte rendu de la réunion de ce matin, avec les points à revoir avant vendredi prochain",
              "", "[]", "", "Word", "compte rendu de la reunion de ce matin", 0),
             ("text", "12 rue des Lilas, 75011 Paris", "", "[]", "", "Chrome", "12 rue des lilas, 75011 paris", 1)]
    for n, r in enumerate(rows):
        t = now - (len(rows) - n) * 300
        db.execute(sql, (*r[:7], str(n), t, t, r[7]))
    db.commit()
    db.close()
