"""Point d'entrée : assemble la capture, le raccourci, le panneau, la fenêtre et l'icône de la zone de notification."""
import ctypes
import sys

from PySide6.QtGui import QAction, QFont, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import autoupdate, winutil
from .app_shell import single_instance
from .config import ASSETS, DATA_DIR, Config
from .hotkey import GlobalHotkey, HotkeyCapture, hotkey_text
from .monitor import ClipboardMonitor
from .store import Store
from .ui.popup import Popup
from .ui.theme import QSS
from .ui.window import MainWindow
from .version import VERSION

APP_ID = "Viisp.Pince"
SERVER_NAME = "Pince-single-instance"


def run():
    # identité propre dans la barre des tâches : sans elle, Windows affiche l'icône de pythonw.exe
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName("Pince")
    app.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    font = QFont("Segoe UI Variable Text")
    font.setPixelSize(13)
    app.setFont(font)
    app.setStyleSheet(QSS)

    holder = {}
    server = single_instance(SERVER_NAME, on_second_launch=lambda: holder["show"]())  # avant de créer le reste

    cfg = Config()
    store = Store(DATA_DIR / "pince.db")
    monitor = ClipboardMonitor(store, cfg)
    hotkey = GlobalHotkey()
    capture = HotkeyCapture(hotkey)
    popup = Popup(store)
    win = MainWindow(store, cfg, hotkey, capture)

    def show_window():
        if win.isMinimized():
            win.showNormal()
        win.show()
        win.raise_()
        win.activateWindow()

    holder["show"] = show_window

    def open_popup(near_cursor=False, from_tray=False):
        # la fenêtre active AVANT d'ouvrir le panneau : c'est là que le choix sera collé
        hwnd = 0 if from_tray else winutil.foreground_window()
        popup.show_popup(hwnd, near_cursor=near_cursor)

    hotkey.triggered.connect(lambda: popup.hide() if popup.isVisible() else open_popup())
    if not hotkey.set(cfg["hotkey"]) and not hotkey.set("alt+shift+v"):
        hotkey.set("ctrl+alt+v")  # la combinaison choisie est prise par une autre application
    popup.visibility_changed.connect(hotkey.set_suspended)  # panneau ouvert : Shift + V écrit un V dans la recherche
    popup.open_window.connect(show_window)

    def refresh_all():
        win.refresh()

    popup.changed.connect(refresh_all)
    monitor.captured.connect(lambda _id: win.refresh())

    # zone de notification : un clic ouvre le panneau, un double-clic la fenêtre
    tray = QSystemTrayIcon(QIcon(str(ASSETS / "icon.ico")), app)
    tray.setToolTip("Pince")
    menu = QMenu()
    open_act = QAction("Ouvrir Pince", menu)
    pause_act = QAction("Suspendre la capture", menu)
    pause_act.setCheckable(True)
    pause_act.setChecked(cfg["capture_paused"])
    quit_act = QAction("Quitter", menu)

    def quit_app():
        win.quitting = True
        hotkey.clear()
        tray.hide()
        app.quit()

    def toggle_pause(on):
        cfg.set("capture_paused", on)
        win.refresh()

    open_act.triggered.connect(show_window)
    pause_act.toggled.connect(toggle_pause)
    quit_act.triggered.connect(quit_app)
    menu.addAction(open_act)
    menu.addAction(pause_act)
    menu.addSeparator()
    menu.addAction(quit_act)
    tray.setContextMenu(menu)
    menu.aboutToShow.connect(lambda: pause_act.setChecked(cfg["capture_paused"]))

    def on_tray(reason):
        if reason == QSystemTrayIcon.Trigger:
            open_popup(near_cursor=True, from_tray=True)
        elif reason == QSystemTrayIcon.DoubleClick:
            popup.hide()
            show_window()

    tray.activated.connect(on_tray)
    tray.show()

    # raccourci choisi pris par une autre application : on le dit au lieu de changer de touche en silence
    if hotkey.combo != cfg["hotkey"]:
        wanted = hotkey_text(cfg["hotkey"])
        msg = (f"{wanted} est déjà pris par une autre application. Pince utilise {hotkey_text(hotkey.combo)} à la place."
               if hotkey.combo else f"{wanted} est déjà pris par une autre application. Choisis un autre raccourci dans Pince.")
        tray.showMessage("Raccourci de Pince", msg, QSystemTrayIcon.Warning, 8000)

    def on_hidden_to_tray():
        if not cfg["tray_hint_shown"]:
            cfg.set("tray_hint_shown", True)
            tray.showMessage("Pince reste active", "Le presse-papiers continue d'être gardé. "
                             f"Raccourci : {cfg['hotkey'].replace('+', ' + ')}. Clique sur l'icône pour l'ouvrir.",
                             QSystemTrayIcon.Information, 6000)

    win.hidden_to_tray.connect(on_hidden_to_tray)

    # mise à jour de Pince : jamais pendant que le panneau est ouvert
    upd = autoupdate.Updater(
        "Pince", "pince", VERSION, auto=lambda: cfg["auto_update"], quit_app=quit_app, data_dir=DATA_DIR,
        busy=popup.isVisible, relaunch_args=lambda: "" if win.isVisible() else "--hidden",
        parent_window=lambda: win if win.isVisible() else None)
    upd.start()

    if "--hidden" not in sys.argv:
        show_window()
    code = app.exec()
    server.close()
    store.close()
    sys.exit(code)

