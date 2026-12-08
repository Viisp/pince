"""Raccourci clavier global et capture d'une nouvelle combinaison.

Deux mécanismes :
- Combinaisons avec Ctrl, Alt ou Win : l'API officielle RegisterHotKey. Aucune autre touche n'est interceptée.
- « Shift + V » seul : Windows refuse de l'enregistrer (il bloquerait les V majuscules), donc une écoute clavier
  ciblée (crochet WH_KEYBOARD_LL) qui ne réagit QU'À cette combinaison et laisse passer toutes les autres touches.
"""
import ctypes
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]

WM_HOTKEY = 0x0312
HOTKEY_ID = 0x5043  # « PC »
MOD_NOREPEAT = 0x4000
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
    for token in (t.strip() for t in combo.lower().split("+")):
        if token in MODIFIERS:
            mods |= MODIFIERS[token]
        elif len(token) == 1 and token.isalnum():
            vk = ord(token.upper())
        elif token in KEYS:
            vk = KEYS[token]
        else:
            return None
    return (mods, vk) if mods and vk is not None else None  # il faut au moins un modificateur ET une touche


def is_shift_letter(combo):
    """Vrai pour « shift+<lettre> » : la seule forme que Windows refuse et qu'on gère par écoute ciblée."""
    parts = [t.strip() for t in combo.lower().split("+")]
    return len(parts) == 2 and parts[0] == "shift" and len(parts[1]) == 1 and parts[1].isalpha()


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.callback()
                return True, 0
        return False, 0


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


class ShiftLetterHook:
    """Réagit à Shift + <lettre> et à rien d'autre. Tourne dans son propre thread : une interface occupée
    ne ralentit jamais le clavier du système."""

    def __init__(self, vk, callback, ignore_injected=True):
        self.vk, self.callback, self.ignore_injected = vk, callback, ignore_injected
        self.suspended = False      # vrai : on laisse passer la combinaison (ex. panneau ouvert, on y tape un V)
        self._swallowing = False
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
        # Windows retire en silence une écoute clavier qui a tardé à répondre (aucun moyen de le savoir).
        # On la réinstalle donc régulièrement : la nouvelle d'abord, puis on retire l'ancienne (aucun trou).
        timer = user32.SetTimer(None, 0, REARM_MS, None)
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
                if kb.vkCode == self.vk and not (self.ignore_injected and kb.flags & LLKHF_INJECTED):
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if (not self.suspended and _down(VK_SHIFT) and not _down(VK_CONTROL) and not _down(VK_MENU)
                                and not _down(VK_LWIN) and not _down(VK_RWIN)):
                            if not self._swallowing:
                                self._swallowing = True
                                self.callback()
                            return 1  # la touche n'atteint pas l'application active (pas de « V » écrit)
                    elif w_param in (WM_KEYUP, WM_SYSKEYUP) and self._swallowing:
                        self._swallowing = False
                        return 1
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)


class GlobalHotkey(QObject):
    triggered = Signal()

    def __init__(self):
        super().__init__()
        self.combo = ""
        self._registered = False
        self._hook = None
        self.suspended = False
        self.ignore_injected = True  # les tests mettent False pour simuler des touches
        self._filter = _Filter(self.triggered.emit)
        QCoreApplication.instance().installNativeEventFilter(self._filter)

    def set_suspended(self, value):
        """Pendant que le panneau est ouvert, « Shift + V » doit pouvoir écrire un V dans la recherche."""
        self.suspended = value
        if self._hook:
            self._hook.suspended = value

    def set(self, combo):
        """Active la combinaison. Renvoie False si elle est inutilisable ou déjà prise par une autre application."""
        self.clear()
        if is_shift_letter(combo):
            hook = ShiftLetterHook(ord(combo.split("+")[1].strip().upper()), self.triggered.emit, self.ignore_injected)
            hook.suspended = self.suspended
            if not hook.start():
                return False
            self._hook, self.combo = hook, combo
            return True
        parsed = parse(combo)
        if not parsed:
            return False
        mods, vk = parsed
        if not user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            return False
        self.combo, self._registered = combo, True
        return True

    def clear(self):
        if self._registered:
            user32.UnregisterHotKey(None, HOTKEY_ID)
            self._registered = False
        if self._hook:
            self._hook.stop()
            self._hook = None


class HotkeyCapture(QObject):
    """Capture la prochaine combinaison pressée, en suspendant le raccourci actuel pendant ce temps."""
    captured = Signal(str)

    def __init__(self, hotkey):
        super().__init__()
        self.hotkey = hotkey

    def start(self):
        import keyboard  # utilisé seulement ici, le temps d'une capture

        previous = self.hotkey.combo
        self.hotkey.clear()

        def work():
            try:
                combo = keyboard.read_hotkey(suppress=False)
            except Exception:
                combo = ""
            time.sleep(0.3)
            if not combo and previous:
                self.hotkey.set(previous)  # rien capturé : on rétablit l'ancien
            self.captured.emit(combo)

        threading.Thread(target=work, daemon=True).start()

