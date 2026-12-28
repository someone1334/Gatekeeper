fn main() {
    if std::env::var_os("CARGO_FEATURE_TESSERACT").is_none() {
        return;
    }
    if let Err(error) = pkg_config::Config::new()
        .atleast_version("5.0")
        .probe("tesseract")
    {
        panic!("Tesseract 5 development files are required: {error}");
    }
}
