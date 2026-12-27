//! Côté Windows : surveillance du presse-papiers, icône près de l'horloge, fenêtre active, collage.
use crate::clipboard::wide;
use std::sync::atomic::{AtomicBool, AtomicIsize, AtomicU32, Ordering::Relaxed};
use std::sync::OnceLock;
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Graphics::Dwm::DwmSetWindowAttribute;
use windows_sys::Win32::Graphics::Gdi::*;
use windows_sys::Win32::System::DataExchange::*;
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::Registry::*;
use windows_sys::Win32::System::Threading::*;
use windows_sys::Win32::UI::Input::KeyboardAndMouse::*;
use windows_sys::Win32::UI::Input::{RegisterRawInputDevices, RAWINPUTDEVICE, RIDEV_REMOVE};
use windows_sys::Win32::UI::Shell::*;
use windows_sys::Win32::UI::WindowsAndMessaging::*;

pub const CLASS: &str = "PinceRustEssai";
const WM_TRAY: u32 = WM_APP + 1;
const WM_SHOW: u32 = WM_APP + 2;

pub enum Event {
    Clipboard,
    /// clic sur l'icône
    Open,
    /// double-clic sur l'icône, menu, ou deuxième lancement de l'app
    Window,
    /// capture suspendue ou reprise depuis le menu
    Paused(bool),
    Quit,
}

static HANDLER: OnceLock<fn(Event)> = OnceLock::new();
static TASKBAR_CREATED: AtomicU32 = AtomicU32::new(0);
static DOUBLE: AtomicBool = AtomicBool::new(false);
static WINDOW: AtomicIsize = AtomicIsize::new(0);
pub static PAUSED: AtomicBool = AtomicBool::new(false);

/// Vrai si l'essai tourne déjà : on lui demande alors d'ouvrir sa fenêtre.
pub fn already_running(after_update: bool) -> bool {
    unsafe {
        // juste après une mise à jour, l'ancienne version finit de se fermer
        for _ in 0..if after_update { 50 } else { 0 } {
            let old = OpenMutexW(SYNCHRONIZATION_SYNCHRONIZE, 0, wide("PinceRust-single-instance").as_ptr());
            if old.is_null() {
                break;
            }
            CloseHandle(old);
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
        CreateMutexW(std::ptr::null(), 0, wide("PinceRust-single-instance").as_ptr());
        if GetLastError() != ERROR_ALREADY_EXISTS {
            return false;
        }
        let other = FindWindowW(wide(CLASS).as_ptr(), std::ptr::null());
        if !other.is_null() {
            AllowSetForegroundWindow(ASFW_ANY);
            PostMessageW(other, WM_SHOW, 0, 0);
        }
        true
    }
}

/// Fenêtre invisible, dans son propre thread : elle reçoit les copies et les clics sur l'icône.
pub fn start(handler: fn(Event)) {
    HANDLER.set(handler).ok();
    std::thread::spawn(|| unsafe {
        let class = wide(CLASS);
        let instance = GetModuleHandleW(std::ptr::null());
        TASKBAR_CREATED.store(RegisterWindowMessageW(wide("TaskbarCreated").as_ptr()), Relaxed);
        let mut wc: WNDCLASSW = std::mem::zeroed();
        wc.lpfnWndProc = Some(wndproc);
        wc.hInstance = instance;
        wc.lpszClassName = class.as_ptr();
        RegisterClassW(&wc);
        let hwnd = CreateWindowExW(0, class.as_ptr(), class.as_ptr(), 0, 0, 0, 0, 0, std::ptr::null_mut(),
            std::ptr::null_mut(), instance, std::ptr::null());
        AddClipboardFormatListener(hwnd);
        tray(hwnd, NIM_ADD);
        WINDOW.store(hwnd as isize, Relaxed);
        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0) > 0 {
            DispatchMessageW(&msg);
        }
    });
}

pub fn stop() {
    let hwnd = WINDOW.load(Relaxed) as HWND;
    if !hwnd.is_null() {
        unsafe { tray(hwnd, NIM_DELETE) };
    }
}

