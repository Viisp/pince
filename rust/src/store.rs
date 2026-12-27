//! Historique : même base SQLite et mêmes règles que pince/store.py.
use rusqlite::{params, Connection, OpenFlags, OptionalExtension, Row};
use sha1::{Digest, Sha1};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};
use unicode_normalization::{char::is_combining_mark, UnicodeNormalization};

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '', html TEXT NOT NULL DEFAULT '', image_path TEXT NOT NULL DEFAULT '',
    files TEXT NOT NULL DEFAULT '[]', title TEXT NOT NULL DEFAULT '', info TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '', search TEXT NOT NULL DEFAULT '', digest TEXT NOT NULL UNIQUE,
    created REAL NOT NULL, used REAL NOT NULL, pinned INTEGER NOT NULL DEFAULT 0, pin_order REAL);
CREATE INDEX IF NOT EXISTS idx_items_used ON items (used DESC);
CREATE INDEX IF NOT EXISTS idx_items_pinned ON items (pinned, pin_order);";

pub const FILTERS: [&str; 4] = [
    "",
    "pinned = 1",
    "kind = 'image'",
    "kind = 'text' AND (text LIKE 'http://%' OR text LIKE 'https://%' OR text LIKE 'www.%') \
     AND instr(trim(text), char(10)) = 0",
];

/// Une ligne de la liste. Le texte complet reste dans la base : il n'est lu qu'au moment de coller.
#[derive(Clone, Debug)]
pub struct Item {
    pub id: i64,
    pub kind: String,
    pub head: String,
    pub chars: i64,
    pub image_path: String,
    pub files: Vec<String>,
    pub title: String,
    pub info: String,
    pub source: String,
    pub used: f64,
    pub pinned: bool,
}

/// Ce qu'on met sur le presse-papiers.
#[derive(Clone, Debug, PartialEq)]
pub enum Content {
    Text { text: String, html: String },
    Files(Vec<String>),
    Image(PathBuf),
}

pub fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64())
}

/// Minuscules sans accents : « Éléphant » et « elephant » se trouvent mutuellement.
pub fn normalize(s: &str) -> String {
    s.to_lowercase().nfkd().filter(|c| !is_combining_mark(*c)).collect()
}

