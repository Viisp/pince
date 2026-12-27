//! Pince Rust (essai) : le panneau de Pince refait en Rust, avec son nom, son dossier et son raccourci à lui.
#![windows_subsystem = "windows"]

mod clipboard;
mod config;
mod hotkey;
mod store;
mod system;

use config::Config;
use raw_window_handle::{HasWindowHandle, RawWindowHandle};
use slint::{ComponentHandle, Image, Model, ModelNotify, ModelTracker, SharedString, Timer, TimerMode};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;
use store::{Item, Store};
use windows_sys::Win32::Foundation::HWND;

slint::include_modules!();

const LIMIT: i64 = 400;

type Shared = Arc<(Mutex<Store>, Config)>;
static SHARED: OnceLock<Shared> = OnceLock::new();

thread_local! {
    static APP: RefCell<Option<Rc<App>>> = const { RefCell::new(None) };
}

/// Exécute `f` dans le thread de l'interface.
fn on_ui(f: impl FnOnce(&Rc<App>) + Send + 'static) {
    slint::invoke_from_event_loop(move || {
        let app = APP.with_borrow(|a| a.clone());
        if let Some(app) = app {
            f(&app);
        }
    })
    .ok();
}

// --- la liste : une ligne n'est préparée que lorsqu'elle s'affiche
#[derive(Default)]
struct Items {
    items: RefCell<Vec<Item>>,
    thumbs: RefCell<HashMap<i64, Option<Image>>>,
    notify: ModelNotify,
}

impl Model for Items {
    type Data = Row;
    fn row_count(&self) -> usize {
        self.items.borrow().len()
    }
    fn row_data(&self, i: usize) -> Option<Row> {
        let items = self.items.borrow();
        let it = items.get(i)?;
        let thumb = if it.kind == "image" {
            self.thumbs.borrow_mut().entry(it.id).or_insert_with(|| thumbnail(Path::new(&it.image_path))).clone()
        } else {
            None
        };
        Some(Row {
            id: it.id as i32,
            title: title_of(it).into(),
            meta: meta_of(it).into(),
            icon: icon_of(it),
            has_thumb: thumb.is_some(),
            thumb: thumb.unwrap_or_default(),
            pinned: it.pinned,
            is_text: it.kind == "text",
        })
    }
    fn model_tracker(&self) -> &dyn ModelTracker {
        &self.notify
    }
}

/// Miniature 72 × 72, gardée à côté de l'image pour ne pas relire la grande à chaque ouverture.
fn thumbnail(path: &Path) -> Option<Image> {
    let mini = store::thumb_path(path);
    let load = |p: &Path| image::load_from_memory_with_format(&std::fs::read(p).ok()?, image::ImageFormat::Png).ok();
    let img = load(&mini).or_else(|| {
        let small = load(path)?.resize_to_fill(72, 72, image::imageops::FilterType::Triangle);
        small.save_with_format(&mini, image::ImageFormat::Png).ok();
        Some(small)
    })?;
    let img = img.into_rgba8();
    let buf = slint::SharedPixelBuffer::clone_from_slice(img.as_raw(), img.width(), img.height());
    Some(Image::from_rgba8(buf))
}

fn icon_of(it: &Item) -> i32 {
    let link = ["http://", "https://", "www."].iter().any(|p| it.head.starts_with(p)) && !it.head.trim().contains('\n');
    match it.kind.as_str() {
        "image" => 3,
        "files" => 2,
        _ if link => 1,
        _ => 0,
    }
}

fn title_of(it: &Item) -> String {
    if !it.title.is_empty() {
        return it.title.clone();
    }
    match it.kind.as_str() {
        "image" => "Image".into(),
        "files" => it.files.iter().map(|f| store::file_name(f)).collect::<Vec<_>>().join(", "),
        _ => {
            let line = it.head.lines().find(|l| !l.trim().is_empty()).unwrap_or("(espaces)");
            line.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(200).collect()
        }
    }
}

fn meta_of(it: &Item) -> String {
    let mut parts = vec![it.source.clone(), ago(it.used)];
    parts.push(if it.kind == "text" { format!("{} car.", it.chars) } else { it.info.clone() });
    parts.retain(|p| !p.is_empty());
    parts.join("  ·  ")
}