unsafe fn tray(hwnd: HWND, action: NOTIFY_ICON_MESSAGE) {
    let mut d: NOTIFYICONDATAW = std::mem::zeroed();
    d.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
    d.hWnd = hwnd;
    d.uID = 1;
    d.uFlags = NIF_ICON | NIF_TIP | NIF_MESSAGE;
    d.uCallbackMessage = WM_TRAY;
    d.hIcon = LoadImageW(GetModuleHandleW(std::ptr::null()), 1 as _, IMAGE_ICON, GetSystemMetrics(SM_CXSMICON),
        GetSystemMetrics(SM_CYSMICON), LR_SHARED) as HICON;
    for (to, from) in d.szTip.iter_mut().zip(wide("Pince")) {
        *to = from;
    }
    Shell_NotifyIconW(action, &d);
}

/// Petit message près de l'horloge.
pub fn balloon(title: &str, text: &str) {
    unsafe {
        let mut d: NOTIFYICONDATAW = std::mem::zeroed();
        d.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        d.hWnd = listener();
        d.uID = 1;
        d.uFlags = NIF_INFO;
        d.dwInfoFlags = NIIF_INFO;
        d.szInfoTitle.iter_mut().zip(wide(title)).for_each(|(to, from)| *to = from);
        d.szInfo.iter_mut().zip(wide(text)).for_each(|(to, from)| *to = from);
        Shell_NotifyIconW(NIM_MODIFY, &d);
    }
}

/// Question Oui / Non, devant les autres fenêtres. À appeler hors du thread de l'interface.
pub fn ask(text: &str) -> bool {
    let (text, title) = (wide(text), wide("Pince"));
    let kind = MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND;
    unsafe { MessageBoxW(std::ptr::null_mut(), text.as_ptr(), title.as_ptr(), kind) == IDYES }
}

const RUN_KEY: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
const RUN_NAME: &str = "Pince Rust";

fn run_command() -> String {
    format!("\"{}\" --hidden", std::env::current_exe().unwrap_or_default().display())
}

pub fn autostart() -> bool {
    let (key, name) = (wide(RUN_KEY), wide(RUN_NAME));
    let null = std::ptr::null_mut();
    unsafe { RegGetValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr(), RRF_RT_REG_SZ, null, null as _, null as _) == 0 }
}

/// Lancer, ou non, Pince avec Windows, réduite près de l'horloge.
pub fn set_autostart(on: bool) {
    let (key, name, cmd) = (wide(RUN_KEY), wide(RUN_NAME), wide(&run_command()));
    unsafe {
        if on {
            RegSetKeyValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr(), REG_SZ, cmd.as_ptr() as _, cmd.len() as u32 * 2);
        } else {
            RegDeleteKeyValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr());
        }
    }
}

/// Barre de titre sombre, couleur unie (Windows 11).
pub fn style_titlebar(hwnd: HWND) {
    unsafe {
        for (attr, value) in [(20u32, 1u32), (35, 0x0014_1414), (34, 0x0014_1414), (36, 0x00EC_ECEC)] {
            DwmSetWindowAttribute(hwnd, attr, &value as *const u32 as _, 4);
        }
    }
}

fn send(e: Event) {
    if let Some(f) = HANDLER.get() {
        f(e);
    }
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    match msg {
        // l'application écrit parfois en plusieurs fois : on attend un peu
        WM_CLIPBOARDUPDATE => {
            SetTimer(hwnd, 1, 80, None);
        }
        WM_TIMER => {
            KillTimer(hwnd, 1);
            if !PAUSED.load(Relaxed) {
                send(Event::Clipboard);
            }
        }
        WM_SHOW => send(Event::Window),
        WM_TRAY if lp as u32 == WM_LBUTTONDBLCLK => {
            DOUBLE.store(true, Relaxed); // le bouton relâché juste après ne rouvre pas le panneau
            send(Event::Window);
        }
        WM_TRAY if lp as u32 == WM_LBUTTONUP => {
            if !DOUBLE.swap(false, Relaxed) {
                send(Event::Open);
            }
        }
        WM_TRAY if lp as u32 == WM_RBUTTONUP => menu(hwnd),
        m if m == TASKBAR_CREATED.load(Relaxed) && m != 0 => tray(hwnd, NIM_ADD),
        _ => return DefWindowProcW(hwnd, msg, wp, lp),
    }
    0
}

