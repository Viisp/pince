"""Fonctions Windows : fenêtre active, application qui a copié, démarrage automatique, barre de titre sombre."""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.GetClipboardOwner.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Pince"

FRIENDLY = {
    "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "brave": "Brave", "opera": "Opera",
    "code": "VS Code", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook",
    "explorer": "Explorateur", "notepad": "Bloc-notes", "windowsterminal": "Terminal", "cmd": "Invite de commandes",
    "powershell": "PowerShell", "pwsh": "PowerShell", "discord": "Discord", "slack": "Slack", "spotify": "Spotify",
    "claude": "Claude", "notion": "Notion", "obsidian": "Obsidian", "whatsapp": "WhatsApp", "telegram": "Telegram",
    "snippingtool": "Capture d'écran", "screenclippinghost": "Capture d'écran", "applicationframehost": "Windows",
}


def foreground_window():
    return user32.GetForegroundWindow() or 0


def focus_window(hwnd):
    """Rend le focus à une fenêtre (celle où l'utilisateur était avant d'ouvrir le panneau)."""
    if hwnd and user32.IsWindow(hwnd):
        user32.SetForegroundWindow(hwnd)


class _KeyboardInput(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _InputUnion(ctypes.Union):
    _fields_ = [("ki", _KeyboardInput), ("mi", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
VK_SHIFT, VK_CONTROL, VK_MENU, VK_V, KEYEVENTF_KEYUP = 0x10, 0x11, 0x12, 0x56, 0x2


def _key(vk, up=False):
    i = _Input(type=1)  # INPUT_KEYBOARD
    i.u.ki = _KeyboardInput(wVk=vk, dwFlags=KEYEVENTF_KEYUP if up else 0)
    return i


def send_ctrl_v():
    """Envoie Ctrl+V à la fenêtre active (API Windows SendInput). Relâche d'abord Shift et Alt : si l'utilisateur
    tient encore une de ces touches, le collage ne serait pas un Ctrl+V pur."""
    seq = [_key(VK_SHIFT, True), _key(VK_MENU, True), _key(VK_CONTROL), _key(VK_V), _key(VK_V, True),
           _key(VK_CONTROL, True)]
    arr = (_Input * len(seq))(*seq)
    return user32.SendInput(len(seq), arr, ctypes.sizeof(_Input)) == len(seq)


def process_exe(hwnd):
    """Chemin de l'exécutable qui possède la fenêtre, ou ''."""
    if not hwnd:
        return ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def friendly_name(exe_path):
    stem = Path(exe_path).stem if exe_path else ""
    return FRIENDLY.get(stem.lower(), stem[:1].upper() + stem[1:]) if stem else ""


def clipboard_owner():
    """(nom lisible, nom brut de l'exécutable) de l'application qui vient de copier."""
    try:
        exe = process_exe(user32.GetClipboardOwner())
    except Exception:
        return "", ""
    return friendly_name(exe), Path(exe).stem.lower() if exe else ""


def autostart_enabled():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled, command):
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def style_titlebar(hwnd, caption_rgb=(0x14, 0x14, 0x14), text_rgb=(0xEC, 0xEC, 0xEC)):
    """Barre de titre sombre, couleur unie (Windows 11)."""
    try:
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)
        for attr, rgb in ((35, caption_rgb), (34, caption_rgb), (36, text_rgb)):
            c = ctypes.c_int(rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(c), 4)
    except Exception:
        pass

