//! Mise à jour : regarde sur GitHub s'il existe une version plus récente, la télécharge, la vérifie et la met en place.
//! Les versions Rust sont publiées avec l'étiquette « rust-v… », à part de celles de l'ancienne Pince.
use crate::{on_ui, system, Shared};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::time::Duration;

const RELEASES: &str = "https://api.github.com/repos/Viisp/pince/releases?per_page=30";
const TAG: &str = "rust-v";

struct Release {
    version: String,
    url: String,
    size: u64,
    sha256: String,
}

fn numbers(v: &str) -> Vec<u32> {
    v.split('.').map(|n| n.parse().unwrap_or(0)).collect()
}

/// La plus récente des versions publiées, si elle est plus récente que `current` et vérifiable.
fn newest(json: &Value, current: &str) -> Option<Release> {
    json.as_array()?
        .iter()
        .filter(|r| r["draft"] != true)
        .filter_map(|r| {
            let version = r["tag_name"].as_str()?.strip_prefix(TAG)?.to_string();
            let asset = r["assets"].as_array()?.iter().find(|a| a["name"] == "Pince-Rust.exe")?;
            Some(Release {
                version,
                url: asset["browser_download_url"].as_str()?.into(),
                size: asset["size"].as_u64()?,
                sha256: asset["digest"].as_str()?.strip_prefix("sha256:")?.to_lowercase(),
            })
        })
        .max_by_key(|r| numbers(&r.version))
        .filter(|r| numbers(&r.version) > numbers(current))
}

fn agent() -> ureq::Agent {
    let tls = ureq::tls::TlsConfig::builder()
        .provider(ureq::tls::TlsProvider::NativeTls)
        .root_certs(ureq::tls::RootCerts::PlatformVerifier)
        .build();
    ureq::Agent::config_builder()
        .tls_config(tls)
        .user_agent("Viisp-app-updater")
        .timeout_connect(Some(Duration::from_secs(15)))
        .timeout_global(Some(Duration::from_secs(600)))
        .build()
        .into()
}

fn check(source: &str) -> Option<Release> {
    let json: Value = agent().get(source).call().ok()?.body_mut().read_json().ok()?;
    newest(&json, crate::VERSION)
}

/// Télécharge à côté du programme et contrôle la taille et l'empreinte.
fn download(release: &Release, exe: &Path) -> Option<PathBuf> {
    let mut data = Vec::new();
    let mut answer = agent().get(&release.url).call().ok()?;
    answer.body_mut().as_reader().take(release.size + 1).read_to_end(&mut data).ok()?;
    let sha: String = Sha256::digest(&data).iter().map(|b| format!("{b:02x}")).collect();
    if data.len() as u64 != release.size || sha != release.sha256 {
        return None;
    }
    let new = exe.with_extension("new");
    std::fs::write(&new, data).ok()?;
    Some(new)
}

/// Windows interdit d'effacer un programme ouvert, mais permet de le renommer.
fn swap(exe: &Path, new: &Path) -> bool {
    let old = exe.with_extension("old");
    std::fs::remove_file(&old).ok();
    if std::fs::rename(exe, &old).is_err() {
        return false;
    }
    if std::fs::rename(new, exe).is_err() {
        std::fs::rename(&old, exe).ok();
        return false;
    }
    true
}

/// Panneau ou fenêtre ouverts, ou jeu en cours : on n'installe pas maintenant.
fn busy() -> bool {
    let (tx, rx) = mpsc::channel();
    on_ui(move |app| {
        tx.send(app.panel.visible.get() || app.window.borrow().is_some()).ok();
    });
    rx.recv_timeout(Duration::from_secs(5)).unwrap_or(true) || system::in_game()
}

pub fn start(shared: &'static Shared, test_source: Option<String>) {
    let Ok(exe) = std::env::current_exe() else { return };
    std::thread::spawn(move || {
        let wait = |secs| std::thread::sleep(Duration::from_secs(secs));
        let test = test_source.is_some();
        let source = test_source.unwrap_or_else(|| RELEASES.into());
        wait(if test { 1 } else { 8 }); // laisse l'app démarrer tranquillement
        for ext in ["old", "new"] {
            std::fs::remove_file(exe.with_extension(ext)).ok();
        }
        let mut declined = String::new();
        loop {
            if let Some(release) = check(&source).filter(|r| r.version != declined) {
                while busy() {
                    wait(if test { 1 } else { 60 });
                }
                let auto = shared.config().auto_update;
                if !auto && !system::ask(&format!(
                    "Une nouvelle version de Pince est disponible ({}).\n\nMettre à jour ? Pince se ferme puis se rouvre toute seule.",
                    release.version))
                {
                    declined = release.version;
                } else if let Some(new) = download(&release, &exe) {
                    while busy() {
                        wait(if test { 1 } else { 60 });
                    }
                    if swap(&exe, &new) {
                        std::process::Command::new(&exe).args(["--hidden", "--after-update"]).spawn().ok();
                        slint::invoke_from_event_loop(|| {
                            slint::quit_event_loop().ok();
                        })
                        .ok();
                        return;
                    }
                } else if !auto {
                    system::balloon("Pince", "La mise à jour n'a pas pu être téléchargée. Elle sera reproposée plus tard.");
                }
            }
            wait(6 * 3600);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn choix_de_la_version() {
        let r = |tag: &str, digest: &str| serde_json::json!({"tag_name": tag, "draft": false, "assets": [
            {"name": "Pince-Rust.exe", "browser_download_url": tag, "size": 3, "digest": digest}]});
        let list = serde_json::json!([r("v9.9.9", "sha256:aa"), r("rust-v2.0.9", "sha256:AA"), r("rust-v2.0.10", "sha256:bb"),
            r("rust-v2.0.11", "")]);
        let found = newest(&list, "2.0.9").unwrap();
        assert_eq!((found.version.as_str(), found.sha256.as_str()), ("2.0.10", "bb"));
        assert!(newest(&list, "2.0.10").is_none());
        assert!(newest(&serde_json::json!({"message": "limite"}), "1.0.0").is_none());
    }
}
