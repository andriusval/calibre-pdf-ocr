# PDF OCR Converter for calibre

Calibre PDF input plugin that converts PDFs — including scanned, image-only ones — to EPUB/MOBI/AZW3. Text extraction and OCR are built on [PDFOxide](https://github.com/yfedoseev/pdf_oxide); OCR runs on the ONNX Runtime that ships with calibre, so nothing else has to be installed.

## Features

- **Fast text extraction** — Rust-based PDFOxide library
- **OCR fallback** — PaddleOCR models via ONNX Runtime for scanned/image-only PDFs
- **Language-aware OCR** — automatically selects OCR model from book metadata (30+ languages)
- **Lazy loading** — nothing heavy runs at Calibre startup; the wheel is unpacked, pdf_oxide imported and OCR models downloaded only on the first conversion
- **Uses Calibre's onnxruntime** — no onnxruntime is bundled; OCR runs on the onnxruntime that ships with Calibre (`app/bin/onnxruntime.dll` on Windows)
- **GUI options panel** — conversion settings available in Calibre's Convert dialog

## Installation

```
python3 build.py          # -> dist/calibre-pdf-ocr-<version>.zip (all platforms)
./install.sh              # into the portable Calibre (Calibre must be closed)
```

Or via GUI: **Preferences > Plugins > Load plugin from file**.

The first conversion downloads the pdf_oxide wheel (about 11 MB) from PyPI. OCR models (~5-8 MB per language) download from HuggingFace on first OCR use.

## Conversion Options

Available via CLI (`ebook-convert input.pdf output.epub --pdf-ocr-*`) and in the GUI conversion dialog:

| Option | Default | Description |
|--------|---------|-------------|
| `--pdf-ocr-images` | `none` | `none` = no images (fastest), `embed` = base64 inline, `extract` = separate files |
| `--pdf-ocr-detect-headings` | `false` | Detect headings from font size (pdf_oxide 0.3.78 over-detects, so off) |
| `--pdf-ocr-force-ocr` | `false` | Force OCR even if text layer exists (OCR is used automatically when there is none) |
| `--pdf-ocr-language` | `auto` | OCR model: `auto` selects it from the book language; or `latin`, `english`, `eslav`, `greek`, `arabic`, `chinese`, `korean`, `hindi`, `tamil`, `telugu`, `thai` |
| `--pdf-ocr-page-by-page` | `false` | Process one page at a time (less RAM, but paragraphs are split at page breaks) |

## How It Works

### Conversion flow

1. **Plugin load** (`__init__.py`) — only the plugin class and options; no imports of pdf_oxide, Qt or onnxruntime
2. **First conversion** (`deps.py`) — picks the wheel for this platform from `wheels.json`, downloads it from PyPI and extracts it to `pdf_ocr_deps/<wheel-name>/` (versioned, atomic). Then it loads Calibre's onnxruntime by full path and imports `pdf_oxide`. A lock file lets only one process extract the wheel.
3. **Detect text** (`converter.py`) — samples pages to check if extractable text layer exists
4. **Extract** — `doc.to_html_all()` for text PDFs (no post-processing), `doc.extract_text_ocr()` per page for scanned ones (OCR models downloaded on first OCR use). The log shows each page that OCR cannot read, and the book skips that page. If OCR is necessary but not available, the conversion stops with an error instead of an empty book.
5. **Output** -> HTML + OPF manifest -> Calibre pipeline -> EPUB/MOBI/AZW3

### onnxruntime

pdf_oxide 0.3.78 uses the Rust `ort` crate (2.0.0-rc.13) with `load-dynamic`:
the wheel has no link-time dependency on onnxruntime and loads the library
named by `ORT_DYLIB_PATH`. `deps.py` sets it to Calibre's own onnxruntime
(1.30.0 in Calibre 9.x, used for its TTS and grammar checker). Verified on
Calibre 9.19 portable (Windows): OCR runs on `Calibre\app\bin\onnxruntime.dll`.

### OCR language support

By default the language comes from the book metadata. When the book has no language, OCR uses the `latin` model, which also reads English text. The **OCR language** setting in the Convert dialog (`--pdf-ocr-language`) selects a model directly. The plugin maps ISO 639-1 codes to PaddleOCR models:

| Languages | OCR Model |
|-----------|-----------|
| Lithuanian, Latvian, Estonian, Polish, Czech, German, French, Spanish, Italian, Portuguese, Dutch, Swedish, Danish, Norwegian, Finnish, Turkish, Vietnamese, etc. | `latin` |
| English | `english` |
| Russian, Ukrainian, Bulgarian, Serbian, Belarusian | `eslav` |
| Chinese | `chinese` |
| Korean | `korean` |
| Arabic | `arabic` |
| Greek | `greek` |
| Hindi, Tamil, Telugu, Thai | dedicated models |

Models are downloaded on-demand from HuggingFace (~8 MB per language).

## File Structure

```
calibre-pdf-ocr-<version>.zip
├── __init__.py                 # Plugin class + options (cheap to import)
├── deps.py                     # Lazy: wheel install, Calibre onnxruntime preload, OCR model download
├── converter.py                # Conversion logic: text detection, OCR, HTML extraction
├── pdf_ocr_converter.py        # GUI widget for the Convert dialog (PluginWidget)
├── wheels.json                 # PyPI URL and SHA-256 of the pdf_oxide wheel for each platform
├── LICENSE-MIT, LICENSE-APACHE
└── THIRD_PARTY_NOTICES.md
```

### Key paths at runtime

| Path | Purpose |
|------|---------|
| `{calibre_config}/plugins/pdf_ocr_deps/<wheel-name>/` | Extracted wheel |
| `{calibre_config}/plugins/pdf_ocr_deps/downloads/` | Wheel download (deleted after extraction) |
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/det.onnx` | Detection model |
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/{lang}/` | Per-language rec.onnx + dict.txt |

Up to 1.7.0 the plugin was called "PDF Oxide Converter" and used `pdf_oxide_deps/`; that directory can be deleted (copy `ocr_models/` over to skip re-downloading). `install.sh` moves the old `PDF Oxide Converter.zip` aside.

## Building from Source

The plugin does not need a Rust build. One zip serves Windows, Linux and macOS.
The zip has no wheel. `wheels.json` gives the URL and the SHA-256 of the official
pdf_oxide wheels on PyPI. The PyPI wheels have the `ocr` feature, and `ort` uses
`load-dynamic`.

| Platform | Wheel |
|----------|-------|
| Windows x64 | `win_amd64` |
| Linux x64, arm64 | `manylinux_2_28_x86_64`, `manylinux_2_28_aarch64` |
| macOS Intel, Apple silicon | `macosx_10_12_x86_64`, `macosx_11_0_arm64` |

On the first conversion, `deps.py` selects the wheel for the OS and the CPU
architecture of the Calibre process. It downloads the wheel from
`files.pythonhosted.org`, checks the SHA-256 and extracts the wheel. Thus the
first conversion needs a network connection, also for a PDF with a text layer.

To change the pdf_oxide version, update `wheels.json` from
`https://pypi.org/pypi/pdf-oxide/<version>/json` and bump the plugin version.
If PyPI has no wheel for a platform, add a GitHub Actions job that builds it with
`maturin build --release --features python,ocr`. Do not build wheels locally.

We tested only Windows with calibre. The Linux x86_64 wheel imports with OCR
support, but we did not test a full conversion on Linux and macOS yet.

## Known Issues

- **MemoryError on large PDFs** — use `--pdf-ocr-images=none` (default) and `--pdf-ocr-page-by-page`.
- **Lithuanian and other diacritics in OCR** — the PP-OCRv5 latin model often drops them (ą→a, ė→è, ų→y); measured CER ~5 % on Lithuanian book pages.

## License

Licensed under either of [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at
your option — the same terms as PDFOxide. Third-party components and their
licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

"PDFOxide" and "pdf_oxide" are trademarks of Yury Fedoseev. This plugin is
built on PDFOxide and is not affiliated with or endorsed by the PDFOxide
project.
