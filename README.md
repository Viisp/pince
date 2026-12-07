# Pince

Gestionnaire de presse-papiers pour Windows, local et gratuit. Il garde ce que tu copies (texte avec sa mise en forme, images, fichiers), te laisse le retrouver par une recherche et coller n'importe quel élément en une touche, et conserve des textes épinglés (adresse, phrases types).

Tout reste sur ton PC, dans une base de données locale (SQLite). Rien n'est envoyé nulle part.

## Utilisation

| Touche | Effet |
|---|---|
| `Shift + V` (réglable) | Ouvre le panneau depuis n'importe quelle application |
| Taper | Cherche (sans tenir compte des accents ni des majuscules) |
| `↑` `↓` | Choisir un élément |
| `Entrée` | Coller dans l'application où tu étais |
| `Shift + Entrée` | Coller sans mise en forme |
| `Ctrl + P` | Épingler / détacher |
| `Suppr` | Supprimer l'élément (zone de recherche vide) |
| `Ctrl + 1` … `9` | Coller directement l'un des neuf premiers |
| `Échap` | Fermer |

Un clic sur l'icône près de l'horloge ouvre le panneau (il copie, sans coller : un clic sur un élément le copie et affiche « Copié »), un double-clic ouvre la fenêtre complète : aperçu, textes épinglés écrits à la main, réglages. Dans la fenêtre aussi, un clic sur un élément le copie.

Avec `Shift + V`, un V majuscule tapé avec la touche Shift ne s'écrit plus tant que Pince tourne ; avec Verr. Maj il s'écrit normalement, et le panneau ouvert laisse passer la touche pour la recherche. Une autre combinaison se choisit dans les réglages.

## Confidentialité

- Les contenus que les gestionnaires de mots de passe signalent à Windows comme « à ne pas garder » sont ignorés.
- Une liste d'applications ignorées (gestionnaires de mots de passe par défaut) est modifiable.
- Un interrupteur suspend la capture ; un bouton efface l'historique en gardant les épinglés.
- Les images sont enregistrées en PNG dans `%APPDATA%\Pince\images`.

## Installation

Windows 10/11 et Python 3.11 ou plus récent :

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\pythonw main.py
```

`lancer.vbs` démarre l'app sans console. `tools\make_shortcuts.ps1` crée les raccourcis du bureau et du menu Démarrer avec l'identité de l'app (un seul bouton dans la barre des tâches).

### Installateur (sans Python)

`pwsh -File packaging\build.ps1` fabrique `installer\Pince-Setup-1.1.0.exe` (PyInstaller puis Inno Setup). Windows affiche « Windows a protégé votre ordinateur » pour un programme non signé : « Informations complémentaires » puis « Exécuter quand même ».

## Tests

Ils utilisent le vrai presse-papiers et le vrai clavier de Windows, avec une base et une config temporaires :

```powershell
.\.venv\Scripts\python tests\live_clipboard.py   # capture, mots de passe, pause, limites
.\.venv\Scripts\python tests\live_paste.py       # collage de bout en bout
.\.venv\Scripts\python tests\live_hotkey.py      # raccourcis, dont Shift + V
```

## Structure

```
main.py                  point d'entrée
pince/store.py           base SQLite, recherche sans accents
pince/monitor.py         capture du presse-papiers, respect des drapeaux « mot de passe »
pince/hotkey.py          raccourci global (RegisterHotKey, et écoute ciblée pour Shift + lettre)
pince/clipops.py         mettre un élément sur le presse-papiers et le coller (avec garde-fou)
pince/winutil.py         fenêtre active, application d'origine, SendInput, démarrage automatique
pince/ui/                panneau, fenêtre, liste, composants, thème
assets/                  logo (généré sur Higgsfield) et icône
packaging/               PyInstaller + Inno Setup
```
