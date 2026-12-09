"""Raccourci clavier global et capture d'une nouvelle combinaison.

Une seule écoute clavier (crochet WH_KEYBOARD_LL) dans son propre thread. Elle ne réagit QU'À la combinaison
choisie (modificateurs exacts + touche) et laisse passer toutes les autres touches. Pas de RegisterHotKey :
le raccourci choisi marche toujours, même si une autre application utilise la même combinaison.
La capture d'une nouvelle combinaison lit les codes de touche (pas les noms, qui changent selon la langue).
"""
import ctypes
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ALIASES = {"maj": "shift", "majuscule": "shift", "contrôle": "ctrl", "control": "ctrl", "win": "windows"}
MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "windows": 0x8}
KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "insert": 0x2D, "delete": 0x2E, "home": 0x24,
        "end": 0x23, "page up": 0x21, "page down": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
        **{f"f{i}": 0x70 + i - 1 for i in range(1, 25)}}

KEY_LABELS = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "windows": "Win", "space": "Espace",
              "enter": "Entrée", "esc": "Échap", "tab": "Tab", "page up": "Page ↑", "page down": "Page ↓"}


def key_labels(combo):
    return [KEY_LABELS.get(k, k.upper() if len(k) <= 3 else k.capitalize()) for k in combo.split("+")]


def hotkey_text(combo):
    """« shift+v » -> « Shift + V »."""
    return " + ".join(key_labels(combo))


def parse(combo):
    """« ctrl+shift+v » -> (modificateurs, code de touche), ou None si la combinaison n'est pas utilisable."""
    mods, vk = 0, None
    for token in (ALIASES.get(t.strip(), t.strip()) for t in combo.lower().split("+")):
        if token in MODIFIERS:
            mods |= MODIFIERS[token]
        elif len(token) == 1 and token.isalnum():
            vk = ord(token.upper())
        elif token in KEYS:
            vk = KEYS[token]
        else:
            return None
    return (mods, vk) if mods and vk is not None else None  # il faut au moins un modificateur ET une touche


# --- écoute ciblée de « Shift + lettre »
WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP, WM_QUIT, WM_TIMER = 0x100, 0x101, 0x104, 0x105, 0x12, 0x113
REARM_MS = 20_000   # Windows peut retirer l'écoute sans prévenir (PC lent, veille…) : on la reprend toutes les 20 s
LLKHF_INJECTED = 0x10
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class _KbdLL(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def _down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


MOD_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, VK_LWIN, VK_RWIN, 0x14}  # + Verr. Maj
VK_ESCAPE = 0x1B
NAMES = {vk: name for name, vk in KEYS.items()}


def current_mods():
    return ((MODIFIERS["ctrl"] if _down(VK_CONTROL) else 0) | (MODIFIERS["alt"] if _down(VK_MENU) else 0)
            | (MODIFIERS["shift"] if _down(VK_SHIFT) else 0)
            | (MODIFIERS["windows"] if _down(VK_LWIN) or _down(VK_RWIN) else 0))


def combo_name(mods, vk):
    """(modificateurs, code de touche) -> « ctrl+shift+v », ou "" si la touche n'a pas de nom connu."""
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        key = chr(vk).lower()
    else:
        key = NAMES.get(vk, "")
    if not key or not mods:
        return ""
    order = ["ctrl", "alt", "shift", "windows"]
    return "+".join([m for m in order if mods & MODIFIERS[m]] + [key])


