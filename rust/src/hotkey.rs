//! Raccourci global : une écoute clavier dans son propre thread, qui ne réagit qu'à la combinaison choisie.
//! Reprise de pince/hotkey.py, y compris la réinstallation toutes les 20 s (Windows peut la retirer en silence).
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering::Relaxed};
use std::sync::OnceLock;
use windows_sys::Win32::Foundation::{LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::*;
use windows_sys::Win32::UI::WindowsAndMessaging::*;

const ALT: u32 = 1;
const CTRL: u32 = 2;
const SHIFT: u32 = 4;
const WIN: u32 = 8;

static MODS: AtomicU32 = AtomicU32::new(0);
static KEY: AtomicU32 = AtomicU32::new(0);
static SWALLOWING: AtomicBool = AtomicBool::new(false);
static ACCEPT_INJECTED: AtomicBool = AtomicBool::new(false);
static QUIET_IN_GAMES: AtomicBool = AtomicBool::new(true);
static CAPTURING: AtomicBool = AtomicBool::new(false);
static ON_CAPTURE: OnceLock<fn(Option<String>)> = OnceLock::new();
static ON_PRESS: OnceLock<fn()> = OnceLock::new();

/// Touches qui ont un nom dans les réglages : (nom, code, étiquette affichée).
const NAMED: [(&str, u32, &str); 14] = [
    ("space", 0x20, "Espace"), ("enter", 0x0D, "Entrée"), ("tab", 0x09, "Tab"), ("esc", 0x1B, "Échap"),
    ("insert", 0x2D, "Insert"), ("delete", 0x2E, "Suppr"), ("home", 0x24, "Début"), ("end", 0x23, "Fin"),
    ("page up", 0x21, "Page ↑"), ("page down", 0x22, "Page ↓"), ("left", 0x25, "Gauche"), ("up", 0x26, "Haut"),
    ("right", 0x27, "Droite"), ("down", 0x28, "Bas"),
];
const MOD_NAMES: [(&str, u32, &str); 4] =
    [("ctrl", CTRL, "Ctrl"), ("alt", ALT, "Alt"), ("shift", SHIFT, "Shift"), ("windows", WIN, "Win")];

/// « shift+v » -> ["Shift", "V"]
pub fn labels(combo: &str) -> Vec<String> {
    combo.split('+').map(|t| {
        let named = MOD_NAMES.iter().chain(&NAMED).find(|(n, ..)| *n == t);
        named.map_or_else(|| t.to_uppercase(), |(.., l)| (*l).to_string())
    }).collect()
}

/// (modificateurs, code) -> « ctrl+shift+v », ou rien si la combinaison n'est pas utilisable.
fn name(mods: u32, key: u32) -> Option<String> {
    let key = match key {
        0x30..=0x39 | 0x41..=0x5A => (key as u8 as char).to_ascii_lowercase().to_string(),
        0x70..=0x87 => format!("f{}", key - 0x6F),
        _ => NAMED.iter().find(|n| n.1 == key)?.0.to_string(),
    };
    let mut parts: Vec<_> = MOD_NAMES.iter().filter(|m| mods & m.1 != 0).map(|m| m.0.to_string()).collect();
    if parts.is_empty() {
        return None;
    }
    parts.push(key);
    Some(parts.join("+"))
}

/// « ctrl+alt+z » -> (modificateurs, code de touche).
pub fn parse(combo: &str) -> Option<(u32, u32)> {
    let (mut mods, mut key) = (0, None);
    for token in combo.to_lowercase().split('+').map(str::trim) {
        match token {
            "alt" => mods |= ALT,
            "ctrl" => mods |= CTRL,
            "shift" | "maj" => mods |= SHIFT,
            "windows" | "win" => mods |= WIN,
            t if t.len() == 1 && t.as_bytes()[0].is_ascii_alphanumeric() => {
                key = Some(t.as_bytes()[0].to_ascii_uppercase() as u32)
            }
            t if NAMED.iter().any(|n| n.0 == t) => key = NAMED.iter().find(|n| n.0 == t).map(|n| n.1),
            t => key = Some(0x6F + t.strip_prefix('f')?.parse::<u32>().ok().filter(|n| (1..=24).contains(n))?),
        }
    }
    key.filter(|_| mods != 0).map(|k| (mods, k))
}

/// Change la combinaison tout de suite. Faux si elle est illisible.
pub fn set(combo: &str) -> bool {
    let Some((mods, key)) = parse(combo) else { return false };
    MODS.store(mods, Relaxed);
    KEY.store(key, Relaxed);
    true
}

pub fn set_quiet_in_games(on: bool) {
    QUIET_IN_GAMES.store(on, Relaxed);
}

/// La prochaine combinaison pressée devient le raccourci. `done` reçoit son nom, ou rien (Échap, touche seule).
pub fn capture(done: fn(Option<String>)) {
    ON_CAPTURE.set(done).ok();
    CAPTURING.store(true, Relaxed);
}

/// Vrai si une capture était en cours.
pub fn cancel_capture() -> bool {
    CAPTURING.swap(false, Relaxed)
}

/// `accept_injected` : seulement pour les tests, qui simulent les touches.
pub fn start(combo: &str, accept_injected: bool, quiet_in_games: bool, on_press: fn()) -> bool {
    if !set(combo) {
        return false;
    }
    ACCEPT_INJECTED.store(accept_injected, Relaxed);
    QUIET_IN_GAMES.store(quiet_in_games, Relaxed);
    ON_PRESS.set(on_press).ok();
    std::thread::spawn(|| unsafe {
        let mut hook = SetWindowsHookExW(WH_KEYBOARD_LL, Some(on_key), std::ptr::null_mut(), 0);
        SetTimer(std::ptr::null_mut(), 0, 20_000, None);
        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0) > 0 {
            if msg.message == WM_TIMER {
                let fresh = SetWindowsHookExW(WH_KEYBOARD_LL, Some(on_key), std::ptr::null_mut(), 0);
                if !fresh.is_null() {
                    if !hook.is_null() {
                        UnhookWindowsHookEx(hook);
                    }
                    hook = fresh;
                }
            }
        }
    });
    true
}