fn ago(ts: f64) -> String {
    let s = (store::now() - ts).max(0.0) as i64;
    match s {
        0..45 => "à l'instant".into(),
        45..3600 => format!("il y a {} min", (s / 60).max(1)),
        3600..86400 => format!("il y a {} h", s / 3600),
        _ => {
            let day = chrono::DateTime::from_timestamp(ts as i64, 0).unwrap_or_default().with_timezone(&chrono::Local);
            let days = (chrono::Local::now().date_naive() - day.date_naive()).num_days();
            if days == 1 { "hier".into() } else { day.format("%d/%m").to_string() }
        }
    }
}

// --- le panneau
struct App {
    ui: Popup,
    items: Rc<Items>,
    shared: Shared,
    previous: Cell<isize>, // fenêtre où l'utilisateur était : c'est là qu'on colle
    visible: Cell<bool>,
    was_active: Cell<bool>,
    styled: Cell<bool>,
    watch: Timer,
    closing: Timer,
}

impl App {
    fn store(&self) -> std::sync::MutexGuard<'_, Store> {
        self.shared.0.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn hwnd(&self) -> HWND {
        match self.ui.window().window_handle().window_handle().map(|h| h.as_raw()) {
            Ok(RawWindowHandle::Win32(h)) => h.hwnd.get() as HWND,
            _ => std::ptr::null_mut(),
        }
    }

    fn reload(&self, keep: Option<i64>) {
        let found = self.store().search(&self.ui.get_query(), self.ui.get_filter() as usize, LIMIT).unwrap_or_default();
        let row = keep.and_then(|id| found.iter().position(|i| i.id == id)).unwrap_or(0);
        self.ui.set_count(found.len() as i32);
        *self.items.items.borrow_mut() = found;
        self.items.notify.reset();
        self.ui.set_current(row as i32);
        self.ui.invoke_show_row();
    }

    fn open(self: &Rc<Self>, from_tray: bool) {
        self.closing.stop();
        let previous = if from_tray { std::ptr::null_mut() } else { system::foreground() };
        self.previous.set(previous as isize);
        self.ui.set_can_paste(!previous.is_null());
        self.ui.invoke_reset();
        self.reload(None);

        let area = system::work_area();
        if self.hwnd().is_null() {
            self.ui.show().ok(); // toute première ouverture : la fenêtre n'existe pas encore
        }
        let size = self.ui.window().size();
        let (w, h) = (size.width as i32, size.height as i32);
        let (x, y) = if from_tray {
            let c = system::cursor();
            (c.x - w / 2, c.y - h - 12)
        } else {
            (area.left + (area.right - area.left - w) / 2, area.top + (area.bottom - area.top - h) * 35 / 100)
        };
        let x = x.min(area.right - w - 8).max(area.left + 8);
        let y = y.min(area.bottom - h - 8).max(area.top + 8);
        self.ui.window().set_position(slint::PhysicalPosition::new(x, y));
        let hwnd = self.hwnd();
        if !self.styled.replace(true) {
            system::style_popup(hwnd);
        }
        self.ui.show().ok();
        system::bring_to_front(hwnd);
        self.visible.set(true);
        self.was_active.set(false);

        // clic ailleurs : le panneau se ferme tout seul
        let app = Rc::downgrade(self);
        self.watch.start(TimerMode::Repeated, Duration::from_millis(80), move || {
            let Some(app) = app.upgrade() else { return };
            if system::foreground() == app.hwnd() {
                app.was_active.set(true);
            } else if app.was_active.get() {
                app.hide();
            }
        });
    }

    fn hide(&self) {
        self.watch.stop();
        self.closing.stop();
        self.visible.set(false);
        self.ui.hide().ok();
        // fermé, le panneau ne garde pas la liste en mémoire, et peu de miniatures
        self.items.items.borrow_mut().clear();
        let mut thumbs = self.items.thumbs.borrow_mut();
        if thumbs.len() > 60 {
            thumbs.clear();
        }
        drop(thumbs);
        self.items.notify.reset();
    }

    fn id_at(&self, row: i32) -> Option<i64> {
        self.items.items.borrow().get(row as usize).map(|i| i.id)
    }