unsafe fn menu(hwnd: HWND) {
    let m = CreatePopupMenu();
    let check = if PAUSED.load(Relaxed) { MF_CHECKED } else { 0 };
    AppendMenuW(m, MF_STRING, 1, wide("Ouvrir Pince").as_ptr());
    AppendMenuW(m, MF_STRING | check, 2, wide("Suspendre la capture").as_ptr());
    AppendMenuW(m, MF_SEPARATOR, 0, std::ptr::null());
    AppendMenuW(m, MF_STRING, 3, wide("Quitter").as_ptr());
    let p = cursor();
    SetForegroundWindow(hwnd); // sinon le menu ne se ferme pas au clic ailleurs
    let picked = TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON, p.x, p.y, 0, hwnd, std::ptr::null());
    DestroyMenu(m);
    match picked {
        1 => send(Event::Window),
        2 => {
            let on = !PAUSED.fetch_xor(true, Relaxed);
            send(Event::Paused(on));
        }
        3 => send(Event::Quit),
        _ => {}
    }
}

pub fn listener() -> HWND {
    WINDOW.load(Relaxed) as HWND
}

pub fn cursor() -> POINT {
    let mut p = POINT { x: 0, y: 0 };
    unsafe { GetCursorPos(&mut p) };
    p
}

/// Zone utile (sans la barre des tâches) de l'écran où est la souris.
pub fn work_area() -> RECT {
    unsafe {
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        GetMonitorInfoW(MonitorFromPoint(cursor(), MONITOR_DEFAULTTOPRIMARY), &mut mi);
        mi.rcWork
    }
}

pub fn foreground() -> HWND {
    unsafe { GetForegroundWindow() }
}

/// Vrai si l'utilisateur est en train de jouer : jeu en plein écran (exclusif ou sans bordure), ou souris
/// enfermée dans la fenêtre, comme le font les jeux fenêtrés à la première personne.
pub fn in_game() -> bool {
    unsafe {
        let mut state = 0;
        if SHQueryUserNotificationState(&mut state) == 0 && state == QUNS_RUNNING_D3D_FULL_SCREEN {
            return true;
        }
        let hwnd = GetForegroundWindow();
        let mut pid = 0;
        GetWindowThreadProcessId(hwnd, &mut pid);
        if hwnd.is_null() || pid == GetCurrentProcessId() {
            return false;
        }
        let mut class = [0u16; 32];
        let n = GetClassNameW(hwnd, class.as_mut_ptr(), class.len() as i32) as usize;
        if ["Progman", "WorkerW"].contains(&String::from_utf16_lossy(&class[..n]).as_str()) {
            return false; // le bureau couvre aussi tout l'écran
        }
        let mut clip: RECT = std::mem::zeroed();
        let (w, h) = (GetSystemMetrics(SM_CXVIRTUALSCREEN), GetSystemMetrics(SM_CYVIRTUALSCREEN));
        if GetClipCursor(&mut clip) != 0 && (clip.right - clip.left < w || clip.bottom - clip.top < h) {
            return true;
        }
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        let mut r: RECT = std::mem::zeroed();
        GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &mut mi);
        GetWindowRect(hwnd, &mut r);
        let screen = mi.rcMonitor;
        let covers = r.left <= screen.left && r.top <= screen.top && r.right >= screen.right && r.bottom >= screen.bottom;
        covers && GetWindowLongPtrW(hwnd, GWL_STYLE) as u32 & WS_CAPTION != WS_CAPTION
    }
}

/// Coins, bord, pas d'animation d'ouverture et aucun bouton dans la barre des tâches.
pub fn style_popup(hwnd: HWND) {
    unsafe {
        for (attr, value) in [(33u32, 3u32), (34, 0x0038_3838), (3, 1)] {
            DwmSetWindowAttribute(hwnd, attr, &value as *const u32 as _, 4);
        }
        // Changé pendant que la fenêtre est visible, ce style laisse un bouton fantôme dans la barre : on la cache d'abord.
        ShowWindow(hwnd, SW_HIDE);
        SetWindowSubclass(hwnd, Some(keep_off_taskbar), 1, 0);
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, GetWindowLongPtrW(hwnd, GWL_EXSTYLE));
        ShowWindow(hwnd, SW_SHOWNA);
    }
}