pub fn digest_of(parts: &[&[u8]]) -> String {
    let mut h = Sha1::new();
    for p in parts {
        h.update(p);
        h.update([0]);
    }
    h.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

pub struct Store {
    db: Connection,
    images: PathBuf,
}

impl Store {
    pub fn open(dir: &Path) -> rusqlite::Result<Self> {
        let images = dir.join("images");
        std::fs::create_dir_all(&images).ok();
        let db = Connection::open(dir.join("pince.db"))?;
        db.execute_batch(SCHEMA)?;
        Ok(Self { db, images })
    }

    /// Premier lancement : reprend une copie de l'historique de la vraie Pince, ouverte en lecture seule.
    /// Les images sont copiées aussi, pour que l'essai ne touche jamais aux siennes.
    pub fn import_from(pince: &Path, dir: &Path) -> rusqlite::Result<()> {
        let target = dir.join("pince.db");
        let source = pince.join("pince.db");
        if target.exists() || !source.exists() {
            return Ok(());
        }
        std::fs::create_dir_all(dir.join("images")).ok();
        let partial = dir.join("import.tmp");
        std::fs::remove_file(&partial).ok();
        let src = Connection::open_with_flags(source, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        src.busy_timeout(std::time::Duration::from_secs(5))?;
        src.execute("VACUUM INTO ?1", [partial.to_string_lossy()])?;
        let db = Connection::open(&partial)?;
        let rows: Vec<(i64, String)> = db
            .prepare("SELECT id, image_path FROM items WHERE kind = 'image'")?
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<Result<_, _>>()?;
        for (id, path) in rows {
            let from = PathBuf::from(&path);
            let to = dir.join("images").join(from.file_name().unwrap_or_default());
            if std::fs::copy(&from, &to).is_ok() {
                db.execute("UPDATE items SET image_path = ?1 WHERE id = ?2", params![to.to_string_lossy(), id])?;
            } else {
                db.execute("DELETE FROM items WHERE id = ?1", [id])?;
            }
        }
        drop(db);
        std::fs::rename(partial, target).ok();
        Ok(())
    }

    pub fn images_dir(&self) -> &Path {
        &self.images
    }

    fn item(r: &Row) -> rusqlite::Result<Item> {
        Ok(Item {
            id: r.get(0)?,
            kind: r.get(1)?,
            head: r.get(2)?,
            chars: r.get(3)?,
            image_path: r.get(4)?,
            files: serde_json::from_str(&r.get::<_, String>(5)?).unwrap_or_default(),
            title: r.get(6)?,
            info: r.get(7)?,
            source: r.get(8)?,
            used: r.get(9)?,
            pinned: r.get(10)?,
        })
    }

    /// Récents d'abord, épinglés en tête. Tous les mots de la recherche doivent apparaître.
    pub fn search(&self, query: &str, filter: usize, limit: i64) -> rusqlite::Result<Vec<Item>> {
        let mut wheres: Vec<String> = Vec::new();
        if let Some(f) = FILTERS.get(filter).filter(|f| !f.is_empty()) {
            wheres.push((*f).into());
        }
        let mut args: Vec<String> = Vec::new();
        for token in normalize(query).split_whitespace() {
            wheres.push("search LIKE ? ESCAPE '\\'".into());
            args.push(format!("%{}%", token.replace('\\', "\\\\").replace('%', "\\%").replace('_', "\\_")));
        }
        let cond = if wheres.is_empty() { String::new() } else { format!(" WHERE {}", wheres.join(" AND ")) };
        let sql = format!(
            "SELECT id, kind, substr(ltrim(text, ' ' || char(9,10,13)), 1, 400), length(text), image_path, files, \
             title, info, source, used, pinned FROM items{cond} \
             ORDER BY pinned DESC, CASE WHEN pinned = 1 THEN pin_order END ASC, used DESC LIMIT {limit}"
        );
        let mut st = self.db.prepare_cached(&sql)?;
        let rows = st.query_map(rusqlite::params_from_iter(args), Self::item)?;
        rows.collect()
    }

    pub fn content(&self, id: i64) -> rusqlite::Result<Option<Content>> {
        self.db
            .query_row("SELECT kind, text, html, image_path, files FROM items WHERE id = ?1", [id], |r| {
                Ok(match r.get::<_, String>(0)?.as_str() {
                    "image" => Content::Image(r.get::<_, String>(3)?.into()),
                    "files" => Content::Files(serde_json::from_str(&r.get::<_, String>(4)?).unwrap_or_default()),
                    _ => Content::Text { text: r.get(1)?, html: r.get(2)? },
                })
            })
            .optional()
    }

    /// Ajoute un élément, ou le remonte en tête s'il existe déjà.
    pub fn add(&self, content: &Content, source: &str, info: &str, digest: Option<String>) -> rusqlite::Result<()> {
        let (kind, text, html, image, files) = match content {
            Content::Text { text, html } => ("text", text.as_str(), html.as_str(), String::new(), &[][..]),
            Content::Files(f) => ("files", "", "", String::new(), &f[..]),
            Content::Image(p) => ("image", "", "", p.to_string_lossy().into_owned(), &[][..]),
        };
        let files_json = serde_json::to_string(files).unwrap_or_else(|_| "[]".into());
        let digest = digest.unwrap_or_else(|| {
            digest_of(&[kind.as_bytes(), text.as_bytes(), image.as_bytes(), files_json.as_bytes()])
        });
        let t = now();
        let changed = self.db.execute(
            "UPDATE items SET used = ?1, source = CASE WHEN ?2 != '' THEN ?2 ELSE source END WHERE digest = ?3",
            params![t, source, digest],
        )?;
        if changed == 0 {
            let names: Vec<_> = files.iter().map(|f| file_name(f)).collect();
            let search = normalize(&format!("{text} {} {source} {info}", names.join(" ")));
            self.db.execute(
                "INSERT INTO items (kind, text, html, image_path, files, info, source, search, digest, created, used) \
                 VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?10)",
                params![kind, text, html, image, files_json, info, source, search, digest, t],
            )?;
        }
        Ok(())
    }

    /// Texte épinglé écrit à la main.
    pub fn add_snippet(&self, title: &str, text: &str) -> rusqlite::Result<i64> {
        let t = now();
        let id = digest_of(&[title.as_bytes(), text.as_bytes(), t.to_string().as_bytes()]);
        self.db.execute(
            "INSERT INTO items (kind, text, title, source, search, digest, created, used, pinned, pin_order) \
             VALUES ('text', ?1, ?2, 'Écrit à la main', ?3, ?4, ?5, ?5, 1, ?5)",
            params![text, title, normalize(&format!("{title} {text}")), format!("snippet:{id}"), t],
        )?;
        Ok(self.db.last_insert_rowid())
    }

    pub fn update_text(&self, id: i64, title: &str, text: &str) -> rusqlite::Result<()> {
        self.db.execute(
            "UPDATE items SET title = ?1, text = ?2, html = '', search = ?3 WHERE id = ?4",
            params![title, text, normalize(&format!("{title} {text}")), id],
        )?;
        Ok(())
    }

    /// (nombre d'éléments, dont épinglés)
    pub fn counts(&self) -> rusqlite::Result<(i64, i64)> {
        self.db.query_row("SELECT COUNT(*), COALESCE(SUM(pinned), 0) FROM items", [], |r| Ok((r.get(0)?, r.get(1)?)))
    }

    pub fn toggle_pin(&self, id: i64) -> rusqlite::Result<()> {
        self.db.execute(
            "UPDATE items SET pin_order = CASE WHEN pinned = 1 THEN NULL ELSE ?1 END, pinned = 1 - pinned WHERE id = ?2",
            params![now(), id],
        )?;
        Ok(())
    }

    pub fn touch(&self, id: i64) -> rusqlite::Result<()> {
        self.db.execute("UPDATE items SET used = ?1 WHERE id = ?2", params![now(), id])?;
        Ok(())
    }

    pub fn delete(&self, id: i64) -> rusqlite::Result<()> {
        let path: Option<String> =
            self.db.query_row("SELECT image_path FROM items WHERE id = ?1", [id], |r| r.get(0)).optional()?;
        self.db.execute("DELETE FROM items WHERE id = ?1", [id])?;
        self.remove_image(&path.unwrap_or_default());
        Ok(())
    }

    /// Garde les `max` éléments non épinglés les plus récents.
    pub fn trim(&self, max: i64) -> rusqlite::Result<()> {
        let old: Vec<i64> = self
            .db
            .prepare_cached("SELECT id FROM items WHERE pinned = 0 ORDER BY used DESC LIMIT -1 OFFSET ?1")?
            .query_map([max], |r| r.get(0))?
            .collect::<Result<_, _>>()?;
        old.into_iter().try_for_each(|id| self.delete(id))
    }

    /// N'efface que les images du dossier de l'essai.
    fn remove_image(&self, path: &str) {
        let path = Path::new(path);
        if path.parent() == Some(&self.images) {
            std::fs::remove_file(path).ok();
            std::fs::remove_file(thumb_path(path)).ok();
        }
    }
}

/// Écrit à côté puis remplace : une coupure en pleine écriture laisse l'ancien fichier intact.
pub fn write_safely(path: &Path, data: &[u8]) -> std::io::Result<()> {
    let tmp = path.with_extension("tmp");
    std::fs::write(&tmp, data)?;
    std::fs::rename(tmp, path)
}

pub fn thumb_path(image: &Path) -> PathBuf {
    image.with_extension("mini")
}

/// Dernier morceau d'un chemin Windows.
pub fn file_name(path: &str) -> &str {
    path.trim_end_matches(['\\', '/']).rsplit(['\\', '/']).next().unwrap_or(path)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pince-rust-{name}-{}", std::process::id()));
        std::fs::remove_dir_all(&d).ok();
        std::fs::create_dir_all(&d).unwrap();
        d
    }
    fn text(s: &str) -> Content {
        Content::Text { text: s.into(), html: String::new() }
    }

    #[test]
    fn recherche_sans_accents_et_doublons() {
        let s = Store::open(&temp("search")).unwrap();
        s.add(&text("Un Éléphant 100%"), "Chrome", "", None).unwrap();
        s.add(&text("https://exemple.fr"), "", "", None).unwrap();
        s.add(&text("Un Éléphant 100%"), "", "", None).unwrap();
        assert_eq!(s.search("", 0, 400).unwrap().len(), 2);
        let found = s.search("elephant UN 100%", 0, 400).unwrap();
        assert_eq!((found.len(), found[0].source.as_str()), (1, "Chrome"));
        assert_eq!(s.search("%x", 0, 400).unwrap().len(), 0);
        assert_eq!(s.search("", 3, 400).unwrap().len(), 1);
    }

    #[test]
    fn epingles_en_tete_et_gardes() {
        let s = Store::open(&temp("pin")).unwrap();
        for t in ["a", "b", "c"] {
            s.add(&text(t), "", "", None).unwrap();
        }
        let a = s.search("a", 0, 1).unwrap()[0].id;
        s.toggle_pin(a).unwrap();
        s.trim(1).unwrap();
        let all: Vec<_> = s.search("", 0, 9).unwrap().into_iter().map(|i| i.head).collect();
        assert_eq!(all, ["a", "c"]);
    }

    #[test]
    fn textes_ecrits_a_la_main() {
        let s = Store::open(&temp("snip")).unwrap();
        s.add(&text("x"), "", "", None).unwrap();
        let id = s.add_snippet("Adresse", "12 rue").unwrap();
        s.add_snippet("Adresse", "12 rue").unwrap();
        s.update_text(id, "Maison", "3 rue Été").unwrap();
        assert_eq!(s.counts().unwrap(), (3, 2));
        assert_eq!(s.search("maison ete", 1, 9).unwrap()[0].id, id);
        s.trim(0).unwrap();
        assert_eq!(s.counts().unwrap(), (2, 2));
    }

    #[test]
    fn import_ne_touche_pas_a_l_original() {
        let (old, new) = (temp("old"), temp("new"));
        {
            let s = Store::open(&old).unwrap();
            let img = old.join("images").join("x.png");
            std::fs::write(&img, b"png").unwrap();
            s.add(&Content::Image(img), "", "1 × 1", None).unwrap();
            s.add(&text("bonjour"), "", "", None).unwrap();
        }
        let before = std::fs::read(old.join("pince.db")).unwrap();
        Store::import_from(&old, &new).unwrap();
        let s = Store::open(&new).unwrap();
        let items = s.search("", 0, 9).unwrap();
        assert_eq!(items.len(), 2);
        items.iter().for_each(|i| s.delete(i.id).unwrap());
        assert!(!new.join("images").join("x.png").exists());
        assert!(old.join("images").join("x.png").exists());
        assert_eq!(before, std::fs::read(old.join("pince.db")).unwrap());
    }

    #[test]
    fn meme_empreinte_que_la_version_python() {
        // python : digest_of("text", "abc", "", "[]")
        assert_eq!(digest_of(&[b"text", b"abc", b"", b"[]"]), "e66ee7259dfcb21156ddfb878be4b80c9f6d99b6");
    }
}
