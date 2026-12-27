//! La grande fenêtre. Elle est créée à l'ouverture et détruite à la fermeture.
use crate::rows::{meta_of, picture, title_of, Items};
use crate::store::{normalize, Content};
use crate::{clipboard, hotkey, hwnd_of, on_ui, system, Found, MainWindow, Shared, LIMIT};
use slint::{CloseRequestResponse, ComponentHandle, ModelRc, SharedString, Timer, TimerMode, VecModel};
use std::rc::Rc;
use std::sync::atomic::Ordering::Relaxed;
use std::time::Duration;

const SIZES: [i64; 5] = [100, 300, 500, 1000, 2000];
const PURGE: &str = "Effacer l'historique";
/// Aperçu : au-delà, l'affichage d'un texte énorme bloquerait la fenêtre.
const PREVIEW_CHARS: usize = 20_000;

/// Ce que Ctrl + K peut trouver : (nom, page, partie, ligne, mots en plus).
const PLACES: [(&str, i32, i32, i32, &str); 12] = [
    ("Presse-papiers", 0, -1, -1, "historique"),
    ("Réglages", 1, -1, -1, ""),
    ("Raccourci", 1, 0, 0, "touche clavier panneau"),
    ("Couper le raccourci pendant un jeu", 1, 0, 1, "plein écran jouer"),
    ("Suspendre la capture", 1, 1, 0, "pause"),
    ("Ignorer les mots de passe", 1, 1, 1, "gestionnaire"),
    ("Applications ignorées", 1, 1, 2, "liste"),
    ("Garder les images", 1, 1, 3, "png"),
    ("Taille de l'historique", 1, 1, 4, "nombre éléments"),
    ("Effacer l'historique", 1, 1, 5, "supprimer vider"),
    ("Lancer au démarrage de Windows", 1, 2, 0, "ouvrir"),
    ("Mettre à jour automatiquement", 1, 2, 1, "version mise"),
];
const TABS: [&str; 3] = ["Raccourci", "Historique", "Windows"];

pub struct Window {
    pub ui: MainWindow,
    items: Rc<Items>,
    shared: &'static Shared,
    copied: Timer,
    confirm: Timer,
    capture: Timer,
}

impl Window {
    pub fn open(shared: &'static Shared) -> Result<Rc<Self>, slint::PlatformError> {
        let items = Rc::new(Items::default());
        let me = Rc::new(Self {
            ui: MainWindow::new()?,
            items: items.clone(),
            shared,
            copied: Timer::default(),
            confirm: Timer::default(),
            capture: Timer::default(),
        });
        let ui = &me.ui;
        ui.set_rows(items.into());
        ui.set_version(crate::VERSION.into());
        ui.set_purge_text(PURGE.into());
        ui.set_excluded(shared.config().excluded_apps.as_str().into());
        ui.set_tab(shared.config().settings_tab.clamp(0, 2));

        // références faibles : la fenêtre doit pouvoir disparaître une fois fermée
        macro_rules! on {
            ($set:ident, |$me:ident $(, $arg:ident)*| $body:expr) => {
                let weak = Rc::downgrade(&me);
                ui.$set(move |$($arg),*| {
                    if let Some($me) = weak.upgrade() {
                        $body
                    }
                });
            };
        }
        on!(on_reload, |w| w.reload(true));
        on!(on_select, |w, _i| w.show_preview());
        on!(on_copy, |w, i, reorder| w.copy(i, reorder));
        on!(on_toggle_pin, |w| w.toggle_pin());
        on!(on_delete, |w| w.delete());
        on!(on_edit, |w| w.edit());
        on!(on_save_text, |w, id, title, text| w.save_text(id, &title, &text));
        on!(on_set_option, |w, name, v| w.set_option(&name, v));
        on!(on_set_excluded, |w, text| {
            w.ui.set_excluded(text.clone());
            w.shared.change(|c| c.excluded_apps = text.to_string());
        });
        on!(on_set_size, |w, i| {
            let n = SIZES[i.clamp(0, 4) as usize];
            w.shared.change(|c| c.max_items = n);
            w.shared.store().trim(n).ok();
            w.refresh();
        });
        on!(on_change_hotkey, |w| w.change_hotkey());
        on!(on_purge, |w| w.purge());
        on!(on_find, |w, text| w.find(&text));
        ui.window().on_close_requested(|| {
            hotkey::cancel_capture();
            // la fenêtre est détruite au tour suivant, pas pendant son propre évènement
            on_ui(|app| {
                let Some(w) = app.window.take() else { return };
                let tab = w.ui.get_tab();
                w.shared.change(|c| c.settings_tab = tab);
                w.ui.hide().ok();
                if !w.shared.config().tray_hint_shown {
                    w.shared.change(|c| c.tray_hint_shown = true);
                    let keys = hotkey::labels(&w.shared.config().hotkey).join(" + ");
                    system::balloon("Pince reste active",
                        &format!("Le presse-papiers continue d'être gardé. Raccourci : {keys}. Clique sur l'icône pour l'ouvrir."));
                }
            });
            CloseRequestResponse::KeepWindowShown
        });
        me.refresh();
        me.ui.show()?;
        me.ui.invoke_focus_search();
        crate::when_ready(&me, |w| w.ui.window(), |w| {
            w.place();
            w.front();
        });
        Ok(me)
    }

