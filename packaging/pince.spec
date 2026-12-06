# PyInstaller : programme autonome (sans Python installé).
# Lancer depuis la racine du projet :  .venv\Scripts\pyinstaller packaging\pince.spec --noconfirm
from pathlib import Path

ROOT = Path(SPECPATH).parent

datas = [(str(ROOT / "assets" / "icon.ico"), "assets"), (str(ROOT / "assets" / "logo.png"), "assets")]
hidden = ["PySide6.QtSvg", "PySide6.QtNetwork", "keyboard"]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "numpy", "PIL", "pytest", "IPython"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Pince",
    console=False,
    icon=str(ROOT / "assets" / "icon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="Pince", upx=False)
