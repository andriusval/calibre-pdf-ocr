# PDF Oxide Calibre Plugin

Calibre InputFormatPlugin that converts PDFs to EPUB/MOBI/AZW3 using [pdf_oxide](https://github.com/yfedoseev/pdf_oxide) with optional language-aware OCR for scanned documents.

## Features

- **Fast text extraction** — Rust-based pdf_oxide library
- **Smart paragraph reconstruction** — groups spans into lines and paragraphs by coordinates, removes page numbers, joins hyphenated words, merges fragmented formatting tags
- **Heading detection** — font size analysis produces `<h1>`/`<h2>`/`<h3>` tags
- **OCR fallback** — PaddleOCR models via ONNX Runtime for scanned/image-only PDFs
- **Language-aware OCR** — automatically selects OCR model from book metadata (30+ languages)
- **Lazy loading** — nothing heavy runs at Calibre startup; the wheel is unpacked, pdf_oxide imported and OCR models downloaded only on the first conversion
- **Uses Calibre's onnxruntime** — no onnxruntime is bundled; OCR runs on the onnxruntime that ships with Calibre (`app/bin/onnxruntime.dll` on Windows)
- **GUI options panel** — conversion settings available in Calibre's Convert dialog

## Installation

```
python3 build.py          # -> dist/calibre-pdf-oxide-<version>.zip
./install.sh              # into the portable Calibre (Calibre must be closed)
```

Or via GUI: **Preferences > Plugins > Load plugin from file**.

OCR models (~5-8 MB per language) are downloaded automatically on first use from HuggingFace.

## Conversion Options

Available via CLI (`ebook-convert input.pdf output.epub --pdf-oxide-*`) and in the GUI conversion dialog:

| Option | Default | Description |
|--------|---------|-------------|
| `--pdf-oxide-images` | `none` | `none` = no images (fastest), `embed` = base64 inline, `extract` = separate files |
| `--pdf-oxide-detect-headings` | `true` | Detect headings from font size |
| `--pdf-oxide-force-ocr` | `true` | Force OCR even if text layer exists |
| `--pdf-oxide-page-by-page` | `true` | Process one page at a time (saves RAM on large PDFs) |

## How It Works

### Conversion flow

1. **Plugin load** (`__init__.py`) — only the plugin class and options; no imports of pdf_oxide, Qt or onnxruntime
2. **First conversion** (`deps.py`) — picks the wheel for the current platform from `wheels/`, extracts it to `pdf_oxide_deps/<wheel-name>/` (versioned, atomic), loads Calibre's onnxruntime by full path, then imports `pdf_oxide`
3. **Detect text** (`converter.py`) — samples pages to check if extractable text layer exists
4. **Extract** — `doc.to_html()` for text PDFs, `doc.extract_text_ocr()` for scanned (OCR models downloaded on first OCR use)
5. **Post-process** (`cleanup.py`) — rebuilds HTML from raw text spans:
   - Groups spans into lines by Y coordinate (1.5pt tolerance)
   - Groups lines into paragraphs by indentation and vertical gaps
   - Removes page numbers (including spaced digits like "2 0 0")
   - Joins hyphenated words across lines (soft-hyphen)
   - Merges consecutive same-style spans (`<em>a </em><em>b</em>` -> `<em>a b</em>`)
   - Detects headings by font size relative to body text
6. **Output** -> HTML + OPF manifest -> Calibre pipeline -> EPUB/MOBI/AZW3

### onnxruntime

pdf_oxide's OCR uses the Rust `ort` crate (2.0.0-rc.11, ORT C API v23). The
Windows `pdf_oxide.pyd` imports `onnxruntime.dll` dynamically, and the ORT C
API is backward compatible, so Calibre's own onnxruntime (1.30.0 in Calibre
9.x, used for its TTS and grammar checker) works. Verified on Calibre 9.19
portable: OCR of a Lithuanian PDF page loads
`Calibre\app\bin\onnxruntime.dll`.

### OCR language support

Language is auto-detected from book metadata. The plugin maps ISO 639-1 codes to PaddleOCR models:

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
calibre-pdf-oxide-<version>.zip
├── __init__.py                 # Plugin class + options (cheap to import)
├── deps.py                     # Lazy: wheel install, Calibre onnxruntime preload, OCR model download
├── converter.py                # Conversion logic: text detection, OCR, HTML extraction
├── cleanup.py                  # Span-based paragraph reconstruction and HTML cleanup
├── pdf_oxide_converter.py      # GUI widget for the Convert dialog (PluginWidget)
└── wheels/pdf_oxide-*.whl      # One wheel per platform (cp38-abi3, OCR feature)
```

### Key paths at runtime

| Path | Purpose |
|------|---------|
| `{calibre_config}/plugins/pdf_oxide_deps/<wheel-name>/` | Extracted wheel |
| `{calibre_config}/plugins/pdf_oxide_deps/ocr_models/det.onnx` | Detection model |
| `{calibre_config}/plugins/pdf_oxide_deps/ocr_models/{lang}/` | Per-language rec.onnx + dict.txt |

Old unversioned `pdf_oxide_deps/pdf_oxide/` from plugin 1.5 is no longer used and can be deleted.

## Building from Source

### Prerequisites (Windows)

```powershell
winget install Rustlang.Rustup
pip install maturin
```

### Download ONNX Runtime (build time only — needed to link, not shipped)

```powershell
Invoke-WebRequest -Uri "https://github.com/microsoft/onnxruntime/releases/download/v1.23.0/onnxruntime-win-x64-1.23.0.zip" -OutFile "$env:TEMP\ort.zip"
Expand-Archive "$env:TEMP\ort.zip" -DestinationPath "$env:TEMP\ort" -Force
```

### Build the wheel

```powershell
git clone https://github.com/yfedoseev/pdf_oxide
cd pdf_oxide
$env:ORT_LIB_LOCATION = "$env:TEMP\ort\onnxruntime-win-x64-1.23.0\lib"
cargo clean
maturin build --release --features python,ocr
```

Output: `target/wheels/pdf_oxide-X.X.X-cp38-abi3-win_amd64.whl`

### Build for Linux

```bash
wget https://github.com/microsoft/onnxruntime/releases/download/v1.23.0/onnxruntime-linux-x64-1.23.0.tgz
tar xzf onnxruntime-linux-x64-1.23.0.tgz
export ORT_LIB_LOCATION=$(pwd)/onnxruntime-linux-x64-1.23.0/lib
export ORT_PREFER_DYNAMIC_LINK=1
cd pdf_oxide
cargo build --release -p pdf_oxide_cli --features pdf_oxide/ocr
```

### Platforms

Only the Windows wheel is bundled so far. For macOS/Linux, build a wheel with
`maturin build --release --features python,ocr` linked dynamically against
onnxruntime (`ORT_PREFER_DYNAMIC_LINK=1`) and put it in `wheels/`; `deps.py`
selects it by platform tag and preloads Calibre's `libonnxruntime` before
importing. Not yet tested on those platforms.

## Known Issues

- **MemoryError on large PDFs** — use `--pdf-oxide-images=none` and `--pdf-oxide-page-by-page` (both are defaults).

## License

MIT