    /// Au centre de l'écran, sans dépasser s'il est petit.
    fn place(&self) {
        let window = self.ui.window();
        let area = system::work_area();
        let (aw, ah) = ((area.right - area.left) as f32, (area.bottom - area.top) as f32);
        let scale = window.scale_factor();
        let title = 34.0 * scale;
        let (w, h) = ((1040.0 * scale).min(aw - 16.0), (700.0 * scale).min(ah - title - 8.0));
        window.set_size(slint::PhysicalSize::new(w as u32, h as u32));
        let (x, y) = (area.left + ((aw - w) / 2.0) as i32, area.top + ((ah - h - title) / 2.0) as i32);
        window.set_position(slint::PhysicalPosition::new(x, y));
    }

    pub fn front(&self) {
        self.ui.window().set_minimized(false);
        let hwnd = hwnd_of(self.ui.window());
        system::style_titlebar(hwnd);
        system::bring_to_front(hwnd);
    }

    /// Relit l'historique et les réglages (nouvelle copie, changement fait depuis le panneau…).
    pub fn refresh(&self) {
        self.reload(false);
        self.sync();
    }

    fn sync(&self) {
        let cfg = self.shared.config().clone();
        let keys: Vec<SharedString> = hotkey::labels(&cfg.hotkey).into_iter().map(Into::into).collect();
        self.ui.set_keys(ModelRc::new(VecModel::from(keys)));
        self.ui.set_paused(cfg.capture_paused);
        self.ui.set_ignore_sensitive(cfg.ignore_sensitive);
        self.ui.set_keep_images(cfg.keep_images);
        self.ui.set_quiet_in_games(cfg.quiet_in_games);
        self.ui.set_auto_update(cfg.auto_update);
        self.ui.set_autostart(system::autostart());
        self.ui.set_size_index(SIZES.iter().position(|&n| n == cfg.max_items).map_or(-1, |i| i as i32));
    }

    /// `top` : nouvelle recherche, on repart de la première ligne. Sinon on garde l'élément choisi.
    fn reload(&self, top: bool) {
        let keep = if top { None } else { self.items.get(self.ui.get_current()).map(|i| i.id) };
        let store = self.shared.store();
        let found = store.search(&self.ui.get_query(), self.ui.get_filter() as usize, LIMIT).unwrap_or_default();
        let (total, pinned) = store.counts().unwrap_or_default();
        drop(store);
        self.ui.set_count(found.len() as i32);
        self.items.set(found);
        self.ui.set_current(keep.and_then(|id| self.items.position(id)).unwrap_or(0) as i32);
        let s = if total > 1 { "s" } else { "" };
        self.ui.set_totals(format!("{total} élément{s} · {pinned} épinglé(s)").into());
        self.show_preview();
    }

    fn show_preview(&self) {
        let ui = &self.ui;
        let item = self.items.get(ui.get_current());
        ui.set_preview_title(item.as_ref().map(title_of).unwrap_or_default().into());
        ui.set_preview_meta(item.as_ref().map(meta_of).unwrap_or_default().into());
        ui.set_pinned(item.as_ref().is_some_and(|i| i.pinned));
        ui.set_editable(item.as_ref().is_some_and(|i| i.pinned && i.kind == "text"));
        let content = item.and_then(|i| self.shared.store().content(i.id).ok().flatten());
        let mut image = None;
        let text = match content {
            Some(Content::Image(path)) => {
                image = picture(&path);
                if image.is_none() { "Image introuvable".into() } else { String::new() }
            }
            Some(Content::Files(files)) => files.join("\n"),
            Some(Content::Text { text, .. }) => match text.char_indices().nth(PREVIEW_CHARS) {
                Some((end, _)) => format!("{}…\n\n(suite non affichée, mais copiée en entier)", &text[..end]),
                None => text,
            },
            None => String::new(),
        };
        ui.set_preview_is_image(image.is_some());
        ui.set_preview_image(image.unwrap_or_default());
        ui.set_preview_text(text.into());
        ui.invoke_preview_top();
    }

