import json
import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)  # True une fois empaquetée avec PyInstaller (sans Python installé)
APP_DIR = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent
ASSETS = APP_DIR / "assets"
DATA_DIR = Path(os.environ.get("PINCE_DATA") or (Path(os.environ.get("APPDATA", str(Path.home()))) / "Pince"))
IMAGES_DIR = DATA_DIR / "images"
DATA_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

# Gestionnaires de mots de passe : ce qu'ils copient n'est jamais gardé
DEFAULT_EXCLUDED = "keepass\nbitwarden\n1password\nlastpass\ndashlane\nnordpass\nenpass\nkeeper\nroboform\nproton pass"

DEFAULTS = {
    "hotkey": "shift+v",         # voulu par Tom : géré par une écoute ciblée (Windows refuse Shift + lettre)
    "max_items": 500,            # éléments gardés (les épinglés ne comptent pas)
    "keep_images": True,
    "max_image_mb": 10,
    "ignore_sensitive": True,    # respecte le drapeau « ne pas garder » des gestionnaires de mots de passe
    "excluded_apps": DEFAULT_EXCLUDED,
    "capture_paused": False,
    "autostart": False,
    "tray_hint_shown": False,
}


class Config:
    def __init__(self, path=None):
        self.path = Path(path) if path else DATA_DIR / "config.json"
        self.data = dict(DEFAULTS)
        try:
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
        except Exception:
            pass

    def __getitem__(self, key):
        return self.data[key]

    def set(self, key, value):
        self.data[key] = value
        self.save()

    def save(self):
        try:
            self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

