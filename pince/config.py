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
    "folds": {},
    "tabs": {},                 # onglet ouvert de chaque page de réglages                # sections des réglages ouvertes / fermées
    "hotkey": "shift+z",         # choisi par Tom
    "max_items": 500,            # éléments gardés (les épinglés ne comptent pas)
    "keep_images": True,
    "max_image_mb": 10,
    "ignore_sensitive": True,    # respecte le drapeau « ne pas garder » des gestionnaires de mots de passe
    "excluded_apps": DEFAULT_EXCLUDED,
    "capture_paused": False,
    "autostart": False,
    "tray_hint_shown": False,
    "hotkey_reset": 0,           # 1 : raccourci remis une fois à Shift + Z (déc. 2026, captures en « MAJ » abîmées)
    "auto_update": False,        # mise à jour de Pince : False = demander « Mettre à jour ? », True = toute seule
}


class Config:
    def __init__(self, path=None):
        self.path = Path(path) if path else DATA_DIR / "config.json"
        self.data = dict(DEFAULTS)
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except OSError:
            saved = {}
        except ValueError:                    # fichier abîmé : mis de côté plutôt qu'écrasé en silence
            saved = {}
            try:
                os.replace(self.path, self.path.with_suffix(".bad.json"))
            except OSError:
                pass
        if isinstance(saved, dict):
            self.data.update(saved)

    def __getitem__(self, key):
        return self.data[key]

    def set(self, key, value):
        self.data[key] = value
        self.save(key)

    def save(self, key=None):
        """Écrit le réglage `key` sans écraser les autres : on relit d'abord le fichier, car une autre copie
        de Pince (ancienne version encore ouverte pendant une mise à jour, test...) a pu le changer entre-temps.
        Sans ça, cocher n'importe quel interrupteur remettait un raccourci choisi ailleurs à son ancienne valeur."""
        data = dict(self.data)
        if key is not None:
            try:
                on_disk = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(on_disk, dict):
                    data = {**self.data, **on_disk, key: self.data[key]}
                    self.data.update(data)
            except (OSError, ValueError):
                pass
        # fichier à côté puis remplacement : une coupure en pleine écriture laisse l'ancien fichier intact
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

