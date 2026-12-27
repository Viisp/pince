//! La liste affichée : une ligne n'est préparée que lorsqu'elle apparaît à l'écran.
use crate::store::{self, Item};
use crate::Row;
use slint::{Image, Model, ModelNotify, ModelTracker};
use std::cell::RefCell;
use std::collections::HashMap;
use std::path::Path;

#[derive(Default)]
pub struct Items {
    items: RefCell<Vec<Item>>,
    thumbs: RefCell<HashMap<i64, Option<Image>>>,
    notify: ModelNotify,
}

impl Items {
    pub fn set(&self, items: Vec<Item>) {
        *self.items.borrow_mut() = items;
        self.notify.reset();
    }
    pub fn get(&self, row: i32) -> Option<Item> {
        self.items.borrow().get(usize::try_from(row).ok()?).cloned()
    }
    pub fn position(&self, id: i64) -> Option<usize> {
        self.items.borrow().iter().position(|i| i.id == id)
    }
    /// Fermé, le panneau ne garde pas la liste en mémoire, et peu de miniatures.
    pub fn release(&self) {
        if self.thumbs.borrow().len() > 60 {
            self.thumbs.borrow_mut().clear();
        }
        self.set(Vec::new());
    }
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

fn load(path: &Path) -> Option<image::DynamicImage> {
    image::load_from_memory_with_format(&std::fs::read(path).ok()?, image::ImageFormat::Png).ok()
}

fn to_slint(img: image::DynamicImage) -> Image {
    let img = img.into_rgba8();
    Image::from_rgba8(slint::SharedPixelBuffer::clone_from_slice(img.as_raw(), img.width(), img.height()))
}

/// Miniature 72 × 72, gardée à côté de l'image pour ne pas relire la grande à chaque ouverture.
fn thumbnail(path: &Path) -> Option<Image> {
    let mini = store::thumb_path(path);
    load(&mini)
        .or_else(|| {
            let small = load(path)?.resize_to_fill(72, 72, image::imageops::FilterType::Triangle);
            small.save_with_format(&mini, image::ImageFormat::Png).ok();
            Some(small)
        })
        .map(to_slint)
}

/// L'image pour l'aperçu, réduite si elle est plus grande que nécessaire.
pub fn picture(path: &Path) -> Option<Image> {
    let img = load(path)?;
    let big = img.width() > 1400 || img.height() > 1400;
    Some(to_slint(if big { img.resize(1400, 1400, image::imageops::FilterType::Triangle) } else { img }))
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

pub fn title_of(it: &Item) -> String {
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

pub fn meta_of(it: &Item) -> String {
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
