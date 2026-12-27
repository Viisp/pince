use crate::store::write_safely;
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::Value;
use std::path::{Path, PathBuf};

/// Réglages, gardés à côté de l'app.
#[derive(Serialize, Deserialize, Clone, Debug)]
#[serde(default)]
pub struct Config {
    pub hotkey: String,
    pub quiet_in_games: bool,
    pub max_items: i64,
    pub keep_images: bool,
    pub max_image_mb: usize,
    pub ignore_sensitive: bool,
    #[serde(deserialize_with = "lines")]
    pub excluded_apps: String, // une par ligne
    pub capture_paused: bool,
    pub auto_update: bool,
    pub tray_hint_shown: bool,
    pub settings_tab: i32,
    /// réglages de l'ancienne Pince déjà repris
    pub imported: bool,
    #[serde(skip)]
    path: PathBuf,
}

/// La première version Rust gardait une liste, l'ancienne Pince un texte : on accepte les deux.
fn lines<'de, D: Deserializer<'de>>(d: D) -> Result<String, D::Error> {
    Ok(match Value::deserialize(d)? {
        Value::Array(a) => a.iter().filter_map(Value::as_str).collect::<Vec<_>>().join("\n"),
        Value::String(s) => s,
        _ => Config::default().excluded_apps,
    })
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
            excluded_apps: "keepass\nbitwarden\n1password\nlastpass\ndashlane\nnordpass\nenpass\nkeeper\nroboform\nproton pass".into(),
            capture_paused: false,
            auto_update: false,
            tray_hint_shown: false,
            settings_tab: 0,
            imported: false,
            path: PathBuf::new(),
        }
    }
}

impl Config {
    /// `pince` : dossier de l'ancienne Pince, dont les réglages sont repris une seule fois (lus, jamais modifiés).
    pub fn load(dir: &Path, pince: Option<&Path>) -> Self {
        let path = dir.join("config.json");
        let mut cfg = match std::fs::read_to_string(&path) {
            Ok(s) => serde_json::from_str(&s).unwrap_or_else(|_| {
                std::fs::rename(&path, dir.join("config.bad.json")).ok(); // abîmé : mis de côté, pas écrasé
                Self::default()
            }),
            Err(_) => Self::default(),
        };
        cfg.path = path;
        if !cfg.imported {
            if let Some(old) = pince.and_then(|p| std::fs::read_to_string(p.join("config.json")).ok()) {
                cfg.take_from(&old);
            }
            cfg.imported = true;
            cfg.save();
        }
        cfg
    }

    fn take_from(&mut self, old: &str) {
        let Ok(Value::Object(old)) = serde_json::from_str::<Value>(old) else { return };
        let Ok(Value::Object(mut mine)) = serde_json::to_value(&*self) else { return };
        for key in ["hotkey", "max_items", "keep_images", "max_image_mb", "ignore_sensitive", "excluded_apps",
            "capture_paused", "auto_update", "tray_hint_shown"] {
            if let Some(v) = old.get(key) {
                mine.insert(key.into(), v.clone());
            }
        }
        if let Ok(new) = serde_json::from_value::<Self>(Value::Object(mine)) {
            *self = Self { path: std::mem::take(&mut self.path), ..new };
        }
    }

    pub fn save(&self) {
        write_safely(&self.path, serde_json::to_string_pretty(self).unwrap_or_default().as_bytes()).ok();
    }

    pub fn excludes(&self, exe: &str, name: &str) -> bool {
        let name = name.to_lowercase();
        self.excluded_apps.lines().map(|l| l.trim().to_lowercase()).any(|e| {
            !e.is_empty() && (exe.contains(&e) || name.contains(&e))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reprend_une_fois_les_reglages_de_l_ancienne() {
        let dir = std::env::temp_dir().join(format!("pince-rust-cfg-{}", std::process::id()));
        let old = dir.join("old");
        std::fs::create_dir_all(&old).unwrap();
        std::fs::write(old.join("config.json"), r#"{"max_items": 100, "excluded_apps": "a\nb", "folds": {}}"#).unwrap();
        // fichier écrit par la première version Rust
        std::fs::write(dir.join("config.json"), r#"{"hotkey": "ctrl+alt+z", "max_items": 500, "excluded_apps": ["x"]}"#).unwrap();
        let mut c = Config::load(&dir, Some(&old));
        assert_eq!((c.max_items, c.excluded_apps.as_str(), c.hotkey.as_str()), (100, "a\nb", "ctrl+alt+z"));
        assert!(c.excludes("bitwarden", "") && !c.excludes("zz", "zz"));
        c.max_items = 300;
        c.save();
        assert_eq!(Config::load(&dir, Some(&old)).max_items, 300);
    }
}
