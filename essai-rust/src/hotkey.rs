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
static ON_PRESS: OnceLock<fn()> = OnceLock::new();

/// « ctrl+alt+z » -> (modificateurs, code de touche).
pub fn parse(combo: &str) -> Option<(u32, u32)> {
    let (mut mods, mut key) = (0, None);
    for token in combo.to_lowercase().split('+').map(str::trim) {
        match token {
            "alt" => mods |= ALT,
            "ctrl" => mods |= CTRL,
            "shift" | "maj" => mods |= SHIFT,
            "windows" | "win" => mods |= WIN,
            "space" => key = Some(VK_SPACE as u32),
            t if t.len() == 1 && t.as_bytes()[0].is_ascii_alphanumeric() => {
                key = Some(t.as_bytes()[0].to_ascii_uppercase() as u32)
            }
            t => key = Some(0x6F + t.strip_prefix('f')?.parse::<u32>().ok().filter(|n| (1..=24).contains(n))?),
        }
    }
    key.filter(|_| mods != 0).map(|k| (mods, k))
}

/// `accept_injected` : seulement pour les tests, qui simulent les touches.
pub fn start(combo: &str, accept_injected: bool, quiet_in_games: bool, on_press: fn()) -> bool {
    let Some((mods, key)) = parse(combo) else { return false };
    MODS.store(mods, Relaxed);
    KEY.store(key, Relaxed);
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
        if kb.vkCode == KEY.load(Relaxed) && !injected {
            if matches!(wparam as u32, WM_KEYDOWN | WM_SYSKEYDOWN) {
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
    }
}
