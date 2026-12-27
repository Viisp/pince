//! Pince : gestionnaire de presse-papiers pour Windows. Point d'entrée, et ce que les autres modules partagent.
#![windows_subsystem = "windows"]

mod clipboard;
mod config;
mod hotkey;
mod panel;
mod rows;
mod store;
mod system;
mod update;
mod window;

use config::Config;
use panel::Panel;
use raw_window_handle::{HasWindowHandle, RawWindowHandle};
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::sync::atomic::Ordering::Relaxed;
use std::sync::{Mutex, MutexGuard, OnceLock};
use store::Store;
use window::Window;
use windows_sys::Win32::Foundation::HWND;

slint::include_modules!();

/// Donnée par la fabrication sur GitHub ; sinon celle de Cargo.toml.
pub const VERSION: &str = match option_env!("PINCE_VERSION") {
    Some(v) => v,
    None => env!("CARGO_PKG_VERSION"),
};
pub const LIMIT: i64 = 400;

/// Historique et réglages, utilisés par l'interface et par la capture.
pub struct Shared {
    store: Mutex<Store>,
    config: Mutex<Config>,
}

impl Shared {
    pub fn store(&self) -> MutexGuard<'_, Store> {
        self.store.lock().unwrap_or_else(|e| e.into_inner())
    }
    pub fn config(&self) -> MutexGuard<'_, Config> {
        self.config.lock().unwrap_or_else(|e| e.into_inner())
    }
    pub fn change(&self, f: impl FnOnce(&mut Config)) {
        let mut cfg = self.config();
        f(&mut cfg);
        cfg.save();
    }
}

static SHARED: OnceLock<Shared> = OnceLock::new();

pub struct App {
    pub shared: &'static Shared,
    pub panel: Rc<Panel>,
    pub window: RefCell<Option<Rc<Window>>>,
}

impl App {
    pub fn with_window(&self, f: impl FnOnce(&Rc<Window>)) {
        let window = self.window.borrow().clone();
        if let Some(w) = window {
            f(&w);
        }
    }

    fn show_window(&self) {
        self.panel.hide();
        let open = self.window.borrow().clone();
        match open {
            Some(w) => w.front(),
            None => *self.window.borrow_mut() = Window::open(self.shared).ok(),
        }
    }
}

thread_local! {
    static APP: RefCell<Option<Rc<App>>> = const { RefCell::new(None) };
}

/// Exécute `f` dans le thread de l'interface.
pub fn on_ui(f: impl FnOnce(&Rc<App>) + Send + 'static) {
    slint::invoke_from_event_loop(move || {
        let app = APP.with_borrow(|a| a.clone());
        if let Some(app) = app {
            f(&app);
        }
    })
    .ok();
}

pub fn hwnd_of(window: &slint::Window) -> HWND {
    match window.window_handle().window_handle().map(|h| h.as_raw()) {
        Ok(RawWindowHandle::Win32(h)) => h.hwnd.get() as HWND,
        _ => std::ptr::null_mut(),
    }
}

/// Exécute `f` dès que la fenêtre existe vraiment : à sa première ouverture, elle n'est créée qu'un peu après `show()`.
pub fn when_ready<T: 'static>(it: &Rc<T>, window: fn(&T) -> &slint::Window, f: fn(&Rc<T>)) {
    if !hwnd_of(window(it)).is_null() {
        return f(it);
    }
    let weak = Rc::downgrade(it);
    slint::Timer::single_shot(std::time::Duration::from_millis(2), move || {
        if let Some(it) = weak.upgrade() {
            when_ready(&it, window, f);
        }
    });
}

