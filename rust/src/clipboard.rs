//! Lire et écrire le presse-papiers de Windows (texte, mise en forme, fichiers, images).
use crate::store::Content;
use image::ImageFormat;
use std::io::Cursor;
use std::path::Path;
use windows_sys::Win32::Foundation::{GlobalFree, HWND};
use windows_sys::Win32::System::DataExchange::*;
use windows_sys::Win32::System::Memory::*;
use windows_sys::Win32::UI::Shell::{DragQueryFileW, DROPFILES};

const CF_DIB: u32 = 8;
const CF_UNICODETEXT: u32 = 13;
const CF_HDROP: u32 = 15;
const MAX_TEXT: usize = 2_000_000;
const MAX_HTML: usize = 300_000;
/// Posé par Pince (et par l'essai) sur ce qu'ils copient eux-mêmes : la capture l'ignore, des deux côtés.
const MARKER: &str = "application/x-pince";

pub fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}

fn format(name: &str) -> u32 {
    unsafe { RegisterClipboardFormatW(wide(name).as_ptr()) }
}

/// Presse-papiers ouvert, refermé tout seul.
struct Open;
impl Open {
    fn new(hwnd: HWND) -> Option<Self> {
        for _ in 0..20 {
            if unsafe { OpenClipboard(hwnd) } != 0 {
                return Some(Self);
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        None
    }
}
impl Drop for Open {
    fn drop(&mut self) {
        unsafe { CloseClipboard() };
    }
}

fn has(fmt: u32) -> bool {
    unsafe { IsClipboardFormatAvailable(fmt) != 0 }
}

fn bytes(_open: &Open, fmt: u32) -> Option<Vec<u8>> {
    unsafe {
        let h = GetClipboardData(fmt);
        if h.is_null() {
            return None;
        }
        let p = GlobalLock(h) as *const u8;
        if p.is_null() {
            return None;
        }
        let v = std::slice::from_raw_parts(p, GlobalSize(h)).to_vec();
        GlobalUnlock(h);
        Some(v)
    }
}

pub enum Read {
    Content(Content),
    /// PNG prêt à écrire, largeur, hauteur
    Image(Vec<u8>, u32, u32),
}

/// Lit ce qui vient d'être copié. Rien si c'est nous, ou si l'application demande de ne pas garder.
pub fn read(hwnd: HWND, ignore_sensitive: bool, keep_images: bool) -> Option<Read> {
    let open = Open::new(hwnd)?;
    if has(format(MARKER)) {
        return None;
    }
    if ignore_sensitive {
        if has(format("ExcludeClipboardContentFromMonitorProcessing")) {
            return None;
        }
        let history = format("CanIncludeInClipboardHistory");
        if has(history) && bytes(&open, history).is_some_and(|b| b.len() >= 4 && b[..4] == [0; 4]) {
            return None;
        }
    }
    if has(CF_HDROP) {
        let files = unsafe {
            let h = GetClipboardData(CF_HDROP);
            let n = if h.is_null() { 0 } else { DragQueryFileW(h, u32::MAX, std::ptr::null_mut(), 0) };
            (0..n)
                .map(|i| {
                    let len = DragQueryFileW(h, i, std::ptr::null_mut(), 0) as usize;
                    let mut buf = vec![0u16; len + 1];
                    DragQueryFileW(h, i, buf.as_mut_ptr(), len as u32 + 1);
                    String::from_utf16_lossy(&buf[..len])
                })
                .collect::<Vec<_>>()
        };
        if !files.is_empty() {
            return Some(Read::Content(Content::Files(files)));
        }
    }
    // texte avant image : un tableau copié depuis Excel fournit les deux
    if let Some(raw) = has(CF_UNICODETEXT).then(|| bytes(&open, CF_UNICODETEXT)).flatten() {
        let units: Vec<u16> =
            raw.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).take_while(|&u| u != 0).collect();
        let text = String::from_utf16_lossy(&units).replace("\r\n", "\n");
        if !text.trim().is_empty() {
            let html = format("HTML Format");
            let html = if has(html) { bytes(&open, html).map(|b| parse_html(&b)).unwrap_or_default() } else { String::new() };
            return Some(Read::Content(Content::Text {
                text: if text.len() > MAX_TEXT { text.chars().take(MAX_TEXT).collect() } else { text },
                html: if html.len() > MAX_HTML { String::new() } else { html },
            }));
        }
    }
    if !keep_images {
        return None;
    }
    let png = format("PNG");
    let png = if has(png) { bytes(&open, png) } else { None };
    let dib = if png.is_none() && has(CF_DIB) { bytes(&open, CF_DIB) } else { None };
    drop(open); // la conversion peut être longue : on libère le presse-papiers avant
    if let Some(png) = png {
        // la zone mémoire peut être plus grande que le fichier : on coupe après le dernier bloc
        let end = png.windows(4).rposition(|w| w == b"IEND").map_or(png.len(), |i| (i + 8).min(png.len()));
        let png = png[..end].to_vec();
        let (w, h) = image::ImageReader::with_format(Cursor::new(&png), ImageFormat::Png).into_dimensions().ok()?;
        return Some(Read::Image(png, w, h));
    }
    let dib = dib?;
    let decoder = image::codecs::bmp::BmpDecoder::new_without_file_header(Cursor::new(&dib)).ok()?;
    let img = image::DynamicImage::from_decoder(decoder).ok()?;
    let mut out = Vec::new();
    img.write_to(&mut Cursor::new(&mut out), ImageFormat::Png).ok()?;
    Some(Read::Image(out, img.width(), img.height()))
}

/// Met un contenu sur le presse-papiers. Rien n'est effacé si on n'a rien à y mettre.
pub fn write(hwnd: HWND, content: &Content, plain: bool) -> bool {
    let mut data: Vec<(u32, Vec<u8>)> = vec![(format(MARKER), b"1".to_vec())];
    match content {
        Content::Text { text, html } => {
            let text = text.replace("\r\n", "\n").replace('\n', "\r\n");
            data.push((CF_UNICODETEXT, wide(&text).iter().flat_map(|u| u.to_le_bytes()).collect()));
            if !plain && !html.is_empty() {
                data.push((format("HTML Format"), build_html(html)));
            }
        }
        Content::Files(files) => data.push((CF_HDROP, drop_files(files))),
        Content::Image(path) => match image_formats(path) {
            Some((png, dib)) => data.extend([(format("PNG"), png), (CF_DIB, dib)]),
            None => return false,
        },
    }
    let Some(_open) = Open::new(hwnd) else { return false };
    unsafe {
        if EmptyClipboard() == 0 {
            return false;
        }
        data.iter().skip(1).chain(data.first()).fold(true, |ok, (fmt, b)| {
            let h = GlobalAlloc(GMEM_MOVEABLE, b.len());
            if h.is_null() {
                return false;
            }
            std::ptr::copy_nonoverlapping(b.as_ptr(), GlobalLock(h) as *mut u8, b.len());
            GlobalUnlock(h);
            if SetClipboardData(*fmt, h).is_null() {
                GlobalFree(h);
                return false;
            }
            ok
        })
    }
}

fn drop_files(files: &[String]) -> Vec<u8> {
    let head = std::mem::size_of::<DROPFILES>();
    let mut v = vec![0u8; head];
    v[0] = head as u8; // pFiles : les noms suivent l'en-tête
    v[head - 4] = 1; // fWide
    for f in files {
        v.extend(wide(f).iter().flat_map(|u| u.to_le_bytes()));
    }
    v.extend([0, 0]);
    v
}

fn image_formats(path: &Path) -> Option<(Vec<u8>, Vec<u8>)> {
    let png = std::fs::read(path).ok()?;
    let img = image::load_from_memory_with_format(&png, ImageFormat::Png).ok()?.into_rgba8();
    let (w, h) = img.dimensions();
    let mut dib = Vec::with_capacity(40 + (w * h * 4) as usize);
    dib.extend(40u32.to_le_bytes());
    dib.extend((w as i32).to_le_bytes());
    dib.extend((h as i32).to_le_bytes());
    dib.extend(1u16.to_le_bytes());
    dib.extend(32u16.to_le_bytes());
    dib.extend([0u8; 4]); // BI_RGB
    dib.extend((w * h * 4).to_le_bytes());
    dib.extend([0u8; 16]);
    for row in img.rows().rev() {
        for p in row {
            dib.extend([p[2], p[1], p[0], p[3]]);
        }
    }
    Some((png, dib))
}

/// Extrait le HTML du format « HTML Format » (en-tête avec des positions en octets).
fn parse_html(raw: &[u8]) -> String {
    let end = raw.iter().position(|&b| b == 0).unwrap_or(raw.len());
    let raw = &raw[..end];
    let head = String::from_utf8_lossy(&raw[..raw.len().min(400)]).into_owned();
    let pos = |key: &str| {
        let s = &head[head.find(key)? + key.len()..];
        s.split(|c: char| !c.is_ascii_digit()).next()?.parse::<usize>().ok()
    };
    let range = pos("StartHTML:").zip(pos("EndHTML:")).or_else(|| pos("StartFragment:").zip(pos("EndFragment:")));
    let Some(html) = range.and_then(|(a, b)| raw.get(a..b.min(raw.len()))) else { return String::new() };
    String::from_utf8_lossy(html).replace("<!--StartFragment-->", "").replace("<!--EndFragment-->", "")
}

fn build_html(html: &str) -> Vec<u8> {
    const START: &str = "<!--StartFragment-->";
    const END: &str = "<!--EndFragment-->";
    let low = html.to_ascii_lowercase();
    let body = low.find("<body").and_then(|i| low[i..].find('>').map(|j| i + j + 1));
    let doc = match body {
        Some(a) => {
            let b = low.rfind("</body").filter(|&b| b >= a).unwrap_or(html.len());
            format!("{}{START}{}{END}{}", &html[..a], &html[a..b], &html[b..])
        }
        None => format!("<html><body>{START}{html}{END}</body></html>"),
    };
    let head = |a: usize, b: usize, c: usize, d: usize| {
        format!("Version:0.9\r\nStartHTML:{a:010}\r\nEndHTML:{b:010}\r\nStartFragment:{c:010}\r\nEndFragment:{d:010}\r\n")
    };
    let n = head(0, 0, 0, 0).len();
    let (a, b) = (doc.find(START).unwrap() + START.len(), doc.rfind(END).unwrap());
    let mut out = (head(n, n + doc.len(), n + a, n + b) + &doc).into_bytes();
    out.push(0);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn html_aller_retour() {
        for html in ["<b>été</b>", "<html><body lang=fr><i>œuf</i></body></html>"] {
            let raw = build_html(html);
            let s = String::from_utf8_lossy(&raw).into_owned();
            let get = |k: &str| s[s.find(k).unwrap() + k.len()..][..10].parse::<usize>().unwrap();
            let frag = String::from_utf8_lossy(&raw[get("StartFragment:")..get("EndFragment:")]).into_owned();
            assert!(html.contains(&frag) && frag.starts_with('<'));
            assert!(parse_html(&raw).contains(html));
        }
    }

    #[test]
    fn vrai_presse_papiers() {
        use windows_sys::Win32::UI::WindowsAndMessaging::*;
        let class = wide("STATIC");
        let hwnd = unsafe {
            CreateWindowExW(0, class.as_ptr(), std::ptr::null(), 0, 0, 0, 0, 0, std::ptr::null_mut(),
                std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null())
        };
        let png = std::env::temp_dir().join("pince-rust-test.png");
        image::RgbaImage::from_fn(5, 3, |x, y| image::Rgba([x as u8 * 40, y as u8 * 80, 7, 255])).save(&png).unwrap();
        let text = Content::Text { text: "été\nligne 2".into(), html: "<b>été</b>".into() };
        let files = Content::Files(vec!["C:\\a b\\é.txt".into(), "D:\\x".into()]);
        for c in [&text, &files, &Content::Image(png)] {
            assert!(write(hwnd, c, false));
            assert!(read(hwnd, true, true).is_none(), "notre propre copie doit être ignorée");
            // même contenu sans la marque, comme si une autre application l'avait posé
            let open = Open::new(hwnd).unwrap();
            let all: Vec<_> = [CF_UNICODETEXT, format("HTML Format"), CF_HDROP, CF_DIB]
                .into_iter().filter(|&f| has(f)).map(|f| (f, bytes(&open, f).unwrap())).collect();
            unsafe {
                EmptyClipboard();
                for (f, b) in all {
                    let h = GlobalAlloc(GMEM_MOVEABLE, b.len());
                    std::ptr::copy_nonoverlapping(b.as_ptr(), GlobalLock(h) as *mut u8, b.len());
                    GlobalUnlock(h);
                    SetClipboardData(f, h);
                }
            }
            drop(open);
            match (c, read(hwnd, true, true).unwrap()) {
                (Content::Image(p), Read::Image(got, 5, 3)) => {
                    assert_eq!(image::load_from_memory(&got).unwrap().to_rgb8(), image::open(p).unwrap().to_rgb8())
                }
                (Content::Files(_), Read::Content(got)) => assert_eq!(&got, c),
                (Content::Text { text, .. }, Read::Content(Content::Text { text: t, html })) => {
                    assert_eq!(&t, text);
                    assert!(html.contains("<b>été</b>"));
                }
                _ => panic!("mauvais type relu"),
            }
        }
    }
}