    fn put(&self, row: i32, plain: bool) -> bool {
        let Some(id) = self.id_at(row) else { return false };
        let content = self.store().content(id).ok().flatten();
        let ok = content.is_some_and(|c| clipboard::write(self.hwnd(), &c, plain));
        if ok {
            self.store().touch(id).ok();
        }
        ok
    }

    fn paste(&self, row: i32, plain: bool) {
        if self.put(row, plain) {
            self.hide();
            if self.previous.get() != 0 {
                system::paste_into(self.previous.get());
            }
        }
    }

    fn copy(self: &Rc<Self>, row: i32) {
        if self.put(row, false) {
            let app = self.clone();
            self.closing.start(TimerMode::SingleShot, Duration::from_millis(650), move || app.hide());
        }
    }

    fn toggle_pin(&self, row: i32) {
        if let Some(id) = self.id_at(row) {
            self.store().toggle_pin(id).ok();
            self.reload(Some(id));
        }
    }

    fn delete(&self, row: i32) {
        if let Some(id) = self.id_at(row) {
            self.store().delete(id).ok();
            self.reload(None);
            self.ui.set_current(row.min(self.ui.get_count() - 1).max(0));
            self.ui.invoke_show_row();
        }
    }
}

/// Une copie vient d'être faite quelque part (appelé hors du thread de l'interface).
fn capture() {
    let Some(shared) = SHARED.get() else { return };
    let cfg = &shared.1;
    let (name, exe) = system::clipboard_owner();
    if cfg.ignore_sensitive && cfg.excluded_apps.iter().any(|e| !e.is_empty() && exe.contains(&e.to_lowercase())) {
        return;
    }
    let Some(read) = clipboard::read(system::listener(), cfg.ignore_sensitive, cfg.keep_images) else { return };
    let store = shared.0.lock().unwrap_or_else(|e| e.into_inner());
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
            if app.visible.get() {
                let keep = app.id_at(app.ui.get_current());
                app.reload(keep);
            }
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
    if system::already_running() {
        return Ok(());
    }
    let dir = data_dir();
    std::fs::create_dir_all(&dir).ok();
    let pince = std::env::var_os("PINCE_DATA").map(PathBuf::from)
        .or_else(|| std::env::var_os("APPDATA").map(|a| PathBuf::from(a).join("Pince")));
    if let Some(pince) = pince {
        Store::import_from(&pince, &dir).ok();
    }
    let store = Store::open(&dir).map_err(|e| e.to_string())?;
    let shared: Shared = Arc::new((Mutex::new(store), Config::load(&dir)));
    SHARED.set(shared.clone()).ok();

    let items = Rc::new(Items::default());
    let app = Rc::new(App {
        ui: Popup::new()?,
        items: items.clone(),
        shared: shared.clone(),
        previous: Cell::new(0),
        visible: Cell::new(false),
        was_active: Cell::new(false),
        styled: Cell::new(false),
        watch: Timer::default(),
        closing: Timer::default(),
    });
    app.ui.set_rows(items.into());
    let ui = &app.ui;
    let a = app.clone();
    ui.on_reload(move || a.reload(None));
    let a = app.clone();
    ui.on_copy(move |i| a.copy(i));
    let a = app.clone();
    ui.on_paste(move |i, plain| a.paste(i, plain));
    let a = app.clone();
    ui.on_toggle_pin(move |i| a.toggle_pin(i));
    let a = app.clone();
    ui.on_delete(move |i| a.delete(i));
    let a = app.clone();
    ui.on_dismiss(move || a.hide());
    ui.set_query(SharedString::new());
    APP.set(Some(app));

    system::start(|e| match e {
        system::Event::Clipboard => capture(),
        system::Event::Open => on_ui(|app| app.open(true)),
        system::Event::Quit => {
            slint::quit_event_loop().ok();
        }
    });
    let test = std::env::var_os("PINCE_RUST_TEST").is_some();
    let toggle = || on_ui(|app| if app.visible.get() { app.hide() } else { app.open(false) });
    if !hotkey::start(&shared.1.hotkey, test, shared.1.quiet_in_games, toggle) {
        hotkey::start(&Config::default().hotkey, test, shared.1.quiet_in_games, toggle);
    }
    on_ui(|_| system::drop_raw_input());
    slint::run_event_loop_until_quit()?;
    system::stop();
    std::process::exit(0) // les autres threads n'ont rien à terminer
}