    /// `reorder` faux : la ligne cliquée ne remonte pas sous la souris.
    fn copy(self: &Rc<Self>, row: i32, reorder: bool) {
        let Some(item) = self.items.get(row) else { return };
        let content = self.shared.store().content(item.id).ok().flatten();
        if !content.is_some_and(|c| clipboard::write(hwnd_of(self.ui.window()), &c, false)) {
            return;
        }
        self.shared.store().touch(item.id).ok();
        self.ui.set_just_copied(true);
        let weak = Rc::downgrade(self);
        self.copied.start(TimerMode::SingleShot, Duration::from_millis(1200), move || {
            if let Some(w) = weak.upgrade() {
                w.ui.set_just_copied(false);
            }
        });
        if reorder {
            self.reload(false);
        }
    }

    fn toggle_pin(&self) {
        if let Some(item) = self.items.get(self.ui.get_current()) {
            self.shared.store().toggle_pin(item.id).ok();
            self.reload(false);
        }
    }

    fn delete(&self) {
        let row = self.ui.get_current();
        if let Some(item) = self.items.get(row) {
            self.shared.store().delete(item.id).ok();
            self.reload(false);
            self.ui.set_current(row.min(self.ui.get_count() - 1).max(0));
            self.show_preview();
        }
    }

    fn edit(&self) {
        let Some(item) = self.items.get(self.ui.get_current()) else { return };
        if let Ok(Some(Content::Text { text, .. })) = self.shared.store().content(item.id) {
            self.ui.set_edit_id(item.id as i32);
            self.ui.set_edit_title(item.title.into());
            self.ui.set_edit_text(text.into());
        }
    }

    fn save_text(&self, id: i32, title: &str, text: &str) {
        if text.trim().is_empty() {
            return;
        }
        let store = self.shared.store();
        if id == 0 {
            store.add_snippet(title.trim(), text).ok();
        } else {
            store.update_text(id as i64, title.trim(), text).ok();
        }
        drop(store);
        self.reload(false);
    }

    fn set_option(&self, name: &str, v: bool) {
        match name {
            "autostart" => system::set_autostart(v),
            _ => self.shared.change(|c| match name {
                "capture_paused" => {
                    system::PAUSED.store(v, Relaxed);
                    c.capture_paused = v;
                }
                "quiet_in_games" => {
                    hotkey::set_quiet_in_games(v);
                    c.quiet_in_games = v;
                }
                "ignore_sensitive" => c.ignore_sensitive = v,
                "keep_images" => c.keep_images = v,
                "auto_update" => c.auto_update = v,
                _ => {}
            }),
        }
        self.sync();
    }

    /// Échap ou 10 s sans rien : on garde l'ancien raccourci.
    fn change_hotkey(&self) {
        self.ui.set_capturing(true);
        hotkey::capture(|combo| {
            on_ui(move |app| {
                if let Some(combo) = combo {
                    app.shared.change(|c| c.hotkey = combo);
                }
                app.with_window(|w| w.end_capture());
            })
        });
        self.capture.start(TimerMode::SingleShot, Duration::from_secs(10), || {
            if hotkey::cancel_capture() {
                on_ui(|app| app.with_window(|w| w.end_capture()));
            }
        });
    }

    fn end_capture(&self) {
        self.capture.stop();
        self.ui.set_capturing(false);
        self.sync();
    }

    fn purge(self: &Rc<Self>) {
        let wait = if self.confirm.running() && self.ui.get_purge_text() == "Cliquer pour confirmer" {
            let store = self.shared.store();
            let before = store.counts().unwrap_or_default().0;
            store.trim(0).ok();
            let gone = before - store.counts().unwrap_or_default().0;
            drop(store);
            self.ui.set_purge_text(format!("{gone} élément(s) effacé(s)").into());
            self.reload(true);
            2000
        } else {
            self.ui.set_purge_text("Cliquer pour confirmer".into());
            4000
        };
        let weak = Rc::downgrade(self);
        self.confirm.start(TimerMode::SingleShot, Duration::from_millis(wait), move || {
            if let Some(w) = weak.upgrade() {
                w.ui.set_purge_text(PURGE.into());
            }
        });
    }

    fn find(&self, text: &str) {
        let query = normalize(text);
        let found: Vec<Found> = PLACES
            .iter()
            .filter_map(|&(title, page, tab, line, more)| {
                let place = if tab >= 0 { format!("Réglages · {}", TABS[tab as usize]) } else { String::new() };
                let hay = normalize(&format!("{title} {place} {more}"));
                query.split_whitespace().all(|w| hay.contains(w)).then(|| Found { title: title.into(), place: place.into(), page, tab, line })
            })
            .collect();
        self.ui.set_found_count(found.len() as i32);
        self.ui.set_found(ModelRc::new(VecModel::from(found)));
    }
}
