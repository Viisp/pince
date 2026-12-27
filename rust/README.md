# Pince (version Rust)

Gestionnaire de presse-papiers pour Windows, réécrit en Rust avec [Slint](https://slint.dev). C'est la version que Tom utilise ;
l'ancienne, en Python, reste à la racine du dépôt.

- Panneau (`Shift + V`, réglable) : chercher, coller, épingler. Le raccourci est sans effet pendant un jeu.
- Grande fenêtre : aperçu, textes écrits à la main, réglages, `Ctrl + K`. Fermée, elle rend sa mémoire.
- Données : dossier `donnees` à côté du programme. Au premier lancement, l'historique et les réglages de l'ancienne Pince y sont
  copiés (lus, jamais modifiés).
- Mise à jour : l'app regarde les versions publiées ici avec l'étiquette `rust-v…`, vérifie leur empreinte et se remplace.

Chaque envoi sur `main` qui touche à ce dossier fabrique, teste sous Windows puis publie une version (`.github/workflows/rust.yml`).

`cargo build --release`, puis `python tests_windows\essai.py target\release\pince-rust.exe` : vrai clavier et vrai presse-papiers,
à ne pas lancer sur un PC en cours d'utilisation. `tests_windows\mesure.py` compare deux programmes.