class _LLHook:
    """Écoute clavier bas niveau dans son propre thread : une interface occupée ne ralentit jamais le clavier.
    Windows retire en silence une écoute qui a tardé à répondre : on la réinstalle toutes les 20 s
    (la nouvelle d'abord, puis on retire l'ancienne : aucun trou)."""

    def __init__(self, rearm=True):
        self.rearm = rearm
        self._thread_id = 0
        self._ready = threading.Event()
        self._ok = False
        self._proc = HOOKPROC(self._on_key)  # à garder en vie : Windows en garde l'adresse
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait(2)
        return self._ok

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
        self._ok = bool(hook)
        self._ready.set()
        if not hook:
            return
        timer = user32.SetTimer(None, 0, REARM_MS, None) if self.rearm else 0
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_TIMER:
                fresh = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
                if fresh:
                    user32.UnhookWindowsHookEx(hook)
                    hook = fresh
        if timer:
            user32.KillTimer(None, timer)
        user32.UnhookWindowsHookEx(hook)

    def _on_key(self, n_code, w_param, l_param):
        try:
            if n_code == 0:
                kb = ctypes.cast(l_param, ctypes.POINTER(_KbdLL)).contents
                if self.handle(kb, w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)):
                    return 1  # la touche n'atteint pas l'application active
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def handle(self, kb, down):
        return False


class ComboHook(_LLHook):
    """Réagit à la combinaison choisie (modificateurs exacts) et à rien d'autre."""

    def __init__(self, mods, vk, callback, ignore_injected=True):
        super().__init__()
        self.mods, self.vk, self.callback, self.ignore_injected = mods, vk, callback, ignore_injected
        self.suspended = False      # vrai : on laisse passer la combinaison (ex. panneau ouvert, on y tape un V)
        self._swallowing = False

    def handle(self, kb, down):
        if kb.vkCode != self.vk or (self.ignore_injected and kb.flags & LLKHF_INJECTED):
            return False
        if down:
            if not self.suspended and current_mods() == self.mods:
                if not self._swallowing:
                    self._swallowing = True
                    self.callback()
                return True
            return False
        if self._swallowing:
            self._swallowing = False
            return True
        return False


class GlobalHotkey(QObject):
    triggered = Signal()

    def __init__(self):
        super().__init__()
        self.combo = ""
        self._hook = None
        self.suspended = False
        self.ignore_injected = True  # les tests mettent False pour simuler des touches

    def set_suspended(self, value):
        """Pendant que le panneau est ouvert, la combinaison doit pouvoir s'écrire dans la recherche."""
        self.suspended = value
        if self._hook:
            self._hook.suspended = value

    def set(self, combo):
        """Active la combinaison. Renvoie False seulement si elle est illisible (il faut un modificateur et une touche)."""
        self.clear()
        parsed = parse(combo)
        if not parsed:
            return False
        hook = ComboHook(parsed[0], parsed[1], self.triggered.emit, self.ignore_injected)
        hook.suspended = self.suspended
        if not hook.start():
            return False
        self._hook, self.combo = hook, combo
        return True

    def clear(self):
        if self._hook:
            self._hook.stop()
            self._hook = None
        self.combo = ""


class _CaptureHook(_LLHook):
    """Attend la prochaine touche (autre qu'un modificateur) et note les modificateurs tenus à ce moment."""

    def __init__(self, done):
        super().__init__(rearm=False)
        self.done = done
        self.finished = False

    def handle(self, kb, down):
        if self.finished or kb.vkCode in MOD_VKS or kb.flags & LLKHF_INJECTED:
            return False
        if down:
            self.finished = True
            combo = "" if kb.vkCode == VK_ESCAPE else combo_name(current_mods(), kb.vkCode)
            self.done(combo)
            self.stop()
            return True     # la touche capturée ne s'écrit nulle part
        return False


class HotkeyCapture(QObject):
    """Capture la prochaine combinaison pressée, en suspendant le raccourci actuel pendant ce temps.
    Échap ou 10 s sans rien : on garde l'ancien raccourci."""
    captured = Signal(str)

    def __init__(self, hotkey):
        super().__init__()
        self.hotkey = hotkey

    def start(self):
        previous = self.hotkey.combo
        self.hotkey.clear()
        result = []
        got = threading.Event()

        def done(combo):
            result.append(combo)
            got.set()

        hook = _CaptureHook(done)

        def work():
            if hook.start():
                got.wait(10)
            hook.stop()
            combo = result[0] if result else ""
            time.sleep(0.2)
            if not combo and previous:
                self.hotkey.set(previous)  # rien capturé : on rétablit l'ancien
            self.captured.emit(combo)

        threading.Thread(target=work, daemon=True).start()
