# Pince Rust (essai)

Le panneau de Pince refait en Rust avec [Slint](https://slint.dev), pour comparer vitesse et mémoire avec la version actuelle.
Rien ici n'est publié ni installé par la mise à jour de Pince.

- Raccourci : `Ctrl + Alt + Z` (réglable dans `donnees\config.json`), pour ne pas gêner la vraie Pince.
- Données : dossier `donnees` à côté du programme. Au premier lancement, l'historique de Pince y est copié (lu, jamais modifié).
- Pas repris : la grande fenêtre (réglages, aperçu, textes écrits à la main), le démarrage avec Windows, la mise à jour automatique.

`cargo build --release`, puis `python tests_windows\essai.py target\release\pince-rust.exe` (vrai clavier, vrai presse-papiers).
`tests_windows\mesure.py` fait la comparaison.
