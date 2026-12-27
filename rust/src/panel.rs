//! Le panneau qui s'ouvre avec le raccourci : on cherche, on choisit, on colle là où on était.
use crate::rows::Items;
use crate::{clipboard, hwnd_of, system, Popup, Shared, LIMIT};
use slint::{ComponentHandle, Timer, TimerMode};
use std::cell::Cell;
use std::rc::Rc;
use std::time::Duration;
use windows_sys::Win32::Foundation::HWND;

pub struct Panel {
    pub ui: Popup,
    items: Rc<Items>,
    shared: &'static Shared,
    previous: Cell<isize>, // fenêtre où l'utilisateur était : c'est là qu'on colle
    pub visible: Cell<bool>,
    was_active: Cell<bool>,
    from_tray: Cell<bool>,
    styled: Cell<bool>,
    watch: Timer,
    closing: Timer,
    changed: fn(),
}

impl Panel {
    pub fn new(shared: &'static Shared, changed: fn(), open_window: fn()) -> Result<Rc<Self>, slint::PlatformError> {
        let items = Rc::new(Items::default());
        let me = Rc::new(Self {
            ui: Popup::new()?,
            items: items.clone(),
            shared,
            previous: Cell::new(0),
            visible: Cell::new(false),
            was_active: Cell::new(false),
            from_tray: Cell::new(false),
            styled: Cell::new(false),
            watch: Timer::default(),
            closing: Timer::default(),
            changed,
        });
        me.ui.set_rows(items.into());
        let ui = &me.ui;
        let a = me.clone();
        ui.on_reload(move || a.reload(None));
        let a = me.clone();
        ui.on_copy(move |i| a.copy(i));
        let a = me.clone();
        ui.on_paste(move |i, plain| a.paste(i, plain));
        let a = me.clone();
        ui.on_toggle_pin(move |i| a.toggle_pin(i));
        let a = me.clone();
        ui.on_delete(move |i| a.delete(i));
        let a = me.clone();
        ui.on_dismiss(move || a.hide());
        let a = me.clone();
        ui.on_open_window(move || {
            a.hide();
            open_window();
        });
        Ok(me)
    }

    fn hwnd(&self) -> HWND {
        hwnd_of(self.ui.window())
    }

    /// Une nouvelle copie est arrivée pendant que le panneau est ouvert.
    pub fn refresh(&self) {
        if self.visible.get() {
            self.reload(self.id_at(self.ui.get_current()));
        }
    }

    pub fn toggle(self: &Rc<Self>) {
        if self.visible.get() {
            self.hide();
        } else {
            self.open(false);
        }
    }

    fn reload(&self, keep: Option<i64>) {
        let found = self.shared.store().search(&self.ui.get_query(), self.ui.get_filter() as usize, LIMIT).unwrap_or_default();
        self.ui.set_count(found.len() as i32);
        self.items.set(found);
        let row = keep.and_then(|id| self.items.position(id)).unwrap_or(0);
        self.ui.set_current(row as i32);
        self.ui.invoke_show_row();
    }

    pub fn open(self: &Rc<Self>, from_tray: bool) {
        self.closing.stop();
        let previous = if from_tray { std::ptr::null_mut() } else { system::foreground() };
        self.previous.set(previous as isize);
        self.ui.set_can_paste(!previous.is_null());
        self.ui.invoke_reset();
        self.reload(None);

        self.from_tray.set(from_tray);
        self.visible.set(true);
        self.was_active.set(false);
        if !self.hwnd().is_null() {
            self.place(); // avant de l'afficher, pour ne pas le voir bouger
        }
        self.ui.show().ok();
        crate::when_ready(self, |p| p.ui.window(), |p| {
            if p.visible.get() {
                p.front();
            }
        });
    }

    fn place(&self) {
        let area = system::work_area();
        let size = self.ui.window().size();
        let (w, h) = (size.width as i32, size.height as i32);
        let (x, y) = if self.from_tray.get() {
            let c = system::cursor();
            (c.x - w / 2, c.y - h - 12)
        } else {
            (area.left + (area.right - area.left - w) / 2, area.top + (area.bottom - area.top - h) * 35 / 100)
        };
        let x = x.min(area.right - w - 8).max(area.left + 8);
        let y = y.min(area.bottom - h - 8).max(area.top + 8);
        self.ui.window().set_position(slint::PhysicalPosition::new(x, y));
    }

    fn front(self: &Rc<Self>) {
        let hwnd = self.hwnd();
        if !self.styled.replace(true) {
            self.place();
            system::style_popup(hwnd);
        }
        system::bring_to_front(hwnd);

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

    pub fn hide(&self) {
        self.watch.stop();
        self.closing.stop();
        self.visible.set(false);
        self.ui.hide().ok();
        self.items.release();
    }

    fn id_at(&self, row: i32) -> Option<i64> {
        self.items.get(row).map(|i| i.id)
    }

    fn put(&self, row: i32, plain: bool) -> bool {
        let Some(id) = self.id_at(row) else { return false };
        let content = self.shared.store().content(id).ok().flatten();
        let ok = content.is_some_and(|c| clipboard::write(self.hwnd(), &c, plain));
        if ok {
            self.shared.store().touch(id).ok();
            (self.changed)();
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
            self.shared.store().toggle_pin(id).ok();
            (self.changed)();
            self.reload(Some(id));
        }
    }

    fn delete(&self, row: i32) {
        if let Some(id) = self.id_at(row) {
            self.shared.store().delete(id).ok();
            (self.changed)();
            self.reload(None);
            self.ui.set_current(row.min(self.ui.get_count() - 1).max(0));
            self.ui.invoke_show_row();
        }
    }
}
