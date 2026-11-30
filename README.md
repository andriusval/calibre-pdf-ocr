# PDF OCR Converter for calibre

calibre's own PDF Input with OCR for scanned PDFs. A PDF with a text layer goes through calibre's normal PDF conversion, so the result is the same as without the plugin. A scanned PDF without a text layer goes to OCR, and calibre's own reflow then makes the paragraphs from the OCR lines. The OCR runs during the conversion (for example PDF to EPUB); the PDF in the library does not change.

## Features

- **calibre's PDF conversion for text PDFs** — the plugin class is a subclass of calibre's `PDFInput`, so it has the same options, conversion and later steps.
- **Two OCR engines** — Tesseract (the default, best accuracy for Latin-script languages, with the `tessdata_fast` or `tessdata_best` models) or PDFOxide with PaddleOCR models and calibre's ONNX Runtime (better for non-Latin scripts).
- **Little to install** — on Windows, the plugin downloads a portable Tesseract if Tesseract 5.5 or newer is not installed. On macOS and Linux, you install Tesseract with the package manager. The plugin downloads the language models itself, so no language packages are necessary.
- **Paragraphs, not lines** — the plugin puts the text of all pages at the same margin and indent, and gives the lines few type sizes, so calibre joins the lines of each paragraph.
- **Force OCR** — for a PDF with a bad text layer. With Tesseract, the text layer only fills lines that Tesseract did not read and repairs some OCR words.
- **Word repairs after OCR** — with an installed spelling dictionary: paragraphs split inside a sentence, words split at a line end, merged words. Only clear cases change.
- **Optional autocorrect** — with the spelling dictionary of the OCR language, recommended for PDFOxide.
- **Quality check in the log** — paragraphs that end inside a sentence, unknown words, and advice when a number is bad.
- **Language-aware** — the book language selects the OCR model and the dictionary; the Convert dialog can set another language.
- **Lazy loading** — nothing heavy runs at calibre startup; programs and models download only for the first OCR, each pinned with a SHA-256.

## Installation

```
python3 build.py          # -> dist/calibre-pdf-ocr-<version>.zip (all platforms)
CALIBRE_PLUGINS="/path/to/Calibre Settings/plugins" ./install.sh   # for development; calibre must be closed
```

Or via GUI: **Preferences > Plugins > Load plugin from file**.

The plugin needs calibre 7.18 or newer, the first version with ONNX Runtime for the PDFOxide engine. We tested it with calibre 9.19 on Windows and Linux.

We recommend calibre 9.20 or newer. Its PDF reflow joins the lines of a paragraph better, also in a PDF with a text layer, which goes to calibre's conversion. With calibre 9.19 and older, the plugin repairs only some of these paragraphs.

The first OCR downloads the pdf_oxide wheel (about 11 MB) from PyPI and the OCR models (~5-8 MB per language) from HuggingFace. PDFs with a text layer need no download.

## Conversion Options

The plugin has all options of calibre's PDF Input, with the same names and defaults (`--no-images`, `--unwrap-factor`, `--pdf-engine`, `--pdf-header-skip`, `--pdf-footer-skip`, `--pdf-header-regex`, `--pdf-footer-regex`). It adds these OCR options:

| Option | Default | Description |
|--------|---------|-------------|
| `--pdf-ocr-engine` | `tesseract` | `tesseract`: Tesseract with the `tessdata_fast` models, best accuracy for Latin-script languages. `tesseract_best`: Tesseract with the `tessdata_best` models, about 2.4 times slower in our test. `pdf_oxide`: better accuracy for non-Latin scripts, with PaddleOCR models. If Tesseract is not available, PDFOxide reads the pages (see "Tesseract engine"). |
| `--pdf-ocr-language` | `auto` | The OCR language as an ISO 639-1 code, for example `lt`, `de` or `ru`. `auto`: the language of the book. Tesseract uses the model of this language, PDFOxide the model of its script. The spelling correction uses the same language. |
| `--pdf-ocr-force-ocr` | `false` | Read the page images also when the PDF has a text layer. With Tesseract, the text layer only fills a line that Tesseract did not read. With PDFOxide it is **not available yet** for a PDF with a text layer, see below. |
| `--pdf-ocr-keep-illustrations` | `false` | For a searchable PDF without Force OCR: keep the illustrations. Slow, see "Searchable PDFs from OCR programs". |
| `--pdf-ocr-autocorrect` | `false` | Autocorrect the words with the spelling dictionary of the OCR language (see below). Recommended for PDFOxide. It works also for Tesseract and, without Force OCR, for the text layer of a searchable PDF. If calibre has no dictionary for the language, the plugin downloads it once. |

