fn main() {
    let cfg = slint_build::CompilerConfiguration::new().with_style("fluent-dark".into());
    slint_build::compile_with_config("ui/popup.slint", cfg).unwrap();
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon_with_id("ui/icon.ico", "1");
        res.set("ProductName", "Pince Rust (essai)");
        res.set("FileDescription", "Pince Rust (essai)");
        res.compile().unwrap();
    }
}
