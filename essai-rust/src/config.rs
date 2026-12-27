use serde::{Deserialize, Serialize};
use std::path::Path;

/// Réglages de l'essai, dans son propre dossier (jamais ceux de la vraie Pince).
#[derive(Serialize, Deserialize, Clone)]
#[serde(default)]
pub struct Config {
    pub hotkey: String,
    pub quiet_in_games: bool,
    pub max_items: i64,
    pub keep_images: bool,
    pub max_image_mb: usize,
    pub ignore_sensitive: bool,
    pub excluded_apps: Vec<String>,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            hotkey: "shift+v".into(), // choisi par Tom
            quiet_in_games: true,
            max_items: 500,
            keep_images: true,
            max_image_mb: 10,
            ignore_sensitive: true,
            excluded_apps: ["keepass", "bitwarden", "1password", "lastpass", "dashlane", "nordpass", "enpass",
                "keeper", "roboform", "proton pass"].map(String::from).to_vec(),
        }
    }
}

impl Config {
    pub fn load(dir: &Path) -> Self {
        let path = dir.join("config.json");
        match std::fs::read_to_string(&path) {
            Ok(s) => serde_json::from_str(&s).unwrap_or_default(),
            Err(_) => {
                let cfg = Self::default();
                std::fs::write(path, serde_json::to_string_pretty(&cfg).unwrap_or_default()).ok();
                cfg
            }
        }
    }
}