The plugin keeps its saved defaults under its own name (`pdf_ocr_input`). Thus defaults that you changed for calibre's PDF Input do not apply to it.

## How It Works

### Conversion flow

1. **Plugin load** (`__init__.py`) — only the plugin class and options; no imports of pdf_oxide, Qt or onnxruntime
2. **Check the text layer** (`converter.py`) — calibre's `pdftotext` reads the PDF. If at least half of the pages have 50 or more characters, the PDF has a text layer.
3. **Text layer** — `PDFInput.convert()` of calibre converts the PDF, and calibre continues as usual. pdf_oxide does not load.
4. **No text layer, Tesseract** (`tesseract.py`) — see "Tesseract engine" below.
5. **No text layer, PDFOxide** (`deps.py`) — the first OCR downloads the pdf_oxide wheel for this platform from PyPI (`requirements.txt`) and extracts it to `pdf_ocr_deps/<wheel-name>/`. A lock file lets only one process extract the wheel. Then `doc.extract_text_ocr()` reads each page. The log shows each page that OCR cannot read, and the book skips that page.
6. **OCR not available** — for a PDF without a text layer, the conversion stops with an error instead of an empty book.
7. **Force OCR and a text layer** — Tesseract reads the page images. The text layer fills the lines that Tesseract did not read and repairs some OCR words (see "Word repairs after OCR"). pdf_oxide 0.3.78 cannot OCR a page that has a text layer. It returns the text layer. When the page image does not cover the full page, it adds the OCR text after the text layer. Then the book has the text twice. pdf_oxide needs `extract_text_ocr_only` for this ([pdf_oxide #3335](https://github.com/yfedoseev/pdf_oxide/issues/3335)). Until then, with PDFOxide, a PDF with a text layer goes to calibre's conversion also with Force OCR, and the log shows a warning.
8. **Autocorrect** (`spellfix.py`) — off by default; `--pdf-ocr-autocorrect` turns it on for OCR text and for the OCR text layer of a searchable PDF, see below.
9. **Output** -> HTML + OPF manifest -> calibre pipeline -> EPUB/MOBI/AZW3

### Tesseract engine

| | Tesseract | PDFOxide |
|---|---|---|
| Install | Windows: nothing, the plugin downloads Tesseract 5.5 if no new Tesseract is installed. macOS and Linux: you install Tesseract. The plugin downloads the language model | Nothing: the plugin downloads it and uses calibre's ONNX Runtime |
| Errors on 65 Lithuanian pages (characters / words) | 4.8 % / 10.1 % | 9.8 % / 22.3 % |
| Marks such as ą, ė, į | Kept | Often lost; the spelling correction repairs a part |
| Paragraphs | calibre makes them from the line positions | Each page is one paragraph |
| Speed | About 0.6 s per page and CPU thread with `tessdata_fast` (1.5 s with `tessdata_best`), in a test with Tesseract 5.5.5 | About 2 s per page |
| Force OCR for a PDF with a text layer | Works | Not yet (pdf_oxide #3335) |
| Images in the book | No | No |

If the plugin does not find Tesseract, the option help, the Convert dialog and the conversion log show how to install it on your system. On Windows, the plugin downloads its own Tesseract when Tesseract 5.5 or newer is not installed (see below). On macOS and Linux, it downloads no program.

Tesseract is more accurate than PDFOxide on our test pages: on 65 pages of 14 Lithuanian books, converted with the plugin, the character error rate was 4.8 % with Tesseract (with the `tessdata_best` models, before the change to `tessdata_fast`) and 9.8 % with PDFOxide. The word error rate was 10.1 % and 22.3 %. The PDFOxide numbers include the spelling correction. Tesseract keeps the Lithuanian marks (ą, ė, į) much better. It is slower: about 4 s per page and CPU thread, against about 2 s.

- **Windows download.** If Tesseract 5.5 or newer is not installed, the plugin downloads a portable Tesseract once, about 40 MB, from the releases of [andriusval/tesseract](https://github.com/andriusval/tesseract/releases). `tesseract_bin.json` pins it with a SHA-256. The official Windows build of Tesseract makes it, with one added step that puts the files of the installer into a ZIP archive (branch `nsis-portable-zip`), because the official releases have only an installer. Older versions drop some text lines on each read: in a test book, Tesseract 5.3 and 5.4 lost 4 lines and 5.5.5 lost none. After the extraction, the plugin removes the files that OCR does not use (the training tools and their DLL files, the HTML documentation and the ScrollView files): the folder has about 47 MB instead of 98 MB. The license files stay.
- **Install Tesseract 4 or newer, best 5.5.** Windows: not necessary, see above; or the installer from the [Tesseract releases](https://github.com/tesseract-ocr/tesseract/releases). macOS: `brew install tesseract` (Homebrew has 5.5). Linux: `sudo apt install tesseract-ocr` (Debian, Ubuntu), `sudo dnf install tesseract` (Fedora) or `sudo pacman -S tesseract` (Arch). Ubuntu 24.04 has 5.3; for 5.5, use `conda install -c conda-forge tesseract` or a newer release of the distribution. You need no language packages (`tesseract-ocr-lit`, `tesseract-lang`): the plugin downloads the language models. The tool tip of the Tesseract engine and the status line of the Convert dialog give the same steps. The plugin finds it in PATH, in `C:\Program Files\Tesseract-OCR`, in `/opt/homebrew/bin` and in `/usr/local/bin`.
- **Language models.** The book language selects the model (`lt` → `lit`, `de` → `deu`, no language → `eng`). On the first OCR in a language, the plugin downloads the model from `tesseract-ocr/tessdata_fast`, or from `tesseract-ocr/tessdata_best` for the engine `tesseract_best`. `tessdata_fast.json` and `tessdata_best.json` pin each model to a commit and a SHA-256. On a test book of 364 pages with Tesseract 5.5.5, the fast models gave the same text as the best models (99.4 % of the words as in the ABBYY text layer) in about 0.6 s instead of 1.5 s per page and CPU thread. A book with poor scans can give other results. If the download fails, Tesseract uses its own installed model of the language, if it has one.
- **Pages.** calibre's `pdftoppm` renders each page at 300 DPI in gray, as a PGM file. A PGM file has no compression, so it is about three times faster than PNG. Up to eight pages run at the same time (the processor count minus one), each Tesseract run with one thread. On a 364-page book with Force OCR, the conversion took 96 s instead of 220 s with four runs and PNG files.
- **Reflow.** Tesseract gives each text line with its position (TSV output). The plugin writes the lines as the XML of pdftohtml, and calibre's PDF engine reflows them, as for a PDF with a text layer. Thus the book gets paragraphs, header and footer removal and the join of split words. The plugin puts the text of all pages at the same margin and the same paragraph indent, because a scan moves the text a little on each page. Without this, calibre does not join the lines of a paragraph. A cover or a map with text near the bottom edge is fitted to the usual text area, so that calibre does not start a new page after each page. The lines of a block quote become body text, so that calibre joins them.
- **Type sizes.** A printed book uses few type sizes. The plugin gives all lines of usual height the body size, small lines one small size, and headings at most three sizes. A line between two body lines is body text. Thus marks and descenders do not make false headings, and the book gets few styles.
- **Lost lines.** Tesseract sometimes does not read one line of a text block. A gap of about two lines between two lines of body text shows this, and the plugin reads that band of the page again.
- **Text layer lines.** With Force OCR on a PDF with a text layer, a text layer line between OCR lines, where Tesseract found no line, goes into the OCR text, for example an underlined heading. Pages where Tesseract found no text get nothing from the text layer. OCR marks inside that line are removed.
- **Word repairs after OCR** (`layerfix.py`). After OCR with either engine, the plugin repairs words in the book with an installed spelling dictionary. It does not download a dictionary for this; only autocorrect does.
  - **Paragraphs split inside a sentence.** calibre's reflow can end a paragraph inside a sentence, often at a page break. A paragraph that ends with a hyphen, or a paragraph of 120 characters or more that ends with a letter or a comma, joins the next paragraph if that one starts with a lower-case letter. Short lines, such as verse lines and list items, stay as they are, and so does a paragraph that is a link target. A hyphen at the break goes only if the document or the dictionary knows the joined word, as calibre's dehyphenator decides. A hyphen inside a word, such as "nume-ryje", goes by the same rule, unless both parts are words or the book writes the word with the hyphen at least as often.
  - **Merged words.** OCR can merge two words, such as "Arjis" for "Ar jis". An unknown word splits into two known words only if the book has the two words as a pair at least twice, and more often than the merged word, and the text layer never has the merged form. Thus names, such as "Džaspero", stay.
  - **Text layer repairs.** For a PDF with a text layer, a text layer word at the same place replaces an OCR word only in this case: the dictionary knows only the text layer word, the OCR word has 3 letters or more and starts with a lower-case letter, and the two words differ by two letters or less. A broader vote between Tesseract, the text layer and PDFOxide gave no better result and changed names, so the plugin does not use it.
  - Results: on 65 bench pages with EPUB text, the text layer repairs lowered the error rate of Tesseract from 4.7 to 4.6 % (characters) and from 9.5 to 9.4 % (words). On a 364-page book with Tesseract, 60 paragraphs joined, so 65 paragraphs ended inside a sentence instead of 125; most of the rest are single lines of letters and reports, which the 120-character limit keeps. Also 18 merged words split, and the text layer repaired 15 words.
  - calibre 9.20 and newer also join more split words and pages themselves. The plugin uses the same rule as calibre's dehyphenator, so the two do not undo each other.
- **Images.** The book from the Tesseract engine has only the text. Illustrations of the scanned pages are not in it, also with images on.
- **Autocorrect** is off by default: in our test, it did not reduce the errors of Tesseract. Without it, the plugin still joins split words and repairs merged words with an installed dictionary (see "Word repairs after OCR"), but it changes no letters and downloads no dictionary. With `--pdf-ocr-autocorrect`, the dictionary also corrects OCR words, and the plugin downloads a missing dictionary.
- If Tesseract fails, PDFOxide reads the pages. For a PDF with a text layer, calibre converts the text layer.

### onnxruntime

pdf_oxide 0.3.78 uses the Rust `ort` crate (2.0.0-rc.13) with `load-dynamic`:
the wheel has no link-time dependency on onnxruntime and loads the library
named by `ORT_DYLIB_PATH`. `deps.py` sets it to Calibre's own onnxruntime
(1.30.0 in Calibre 9.x, used for its TTS and grammar checker). Verified on
Calibre 9.19 portable (Windows): OCR runs on `Calibre\app\bin\onnxruntime.dll`.

### Searchable PDFs from OCR programs

ABBYY FineReader, OCRmyPDF and other OCR programs make searchable PDFs: each page is one scanned image with invisible OCR text over it. The plugin (`textlayer.py`) finds such a PDF with two fast checks without images. With `-hidden`, most pages must have text; without it, fewer than half of them.

calibre 9.19 and older versions convert a searchable PDF to an empty book. For these versions, the plugin gives `-hidden` to calibre's pdftohtml. It also joins the parts of words that calibre leaves split:

- A soft hyphen at the end of a line, with spaces or inline font tags after it, always joins the two parts.
- In a searchable PDF, a hyphen and a space can split a word too. The plugin joins the parts only if the joined word is elsewhere in the document, or the dictionary knows it. calibre's own check uses the same rule. Otherwise the text stays as calibre gave it. Without the spelling correction, the plugin does not join these parts.

calibre after 9.19 has its own fix (calibre PR #3513 and later changes), but only in its calibre PDF engine. It finds the pages with invisible text, uses their text, joins split words and does not extract their page scans. With this engine, the plugin does none of the repairs in this section, and "Keep illustrations of searchable PDFs" is gray in the Convert dialog. The plugin finds the fix by its functions (`find_ocr_pages` and a function of calibre's podofo), not by the version number.

The plugin keeps its own repairs in two cases. With the pdftohtml engine, calibre still extracts every page scan. Its preprocessing of that engine already joins words split by a soft hyphen, so for these words the plugin repair has nothing to do. When calibre cannot read a PDF to find its invisible text (for example some encrypted PDFs), calibre gives no `-hidden`. In a rare case, the pdftotext step of calibre fails, and calibre then keeps the page scans; the plugin does not remove them.

calibre after 9.19 also has the PDF engine "images". It makes each page an image and extracts no text, as for a comic. The plugin does OCR and repairs only with the PDF engines "calibre" and "pdftohtml". With any other engine, calibre converts the PDF alone, and the plugin options have no effect. The Convert dialog then shows a note, and the OCR group is gray. If Force OCR or autocorrect is set, the log shows a warning.

**Keep illustrations of searchable PDFs** (`--pdf-ocr-keep-illustrations`) tells what to do with the scanned images of a searchable PDF. It works only without Force OCR, with the calibre PDF engine of calibre 9.19 or older:

| Setting | Result | 118-page test book |
|---|---|---|
| off (default) | The images are not extracted. The book has only the text, without illustrations, as they are part of the scans. The log shows a warning. | 6 s, 148 KB EPUB |
| on | The images are extracted, and the images that cover a full page are removed from the book. Smaller images stay. | 92 s, 3.5 MB EPUB |

Without the plugin, calibre keeps each page scan in the book next to its text (93 s, 22 MB EPUB for the same book). The plugin does not offer this.

In the Convert dialog, the OCR group first has the check boxes Keep illustrations, Autocorrect and "Force OCR for searchable PDFs", then the OCR engine and the OCR language (the list "OCR language model"). When Keep illustrations has no effect (Force OCR is on, another PDF engine, or a calibre that skips the page scans itself), it is gray, and its tool tip gives the reason.

### Autocorrect of OCR text

OCR often loses or changes the marks on letters (pradejo for pradėjo, hektary for hektarų). After OCR, the plugin uses a hunspell dictionary of calibre to correct these words:

- The book language selects the dictionary that calibre chose for the language. It can be a dictionary of calibre or a dictionary that you added with Edit book > Tools > Spelling > Download dictionaries. If calibre has no dictionary for the language, and the correction is on, the plugin downloads it once from the LibreOffice dictionaries with the same function and nickname as that calibre dialog. calibre then shows it with its other dictionaries. With the correction off (the default), the plugin downloads nothing. A language can have more than one dictionary, for example Serbian in Cyrillic and in Latin script. Another dictionary wins only if it knows clearly more of the OCR words, by 10 % of the sample or more. Without a book language, the same rule applies to all dictionaries.
- Only a word that the dictionary does not know can change. The plugin tries up to three letter changes. A letter can change to a letter with the same base letter, for example e to ė or ę, or l to ł. The alphabet comes from the `TRY` line of the `.aff` file. If the file has no `TRY` line, the letters of the word list give the alphabet. A few OCR confusions are also possible (y to ų, c to o, j to į).
- A letter with a wrong mark changes to a letter with a correct mark of the language, for example é to ė in Lithuanian. The plugin does not remove a mark. Only when the language has no marked form of the letter, the mark goes (ô to o in Lithuanian).
- A mark on the same side of the letter costs less than a mark on the other side. OCR finds the side (above or below) more reliably than the shape, so é gives ė before ę, and ü gives ū before ų. The side comes from the Unicode combining class of the mark.
- The change with the lowest cost wins: a wrong mark costs less than a missing mark.
- A line break can split a word: "sody- bas" or "sody bas". If the joined word is in the dictionary, or a change of marks makes it known, the two parts become one word. Without a hyphen, the plugin joins the parts only if one of them is not a valid word alone.
- OCR can give ¬ or ‐ for the hyphen at the end of a line. The plugin reads these as a hyphen. An en dash (–) is punctuation, so it stays.
- For "X- Y" with a joined word that the dictionary does not know, the plugin decides in this order:
  1. The document shows "XY" or "X-Y" more often: that form wins, as in calibre's reflow.
  2. Both parts are valid words: the text stays as OCR gave it. This keeps a suspended hyphen, as in "Vor- und Nachteile".
  3. Another form of the word is in the document (Vilkapėdis for Vilkapė- džio): the parts become one word.
  4. The hyphenation patterns of calibre allow a break at this point: the parts become one word.
  5. Otherwise "X-Y" stays.
- A capital letter after the hyphen (Baden- Württemberger) shows a compound, so only the space goes.
- Some languages (Polish, Czech, Portuguese and others) repeat the hyphen of a compound at the start of the next line: "biało- -czerwony". The plugin keeps one hyphen: "biało-czerwony".
- A word that is still unknown gets a second check with the suggestions of the dictionary. The plugin accepts a suggestion only with three conditions. It is a small edit, no other suggestion is as good, and the suggested word is also in the document. Thus a correct word that the dictionary does not know (colour in an en-US dictionary) does not change. In tests, this check rarely applies, because many suggestions are equally good. Letter frequency from the `TRY` line breaks a tie. If two changes have the same score, the word stays as OCR gave it.

We tested two Lithuanian book pages (about 440 words). The character error rate decreased from 6.0 % to 2.6 %, and the word error rate from 38.7 % to 18.3 %. It cannot correct a wrong word that is in the dictionary (manta for mantą).

### OCR language support

By default the language comes from the book metadata. The **OCR language** (`--pdf-ocr-language`, the list "OCR language model" in the Convert dialog) sets another language; the dialog lists the languages of the chosen engine. Tesseract uses the `tessdata_fast` model of the language, or English when the book has no language. For PDFOxide, the plugin maps ISO 639-1 codes to PaddleOCR models, and a book without a language uses the `latin` model, which also reads English text.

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
├── converter.py                # Conversion logic: text detection, engine choice, PDFOxide OCR, HTML extraction
├── quality.py                  # Quality check of the finished book for the log; it changes nothing
├── layerfix.py                 # Word repairs after OCR: paragraph and hyphen joins, merged words, text layer repairs
├── tesseract.py                # Tesseract engine: page images, Tesseract TSV, pdftohtml XML for calibre's reflow
├── pdf_ocr_converter.py        # GUI widget for the Convert dialog (PluginWidget)
├── requirements.txt            # pdf-oxide==<version> with the SHA-256 of each PyPI file
├── ocr_models.json             # OCR model URLs, pinned to a HuggingFace commit, with SHA-256
├── tessdata_fast.json          # Tesseract fast language models, pinned to a tessdata_fast commit, with SHA-256
├── tessdata_best.json          # Tesseract best language models, pinned to a tessdata_best commit, with SHA-256
├── tesseract_bin.json          # Portable Tesseract for Windows, pinned to a release of andriusval/tesseract, with SHA-256
├── LICENSE                     # GPL-3.0, as calibre
└── THIRD_PARTY_NOTICES.md
```

### Key paths at runtime

| Path | Purpose |
|------|---------|
| `{calibre_config}/plugins/pdf_ocr_deps/<wheel-name>/` | Extracted wheel |
| `{calibre_config}/plugins/pdf_ocr_deps/downloads/` | Wheel download (deleted after extraction) |
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/det.onnx` | Detection model |
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/{lang}/` | Per-language rec.onnx + dict.txt |
| `{calibre_config}/plugins/pdf_ocr_deps/tessdata_fast/`, `tessdata_best/` | Tesseract language models (`<lang>.traineddata`) of each engine choice |
| `{calibre_config}/plugins/pdf_ocr_deps/tesseract/tesseract-<version>-win64/` | The plugin's own Tesseract on Windows |

Up to 1.7.0 the plugin was called "PDF Oxide Converter" and used `pdf_oxide_deps/`; that directory can be deleted (copy `ocr_models/` over to skip re-downloading). `install.sh` moves the old `PDF Oxide Converter.zip` aside.

## Building from Source

The plugin does not need a Rust build. One zip serves Windows, Linux and macOS.
The zip has no wheel. `requirements.txt` pins the pdf_oxide version and the
SHA-256 of each file of that version on PyPI. The PyPI wheels have the `ocr` feature, and `ort` uses
`load-dynamic`.

| Platform | Wheel |
|----------|-------|
| Windows x64 | `win_amd64` |
| Linux x64, arm64 | `manylinux_2_28_x86_64`, `manylinux_2_28_aarch64` |
| macOS Intel, Apple silicon | `macosx_10_12_x86_64`, `macosx_11_0_arm64` |

On the first OCR, `deps.py` selects the wheel for the OS and the CPU
architecture of the Calibre process. It downloads the wheel from
`files.pythonhosted.org`, checks the SHA-256 and extracts the wheel. Thus the
first OCR needs a network connection. PDFs with a text layer need no download.

On the first OCR, `deps.py` reads the file list from the PyPI JSON API and accepts
only a wheel with a hash from `requirements.txt`. After that, OCR needs no network.

The OCR models are not Python packages, so `ocr_models.json` pins them. Each URL
has a HuggingFace commit instead of `main`, and `deps.py` accepts a file only with
its SHA-256. A model file that is already on disk with the correct SHA-256 needs
no download. To change a model, update the commit and the SHA-256 in
`ocr_models.json`, and run `python tools/check_models.py`.

Dependabot checks PyPI each week and opens a PR with the new version and hashes.
The `check-deps` workflow then makes sure that each calibre platform has a
pinned wheel and that the Linux wheel has OCR. It also checks each pinned OCR model.
A monthly run shows a notice when the model repositories have new commits.

Test each PR with real PDFs. Then bump the plugin version.
If PyPI has no wheel for a platform, add a GitHub Actions job that builds it with
`maturin build --release --features python,ocr`. Do not build wheels locally.

We tested full conversions with calibre 9.19 on Windows and Linux x86_64. macOS is not tested yet.

## Report a Problem

Each conversion writes a report into the conversion log (Jobs > Show job details in calibre). Please attach the log to a bug report. The report has:

- at the start: the versions of the plugin, calibre, the operating system and Python; the plugin options; the PDF file name (not its folder), its size, and its pdfinfo data, such as the producer, the page count and the page size;
- at the end, after "PDF OCR: summary": the route (calibre text layer, Tesseract OCR or PDFOxide OCR), the text layer check, the OCR engine with its version and path, the OCR models with their SHA-256, the spelling dictionary, the pages, the failed pages, the OCR time and the time of the plugin.
- in the same summary, a quality check of the finished book (`quality.py`), which changes nothing:
  - how many paragraphs end inside a sentence, with up to three examples, and how many words are still split with a hyphen;
  - the share of lower-case words that the installed dictionary does not know (names do not count);
  - after OCR of a PDF with a text layer, the share of the text layer words that are also in the OCR text;
  - advice when a number is bad, for example to check the OCR language or to try Tesseract best.

The repairs after OCR change only clear cases. The quality check shows how many unclear cases are left, so that you can decide whether to check the book or to change a setting.

The report does not have the title, the author or the full path of the PDF.

## Known Issues

- **The Tesseract book has only the text** — the illustrations of the scanned pages are not in it.
- **PDFOxide and marks on letters** — the PP-OCRv5 latin model often drops marks (ą→a, ė→è, ų→y). Autocorrect repairs a part of them.
- **PDFOxide and paragraphs** — each PDFOxide page becomes one block of lines; the Tesseract engine gives paragraphs.
- **PDFOxide and Force OCR** — PDFOxide cannot yet do Force OCR on a PDF with a text layer; such a PDF goes to calibre's conversion.
- **Word repairs need an installed dictionary** — without a dictionary of the book language, the word repairs after OCR do not run. Autocorrect downloads a missing dictionary.

## License

Licensed under the [GNU General Public License, version 3](LICENSE) (GPL-3.0), the same license as calibre. Third-party components and their licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

"PDFOxide" and "pdf_oxide" are trademarks of Yury Fedoseev. This plugin is
built on PDFOxide and is not affiliated with or endorsed by the PDFOxide
project.