fn current_mods() -> u32 {
    let down = |vk: u16| unsafe { GetAsyncKeyState(vk as i32) < 0 };
    (if down(VK_MENU) { ALT } else { 0 })
        | (if down(VK_CONTROL) { CTRL } else { 0 })
        | (if down(VK_SHIFT) { SHIFT } else { 0 })
        | (if down(VK_LWIN) || down(VK_RWIN) { WIN } else { 0 })
}

unsafe extern "system" fn on_key(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == 0 {
        let kb = &*(lparam as *const KBDLLHOOKSTRUCT);
        let injected = kb.flags & LLKHF_INJECTED != 0 && !ACCEPT_INJECTED.load(Relaxed);
        let down = matches!(wparam as u32, WM_KEYDOWN | WM_SYSKEYDOWN);
        let modifier = matches!(kb.vkCode, 0x10..=0x12 | 0x14 | 0x5B | 0x5C | 0xA0..=0xA5);
        if down && !injected && !modifier && CAPTURING.swap(false, Relaxed) {
            let combo = if kb.vkCode == VK_ESCAPE as u32 { None } else { name(current_mods(), kb.vkCode) };
            // la touche tenue se répète : elle ne doit pas ouvrir le panneau avant d'être relâchée
            SWALLOWING.store(combo.as_deref().is_some_and(set), Relaxed);
            if let Some(f) = ON_CAPTURE.get() {
                f(combo);
            }
            return 1;
        }
        if kb.vkCode == KEY.load(Relaxed) && !injected {
            if down {
                if current_mods() == MODS.load(Relaxed) {
                    // en jeu, la touche va au jeu (Shift pour courir…) et le panneau reste fermé
                    if !SWALLOWING.load(Relaxed) && QUIET_IN_GAMES.load(Relaxed) && crate::system::in_game() {
                        return CallNextHookEx(std::ptr::null_mut(), code, wparam, lparam);
                    }
                    if !SWALLOWING.swap(true, Relaxed) {
                        if let Some(f) = ON_PRESS.get() {
                            f();
                        }
                    }
                    return 1; // la touche n'atteint pas l'application active
                }
            } else if SWALLOWING.swap(false, Relaxed) {
                return 1;
            }
        }
    }
    CallNextHookEx(std::ptr::null_mut(), code, wparam, lparam)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lecture_des_combinaisons() {
        assert_eq!(parse("shift+z"), Some((SHIFT, 0x5A)));
        assert_eq!(parse("Ctrl + Alt + F5"), Some((CTRL | ALT, 0x74)));
        assert_eq!(parse("z"), None);
        assert_eq!(parse("ctrl+?"), None);
        for combo in ["ctrl+alt+shift+v", "windows+f12", "alt+page up", "shift+7"] {
            let (m, k) = parse(combo).unwrap();
            assert_eq!(name(m, k).as_deref(), Some(combo));
        }
        assert_eq!(name(0, 0x41), None);
        assert_eq!(labels("ctrl+space"), ["Ctrl", "Espace"]);
    }
}