/// La bibliothèque de fenêtres remet « bouton dans la barre des tâches » à chaque ouverture : on le retire au passage.
unsafe extern "system" fn keep_off_taskbar(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM, _id: usize, _data: usize) -> LRESULT {
    if msg == WM_STYLECHANGING && wp as i32 == GWL_EXSTYLE {
        let style = &mut *(lp as *mut STYLESTRUCT);
        style.styleNew = (style.styleNew & !WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW;
    }
    DefSubclassProc(hwnd, msg, wp, lp)
}

/// La bibliothèque de fenêtres (winit) s'abonne aux entrées brutes du clavier. Windows n'appelle alors plus notre
/// écoute du raccourci quand le panneau est devant : il ne se refermait pas avec le raccourci. On annule l'abonnement.
pub fn drop_raw_input() {
    let devices = [2, 6].map(|usage| RAWINPUTDEVICE {
        usUsagePage: 1,
        usUsage: usage, // 2 : souris, 6 : clavier
        dwFlags: RIDEV_REMOVE,
        hwndTarget: std::ptr::null_mut(),
    });
    unsafe { RegisterRawInputDevices(devices.as_ptr(), 2, std::mem::size_of::<RAWINPUTDEVICE>() as u32) };
}

fn key(vk: VIRTUAL_KEY, up: bool) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT { wVk: vk, wScan: 0, dwFlags: if up { KEYEVENTF_KEYUP } else { 0 }, time: 0, dwExtraInfo: 0 },
        },
    }
}

fn send_keys(keys: &[INPUT]) -> bool {
    unsafe { SendInput(keys.len() as u32, keys.as_ptr(), std::mem::size_of::<INPUT>() as i32) == keys.len() as u32 }
}

/// Met le panneau devant. Windows ne le permet qu'à l'application qui a eu la dernière touche :
/// on envoie donc d'abord une touche sans effet.
pub fn bring_to_front(hwnd: HWND) {
    send_keys(&[key(0xE8, true)]);
    unsafe { SetForegroundWindow(hwnd) };
}

/// Rend la main à `hwnd` puis envoie Ctrl+V. Si Windows ne la lui rend pas, on ne colle pas
/// (le contenu reste sur le presse-papiers) plutôt que de coller dans une autre application.
pub fn paste_into(hwnd: isize) {
    std::thread::spawn(move || {
        let hwnd = hwnd as HWND;
        let wait = |ms| std::thread::sleep(std::time::Duration::from_millis(ms));
        for _ in 0..10 {
            unsafe {
                if IsWindow(hwnd) == 0 {
                    return;
                }
                SetForegroundWindow(hwnd);
            }
            wait(30);
            if foreground() == hwnd {
                wait(60);
                send_keys(&[key(VK_SHIFT, true), key(VK_MENU, true), key(VK_CONTROL, false), key(VK_V, false),
                    key(VK_V, true), key(VK_CONTROL, true)]);
                return;
            }
        }
    });
}

/// (nom lisible, nom de l'exécutable) de l'application qui vient de copier.
pub fn clipboard_owner() -> (String, String) {
    let path = unsafe {
        let mut pid = 0;
        GetWindowThreadProcessId(GetClipboardOwner(), &mut pid);
        let h = if pid == 0 { std::ptr::null_mut() } else { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
        if h.is_null() {
            return Default::default();
        }
        let mut buf = [0u16; 1024];
        let mut n = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(h, 0, buf.as_mut_ptr(), &mut n);
        CloseHandle(h);
        if ok == 0 {
            return Default::default();
        }
        String::from_utf16_lossy(&buf[..n as usize])
    };
    let file = crate::store::file_name(&path);
    let stem = file.rsplit_once('.').map_or(file, |(s, _)| s);
    let low = stem.to_lowercase();
    let name = match low.as_str() {
        "msedge" => "Edge",
        "code" => "VS Code",
        "winword" => "Word",
        "powerpnt" => "PowerPoint",
        "explorer" => "Explorateur",
        "notepad" => "Bloc-notes",
        "windowsterminal" => "Terminal",
        "cmd" => "Invite de commandes",
        "powershell" | "pwsh" => "PowerShell",
        "whatsapp" => "WhatsApp",
        "snippingtool" | "screenclippinghost" => "Capture d'écran",
        "applicationframehost" => "Windows",
        _ => "",
    };
    if !name.is_empty() {
        return (name.into(), low);
    }
    let mut c = stem.chars();
    (c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default(), low)
}