/// Une copie vient d'être faite quelque part (appelé hors du thread de l'interface).
fn capture() {
    let Some(shared) = SHARED.get() else { return };
    let cfg = shared.config().clone();
    let (name, exe) = system::clipboard_owner();
    if cfg.ignore_sensitive && cfg.excludes(&exe, &name) {
        return;
    }
    let Some(read) = clipboard::read(system::listener(), cfg.ignore_sensitive, cfg.keep_images) else { return };
    let store = shared.store();
    let done = match read {
        clipboard::Read::Content(c) => {
            let info = if let store::Content::Files(f) = &c { format!("{} fichier(s)", f.len()) } else { String::new() };
            store.add(&c, &name, &info, None)
        }
        clipboard::Read::Image(png, w, h) => {
            if png.len() > cfg.max_image_mb * 1_000_000 {
                return;
            }
            let digest = store::digest_of(&[b"image", &png]);
            let path = store.images_dir().join(format!("{digest}.png"));
            if !path.exists() && std::fs::write(&path, &png).is_err() {
                return;
            }
            store.add(&store::Content::Image(path), &name, &format!("{w} × {h}"), Some(digest))
        }
    };
    if done.is_ok() {
        store.trim(cfg.max_items).ok();
        drop(store);
        on_ui(|app| {
            app.panel.refresh();
            app.with_window(|w| w.refresh());
        });
    }
}

fn data_dir() -> PathBuf {
    std::env::var_os("PINCE_RUST_DATA").map(PathBuf::from).unwrap_or_else(|| {
        let exe = std::env::current_exe().unwrap_or_default();
        exe.parent().unwrap_or(Path::new(".")).join("donnees")
    })
}

fn main() -> Result<(), slint::PlatformError> {
    let has = |flag: &str| std::env::args().any(|a| a == flag);
    if system::already_running(has("--after-update")) {
        return Ok(());
    }
    let dir = data_dir();
    std::fs::create_dir_all(&dir).ok();
    let pince = std::env::var_os("PINCE_DATA").map(PathBuf::from)
        .or_else(|| std::env::var_os("APPDATA").map(|a| PathBuf::from(a).join("Pince")));
    if let Some(pince) = &pince {
        Store::import_from(pince, &dir).ok();
    }
    let store = Store::open(&dir).map_err(|e| e.to_string())?;
    let config = Config::load(&dir, pince.as_deref());
    system::PAUSED.store(config.capture_paused, Relaxed);
    let combo = config.hotkey.clone();
    let quiet = config.quiet_in_games;
    let shared = SHARED.get_or_init(|| Shared { store: Mutex::new(store), config: Mutex::new(config) });
    if system::autostart() {
        system::set_autostart(true); // remet le bon chemin si l'app a été déplacée
    }

    let panel = Panel::new(shared, || on_ui(|app| app.with_window(|w| w.refresh())), || on_ui(|app| app.show_window()))?;
    APP.set(Some(Rc::new(App { shared, panel, window: RefCell::new(None) })));

    system::start(|e| match e {
        system::Event::Clipboard => capture(),
        system::Event::Open => on_ui(|app| app.panel.open(true)),
        system::Event::Window => on_ui(|app| app.show_window()),
        system::Event::Paused(on) => on_ui(move |app| {
            app.shared.change(|c| c.capture_paused = on);
            app.with_window(|w| w.refresh());
        }),
        system::Event::Quit => {
            slint::quit_event_loop().ok();
        }
    });
    let test = std::env::var_os("PINCE_RUST_TEST").is_some();
    let toggle = || on_ui(|app| app.panel.toggle());
    if !hotkey::start(&combo, test, quiet, toggle) {
        hotkey::start(&Config::default().hotkey, test, quiet, toggle);
    }
    let source = if test { std::env::var("PINCE_RUST_UPDATES").ok() } else { None };
    if !test || source.is_some() {
        update::start(shared, source);
    }
    on_ui(|_| system::drop_raw_input());
    if !has("--hidden") {
        on_ui(|app| app.show_window());
    }
    slint::run_event_loop_until_quit()?;
    system::stop();
    std::process::exit(0) // les autres threads n'ont rien à terminer
}
