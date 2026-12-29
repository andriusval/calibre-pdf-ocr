# PDF OCR Converter for calibre

[![MobileRead](https://img.shields.io/badge/MobileRead-Plugin%20Thread-blue)](https://www.mobileread.com/forums/showthread.php?t=376633)
[![Release](https://img.shields.io/github/v/release/andriusval/calibre-pdf-ocr)](https://github.com/andriusval/calibre-pdf-ocr/releases/latest)
[![License](https://img.shields.io/badge/License-GPL%20v3-yellow)](LICENSE)
[![calibre](https://img.shields.io/badge/calibre-7.20_and_above-green)](https://calibre-ebook.com/)
[![PaddleOCR](https://img.shields.io/badge/PaddleOCR-calibre_9.0_and_above-green)](#installation)
[![e2e](https://github.com/andriusval/calibre-pdf-ocr/actions/workflows/e2e.yml/badge.svg)](https://github.com/andriusval/calibre-pdf-ocr/actions/workflows/e2e.yml)

calibre's own PDF Input with OCR for scanned PDFs. A searchable PDF, which has the text layer of an OCR program, goes into the same book model as an OCR book, without OCR. A PDF with other text, for example from a word processor, goes into the book model too, but the plugin does not change its words. calibre's normal PDF conversion runs only when the book model fails and Tesseract is not available. If the text layer is clearly worse than OCR, for example without the marks on the letters, Tesseract reads the page images instead. A scanned PDF without a text layer goes to OCR. The plugin then makes the paragraphs, the headings and the table of contents from the OCR lines. The OCR runs during the conversion, for example from PDF to EPUB. The PDF in the library does not change.

## Goals

The plugin makes books that people read on an e-reader. A good book from the plugin has these properties:

- **Natural flow** — the text flows from page to page. A page break comes only before a real chapter heading, not in the table of contents.
- **No empty pages** — the book has no empty page and no page with only a page number or a running head.
- **Pictures between paragraphs** — an illustration sits in the text near its place on the page, between two paragraphs, never inside a paragraph.
- **Table of contents from the headings** — each real chapter has one entry, and its subheadings go below it.
- **Bold and italics** — words that are bold or italic on the page stay bold or italic in the book.
- **Tables** — a table in the book stays a table, with the same rows and columns, and the text in its cells is correct.
- **Little clutter** — no page numbers, running heads, page footers, scan borders or marks from the page images in the text.
- **Footnotes stay** — the footnotes of the book stay in the book, near the text that they explain, and are not mixed into a paragraph.
- **Correct text** — few OCR errors, paragraphs that are whole, and no words that stay split at a line end.
- **Fast conversion** — a book converts in minutes on a normal computer, without a GPU.

We use these goals to judge each change. Formulas and the layout of scientific papers are less important for the plugin.

## Features

- **calibre's PDF conversion for text PDFs** — the plugin class is a subclass of calibre's `PDFInput`, so it has the same options, conversion and later steps.
- **Two OCR engines** — Tesseract is the default, with the `tessdata_fast` or `tessdata_best` models. It gives the best accuracy for Latin-script languages. PaddleOCR is better for non-Latin scripts, and it runs in calibre's ONNX Runtime. Its models are PP-OCRv6 for Latin scripts and Chinese, and PP-OCRv5 for the other scripts. Both engines give their lines to the same book model, so both books get the paragraphs, headings, page list and pictures.
- **Little to install** — on Windows, the plugin downloads a portable Tesseract if the computer has no Tesseract 5.5 or newer. On macOS and Linux, you install Tesseract with the package manager. The plugin downloads the language models itself, so no language packages are necessary.
- **Paragraphs, not lines** — the plugin puts the text of all pages at the same margin and indent, and gives the lines few type sizes. Thus calibre joins the lines of each paragraph.
- **Columns** — the Tesseract engine reads a page with two or more columns column by column. A title over all columns comes before them.
- **Pictures** — the Tesseract engine cuts the pictures from the page images and puts them into the book, near their place in the text.
- **Tables** — the plugin finds tables with lines, with shaded rows or with columns of short cells, and puts them into the book as HTML tables.
- **Bold and italics** — the plugin finds bold and italic words from the width and the slant of their strokes, and keeps them in the book.
- **Chapter headings** — the plugin finds the chapter titles also for languages other than English, and a printed contents page does not become chapters.
- **Running heads and captions** — the Tesseract engine removes the running heads also when each page has another head, and the caption of a picture stays text after the picture.
- **Printed page numbers** — the Tesseract engine removes the page numbers from the text, but the book keeps a page list. Thus the reader can go to a printed page, and a citation of a page still works.
- **Force OCR** — for a PDF with a bad text layer. The text layer only fills lines that OCR did not read and repairs some OCR words.
- **Text layer check** — the plugin finds a text layer with many errors itself and gives the book to Tesseract, also without Force OCR.
- **Word repairs after OCR** — paragraphs split inside a sentence; with the spelling dictionary of the language also words split at a line end and merged words. Only clear cases change.
- **Optional autocorrect** — with the spelling dictionary of the OCR language.
- **Quality check in the log** — paragraphs that end inside a sentence, unknown words, and advice when a number is bad.
- **Language-aware** — the book language selects the OCR model and the dictionary; the Convert dialog can set another language. For a book without a language, the plugin finds it from the frequent words of a few pages, or from the script.
- **Turned and unreadable pages** — the plugin turns a page that is upside down or on its side. A page of handwriting or a map stays a picture.
- **Preview** — converts 10 pages from the middle of the PDF, to check the settings before a long conversion.
- **Progress in the job list** — calibre shows the step and the number of finished pages of a long conversion, and each first download.
- **Check list in the log** — the end of the plugin log tells what to check in the book, with the PDF page numbers.
- **Lazy loading** — nothing heavy runs at calibre startup; programs and models download only for the first OCR, each pinned with a SHA-256.

## Installation

1. Download the zip of the [latest release](https://github.com/andriusval/calibre-pdf-ocr/releases/latest), or the zip in the first post of the [MobileRead thread](https://www.mobileread.com/forums/showthread.php?t=376633).
2. In calibre, open **Preferences > Plugins > Load plugin from file** and select the zip.
3. Restart calibre.

When the plugin is in the calibre plugin index, **Preferences > Plugins > Get new plugins** also finds it.

For development:

```
python3 build.py          # -> dist/calibre-pdf-ocr-<version>.zip (all platforms)
CALIBRE_PLUGINS="/path/to/Calibre Settings/plugins" ./install.sh   # for development; calibre must be closed
```

The plugin needs calibre 7.20 or newer, the first version with the option for the PDF engine. The PaddleOCR engine needs calibre 9.0 or newer, because the older ONNX Runtime of calibre 8.x crashed after OCR. With an older calibre, the Convert dialog shows PaddleOCR in gray, and Tesseract reads the pages. We tested the plugin with calibre 9.19 and 9.20 on Windows, and with calibre 7.20, 8.8, 9.0, 9.15, 9.16, 9.19, 9.20 and 9.21 on Linux.

We recommend calibre 9.20 or newer. Its PDF reflow joins the lines of a paragraph better in a PDF with its own text, when calibre's conversion gets that PDF after a failed book model. With calibre 9.19 and older, the plugin repairs only some of these paragraphs. With calibre 9.0 and older, the e2e test also found more split paragraphs and page headers that stay in the book.

The first OCR downloads the files of the engine. Tesseract needs the `tessdata_fast` model of the language (1-4 MB) from GitHub. On Windows without Tesseract 5.5 or newer, the plugin also downloads a portable Tesseract (about 39 MB). PaddleOCR needs only its models (10 MB, and 8-21 MB for each script) from HuggingFace. If Tesseract is installed, the plugin also downloads the `tessdata_best` model of the language for the second read. For foreign words, the Tesseract route and the route of an OCR text layer download the PaddleOCR model for Latin scripts (21 MB) from HuggingFace. The Cyrillic and the Greek model (8 MB each) come when a line can be in another script. With calibre older than 9.0, the small German, Polish and French models of Tesseract (7 MB together) read the foreign names.

The word repairs after OCR and the text layer check download the spelling dictionary of the language, once. For a bad text layer, Tesseract and its model can also download.

## Conversion Options

The plugin has all options of calibre's PDF Input, with the same names and defaults (`--no-images`, `--unwrap-factor`, `--pdf-engine`, `--pdf-header-skip`, `--pdf-footer-skip`, `--pdf-header-regex`, `--pdf-footer-regex`). It adds these OCR options:

| Option | Default | Description |
|--------|---------|-------------|
| `--pdf-ocr-engine` | `tesseract` | `tesseract`: Tesseract with the `tessdata_fast` models, best accuracy for Latin-script languages. `tesseract_best`: Tesseract with the `tessdata_best` models, about 2.4 times slower in our test. `paddle`: PaddleOCR (PP-OCRv6 and PP-OCRv5), better accuracy for non-Latin scripts. If Tesseract is not available, PaddleOCR reads the pages (see "Tesseract engine"). PaddleOCR needs calibre 9.0 or newer. |
| `--pdf-ocr-language` | `auto` | The OCR language as an ISO 639-1 code, for example `lt`, `de` or `ru`. `auto`: the language of the book. Tesseract uses the model of this language, PaddleOCR the model of its script. The spelling correction uses the same language. |
| `--pdf-ocr-force-ocr` | `false` | Read the page images also when the PDF has a text layer. The text layer only fills a line that OCR did not read. |
| `--pdf-ocr-preview` | `false` | Convert only 10 pages from the middle of the PDF, to check the OCR settings, the language and the paragraphs quickly. Turn it off for the whole book. |
| `--pdf-ocr-autocorrect` | `false` | Autocorrect the words with the spelling dictionary of the OCR language (see below). It works also for Tesseract and, without Force OCR, for the text layer of a searchable PDF. If calibre has no dictionary for the language, the plugin downloads it once. |

The plugin keeps its saved defaults under its own name (`pdf_ocr_input`). Thus defaults that you changed for calibre's PDF Input do not apply to it.

## How It Works

### Conversion flow

1. **Plugin load** (`__init__.py`) — only the plugin class and options; no imports of Qt or onnxruntime. The conversion itself is in `convert_flow.py`.
2. **Check the text layer** (`route.py`) — calibre's `pdftotext` reads the PDF. If at least half of the pages have 50 or more characters, the PDF has a text layer.
   - Without Force OCR, the plugin counts the lower-case words of the text layer that the spelling dictionary does not know. If calibre has no dictionary for the language, the plugin downloads it once, as autocorrect does.
   - Above 10 %, the selected engine reads three pages from several parts of the book, at a quarter, a half and three quarters of its text pages. If the OCR text has at most half of the unknown words of the same pages in the text layer, the engine reads the book, as with Force OCR (step 7). But the bad text layer fills no lines, because it gave wrong lines, for example from a picture. Otherwise the text layer goes into the book model (step 3). The sample takes a few seconds.
   - An old language or a dialect also has many unknown words, but the OCR text has as many, so the text layer stays. With our test books, a layer without the marks on the letters had 36-55 % unknown words, and Tesseract had 5-9 %. An old text in Lithuanian had 18-21 % in both texts.
   - The check uses PaddleOCR only when you select it. Without Tesseract and with a Tesseract engine selected, the text layer stays.
   - The engine also reads five pages of a good OCR text layer, to find lost marks on the letters. If the layer lost marks, the engine reads all pages for them. With PaddleOCR this takes about 1 second for each page, and Tesseract is faster. This check never downloads an engine.
   - Without a book language, the frequent words of the text layer give the language (see "Book without a language"). Without a clear answer, there is no check, because OCR would read the pages with its default model.
3. **Text layer** — the text layer goes into the book model (`model/layer_model.py`). This applies to the text layer of an OCR program and to the text of a born-digital PDF, for example from a word processor. pdftohtml gives the lines with their bold and italic words, and the picture search cuts the pictures from the page images. Tesseract does not run on the pages with text. Then the model makes the paragraphs, the headings, the page list and the contents, as for an OCR book. The OCR word repairs and autocorrect do not change the words of a born-digital PDF, but they apply to its scanned pages. If the check of the text layer type fails, the model keeps the words of the layer as they are. When this step fails, Tesseract reads the page images. Without Tesseract, `PDFInput.convert()` of calibre converts the PDF, and calibre continues as usual.
   - **Pages without text.** In a PDF with a text layer, some scanned pages can be without one. The selected engine reads only the pages with fewer than 50 characters in the text layer (`searchable/scan_pages.py`). A page gets the OCR text when most of its letters are in lines of three or more words, and these lines are close together. Otherwise the page stays a picture, for example a map or a photo. A page with no picture and no layer text, such as a title page, gets the OCR text also with short lines. The first page is the cover, so it always stays a picture. An empty page, or a page that has only a few layer words, needs no OCR engine. If the text is not in Latin script and its language is unknown, the pages stay as pictures. Then the check list asks for the language. The lines of the scanned pages get the type size of the text layer, so that the heading rules work on all pages. The log lists the pages with OCR text. Without an OCR engine, the check list names the pages without text. PaddleOCR reads such pages only when you select it, because its models are a download.
   - **Text in another language.** An OCR program often reads a whole book in one language, so a German summary has "fūr" and "dės", and a Russian text has wrong Latin letters. The plugin finds such a text of about 60 words or more by its frequent words, or by the script of the page (`searchable/foreign_lines.py`). The selected engine reads only these pages again in that language. A line changes only when the new read is sure and fits the old line. The dictionary of the new language, if there is one, must have its words. The lines keep their places and styles. The first use of a language downloads its model and dictionary. When most of the book is in another language, the lines stay, and the check list recommends the correct book language.
   - **Lines that the text layer lost.** An OCR program can leave a line out of its text layer. The plugin looks for ink between the text lines, on a small image of each page (`searchable/lost_lines.py`). The selected engine reads only the pages with such a place. A line goes into the book when the layer has no line there and the page does not have the text already. The log lists the pages. If more than 30 % of the pages have such a place, the layer does not fit the page images. Then the search stops, and the check list recommends a comparison with the PDF. This search never downloads an engine. Without an engine, the check list names the pages. The search does not find a lost line above the first line or below the last line of a page.
4. **No text layer, Tesseract** (`engines/tesseract/`) — see "Tesseract engine" below.
5. **No text layer, PaddleOCR** (`engines/paddle/`) — the first OCR downloads the models. The plugin calls the ONNX Runtime library of calibre directly, so it needs no other program. One model finds the text lines in the page image, and the other model reads the letters of each line. The letters and the gaps in the ink give the place of each word. The plugin then finds the tables and the bold and italic words, as for Tesseract. The lines go into the book model as the lines of a text layer do (`layer_model.book_from_lines`). If Tesseract is installed, it reads the lines with unknown words again (see "Word repairs after OCR"). The picture search cuts the pictures from the page images. A page that fails gets a second try after the other pages. If it fails again, the log shows it, and its text is not in the book.
6. **OCR not available** — for a PDF without a text layer, the conversion stops with an error instead of an empty book.
7. **Force OCR and a text layer** — Tesseract or PaddleOCR reads the page images. The text layer fills the lines that OCR did not read and repairs some OCR words (see "Word repairs after OCR"). The text layer fills the lines after the picture search, so a line of the layer in a picture does not go into the text.
8. **Autocorrect** (`repair/spelling.py`) — off by default; `--pdf-ocr-autocorrect` turns it on for OCR text and for the OCR text layer of a searchable PDF, see below.
9. **Output** -> HTML + OPF manifest -> calibre pipeline -> EPUB/MOBI/AZW3

### Tesseract engine

| | Tesseract | PaddleOCR |
|---|---|---|
| Install | Windows: nothing, the plugin downloads Tesseract 5.5 if no new Tesseract is installed. macOS and Linux: you install Tesseract. The plugin downloads the language model | Nothing: calibre has the ONNX Runtime, and the plugin downloads the models |
| Errors on 65 Lithuanian pages (characters / words) | 4.7 % / 9.1 % | 4.7 % / 11.2 % with the second read by Tesseract, 4.9 % / 12.2 % without it |
| Marks such as ą, ė, į | Kept | Mostly kept |
| Paragraphs, headings, page list | The book model makes them from the line positions | The same book model |
| Speed | About 0.6 s per page and CPU thread with `tessdata_fast` (1.5 s with `tessdata_best`), in a test with Tesseract 5.5.5 | About 1 s per page with several pages at the same time, twice as long as Tesseract with `tessdata_fast` in the same test |
| Force OCR for a PDF with a text layer | Works | Works |
| Images in the book | Pictures from the page image, unless `--no-images` is set | The same pictures |
| Tables, bold and italics | Found in the page image | Found with the same rules; styles only in Latin, Greek and Cyrillic letters |

If the plugin does not find Tesseract, the option help, the Convert dialog and the conversion log show how to install it on your system. On Windows, the plugin downloads its own Tesseract when the computer has no Tesseract 5.5 or newer (see below). On macOS and Linux, it downloads no program.

Tesseract is more accurate than PaddleOCR on our test pages. We converted 65 pages of 14 Lithuanian books with the plugin, without autocorrect. The character error rate was 4.7 % with Tesseract (`tessdata_fast`) and 4.9 % with PaddleOCR (PP-OCRv6 small). The word error rate was 9.1 % and 12.2 %. When Tesseract also reads the lines with unknown words of PaddleOCR again, the rates of PaddleOCR are 4.7 % and 11.2 %.

- **OCR cache.** The plugin keeps the OCR output of each page, for both engines. Thus a second conversion of the same PDF does not read the pages again. This helps after a preview, or for a conversion to a second format. The key is the page image, the language model and the version of the OCR program. A change of one of them reads the page again. For PaddleOCR, a change of the plugin rules that make the words does this too. After the OCR of a book, the plugin removes the oldest entries from a few folders of the cache, so that a large cache does not delay the conversion. Thus the cache stays near its limit of 300 MB after many conversions, but it can be larger for some time. Set the environment variable `PDF_OCR_CACHE=0` to switch it off, or `PDF_OCR_CACHE_MB` to give another limit in MB. You can delete the folder (see "Key paths at runtime") at any time.
- **Book model.** For a review of the OCR, set the environment variable `PDF_OCR_DUMP_MODEL` to a folder. Each conversion then writes `<PDF name>.model.json` there. For each page, the file gives the size, the DPI and the state, such as a turned page. It also gives each line with its role (text, running head, page number or OCR marks), and each word with its box, style and Tesseract confidence. The pictures and the tables follow, with their captions and table cells. The blocks follow last: headings, paragraphs, list items, verse, contents, footnotes, pictures and tables in reading order. Each block names its lines. The blocks use the label names of Docling where Docling has a label. The cut pictures go into the folder `<PDF name>.pictures`. The book does not change. For a test of the HTML, set `PDF_OCR_LOAD_MODEL` to such a folder. Then a conversion takes the model and the pictures from there and runs no OCR.
- **Windows download.** Without Tesseract 5.5 or newer, the plugin downloads a portable Tesseract (about 39 MB) from [andriusval/tesseract](https://github.com/andriusval/tesseract/releases) once. `tesseract_bin.json` pins it with a SHA-256. The official Windows build of Tesseract makes it, with one added step (branch `nsis-portable-zip`). This step puts the files of the installer into a ZIP archive, because the official releases have only an installer. Older versions lose some text lines: in a test book, Tesseract 5.3 and 5.4 lost 4 lines, and 5.5.5 lost none. Tesseract 5.5.6 lost text on a title page and on a contents page that 5.5.5 read, so the plugin downloads 5.5.5. After the extraction, the plugin removes the files that OCR does not use. These are the training tools and their DLL files, the HTML documentation and the ScrollView files. Then the folder has about 47 MB instead of 98 MB. The license files stay.
- **Install Tesseract 4 or newer, best 5.5.** Windows: not necessary, see above; or the installer from the [Tesseract releases](https://github.com/tesseract-ocr/tesseract/releases). macOS: `brew install tesseract` (Homebrew has 5.5). Linux: `sudo apt install tesseract-ocr` (Debian, Ubuntu), `sudo dnf install tesseract` (Fedora) or `sudo pacman -S tesseract` (Arch). Ubuntu 24.04 has 5.3; for 5.5, use `conda install -c conda-forge tesseract=5.5.5` or a newer release of the distribution. You need no language packages (`tesseract-ocr-lit`, `tesseract-lang`): the plugin downloads the language models. The tool tip of the Tesseract engine and the status line of the Convert dialog give the same steps. The plugin finds it in PATH, in `C:\Program Files\Tesseract-OCR`, in `/opt/homebrew/bin` and in `/usr/local/bin`.
- **Language models.** The book language selects the model (`lt` → `lit`, `de` → `deu`). On the first OCR in a language, the plugin downloads the model from `tesseract-ocr/tessdata_fast`, or from `tesseract-ocr/tessdata_best` for the engine `tesseract_best`. `tessdata_fast.json` and `tessdata_best.json` pin each model to a commit and a SHA-256. We tested a book of 364 pages with Tesseract 5.5.5. The fast models gave the same text as the best models: 99.4 % of the words were the same as in the ABBYY text layer. The fast models needed about 0.6 s per page and CPU thread, the best models 1.5 s. A book with poor scans can give other results. If the download fails, Tesseract uses its own installed model of the language, if it has one.
- **Book without a language** (`language.py`). The English model reads five pages across the middle of the book (at 30-70 %), and a page with a mean confidence below 50 does not count. It reads the letters of most Latin languages without their marks, and the plugin counts the frequent short words of each language (in Lithuanian: ir, kad, su, bet). A language needs 12 % of the words and a clear lead. Close languages, such as Czech and Slovak, count as one, because the model of one reads the other well. If the English model reads the pages with a low confidence, Tesseract OSD finds the script. Cyrillic goes to a second sample with the Russian model, and the other scripts have one model each. Without a clear answer, OCR uses English. For a PDF with a text layer, the text layer gives the language without OCR. The log and the check list name the language.
- **Pages that look empty.** Tesseract can find no text on a page with only one or two short lines in large type, such as the title of a part. So the plugin reads a page without words again in the sparse text mode. A line of this read stays only with three letters or more and a mean word confidence of 80 or more. The clear lines must also have at least half of all words of the read, because textured paper gives many marks, and a few of them look clear by chance. In a test book, such a title had a confidence of 90-96.
- **Turned and unreadable pages.** With Tesseract, a page with at least 10 words but a mean word confidence below 50 is not text. It can be upside down, on its side, a map or handwriting. Our test pages had a mean confidence of 94-95; turned pages, scribbles and a map had 25-37. Then Tesseract OSD finds the rotation, and the plugin reads the turned page again. The pictures and the tables of a turned page come from the turned image. A wide table or a map can be on its side while the running head and the page number stay upright. The plugin keeps the clear lines of the first read at the top and the bottom, in 12 % of the page height. Their word confidence is 80 or more. They go above and below the turned text, so that the running head removal and the page list use them as on other pages. A page that is still not text stays in the book as a picture of the whole page. Without pictures (`--no-images`), it keeps the OCR text. Only the first such page downloads the `osd` model (10.5 MB, pinned in `tessdata_fast.json` and `tessdata_best.json`). PaddleOCR needs no such model. A page with a mean confidence below 0.7 gets a read upside down. A page where most line boxes are higher than wide gets a read on each side. The plugin keeps the turned page only when it has clear new text.
- **Pages.** calibre's `pdftoppm` renders each page at 300 DPI in gray, as a PGM file. PGM has no compression, so a PGM file is about three times faster than a PNG file. Up to eight pages run at the same time (the processor count minus one), each Tesseract run with one thread. On a 364-page book with Force OCR, the conversion took 96 s instead of 220 s with four runs and PNG files.
- **Book from the model** (`model/model_html.py`). The plugin makes the HTML book from the book model, without calibre's reflow. A first step finds the blocks of the book, and a second step writes them as HTML. The limits are parts of the body text size of the book, so they fit any type size.
  - **Paragraphs.** An indent, a short last line or a gap of more than 1.6 line steps starts a new paragraph. In an indented block, such as the examples of a rule, a line is indented only when it starts right of the other lines of its paragraph. At a page break, a paragraph goes on when its last line is full and has no sentence end. It also goes on when the next page starts in lower case. The gap of a picture does not start a paragraph.
  - **Split words.** A hyphen at a line end goes, unless the book has the word with its hyphen more often. The page anchor goes after the joined word. A heading that ends inside a word is the first line of its paragraph, or it joins the next line of the title.
  - **Lists.** Numbered lines in a run 1, 2, 3 are the items of a list. The next lines of an item go on with it. The book keeps the printed numbers, such as "1)" or "1.", and the list shows no numbers of its own. A dash at a line start is dialogue, not a list.
  - **Headings.** A short line with larger letters is a chapter heading (h2), and a page break comes before it. A short line in bold body type, with a gap above and below it, is a subheading (h3). A large title right below a chapter title is its subtitle (h3). If the book has more large titles than half its pages, only the largest of them stay chapters. The plugin writes a table of contents of two levels, with the subheadings below their chapter. If you set your own Level 1, 2 or 3 TOC options or "Force use of auto-generated Table of Contents", calibre makes the table of contents instead. A chapter title that shares its screen with a title or a few words above it is an h3 with the class `ocr-title`. So your own Level 1 rule must also have `//h:h3[@class="ocr-title"]`. A printed table of contents names the headings of later pages, so its page keeps its lines and gets no headings. A line that stands alone on the page that the contents give, with the text of an entry, is a heading in any type size. Thus the poems of a collection get their titles. In a book of poems, a poem without a title goes only into the table of contents, with its first words. If the PDF has bookmarks, each bookmark finds its heading on its page. A short text block with the title of a bookmark becomes a heading. A bookmark without a heading still gets an entry in the table of contents, which points to the start of its page. The plugin ignores the bookmarks of scan programs, which mark each page or give one title to many pages.
  - **Running heads and page numbers.** A line with the same letters at the top or the foot of near pages is a running head. It must have a large gap to the body text on some of these pages. A line that repeats with the page number on four or more pages is a head in any type size. Thus a misread mark beside the number, such as "■" read as "1", does not matter. A number alone at the top or the foot is a page number. A scan of two printed pages has two numbers in its outer corners, which go up by two. They go out too, but such a book gets no page list. When the page numbers of the book stand at the foot, another number at the top is a chapter number and stays. A title right below it goes into the same heading. A row of stars that OCR misread, such as "X- X- X-", is "* * *" again when the book has other such rows. When most of these numbers are the same, they are an ornament that OCR read as a number. Then they stay text. A line such as "Article 3" that has a new number each time is a heading and stays too. At the top of nearly every page, it is a running head. Both go out of the book. A head can have up to three rows in small type, such as the name of an author in three lines. A short printer's mark below a page number goes out too. The first page of each printed sheet can have the sheet number and the short title or the author at its foot. These marks go out when the first pages of the book have the same words, at least three marks stand at the same place, and their numbers go up by one with each sheet. A footnote stays text. A line with the text of a running head is not a head when it stands far from the usual place of that head. Such a line is the chapter title on the first page of the chapter, and it becomes a heading. A head stands at the edge where the pages of the book usually start or end. A chapter label lower on the page, such as "1 SKYRIUS", stays text. A chapter label at the top of a page and the title after it become one heading. Arabic or Roman numbers that stand alone in the middle and go up in order are chapters. A misread number between two others, such as "11" for "III", takes the free place. The name of a part in capitals above its first number is a heading too. When the numbers fill only a small part of a book with other chapters, they are the sections of one chapter. Then they go into the contents below it and start no new page. A line of loose letters and marks from a drawing, a contents line with dots and a UDC or ISBN line stay in the text, but they are no headings. OCR can read the old-style figures of a label as letters, so the order of the labels repairs them: "$I-A" after "50-A" becomes "51-A". Labels with an ordinal word, such as "TREČIAS SKYRIUS", are chapters when at least three different ones go up in order. The order also repairs a misread ordinal: "SESTAS" becomes "ŠEŠTAS". The table of these words has only Lithuanian now.
  - **Footnotes, pictures and tables.** Small lines at the foot of a page, below a gap, are footnotes. A few lines in any type size with a note mark at the start are footnotes too, when they cut a sentence that goes on on the next page. Footnotes and pictures wait for the end of a paragraph that they cut. A caption goes after its picture, and a table goes into the book as an HTML table.
  - **Verse.** On a verse page, most lines start at the left margin with a capital letter, also inside a sentence. Each line stays a line, and a gap starts a new stanza. In a book of poems, the end of a line that was too long for the page stands at the right edge below it. It joins its line. When nearly all words of a book are bold or italic, this is the normal type of the book, so the EPUB does not mark them.
- **Lost lines.** Tesseract sometimes does not read one line of a text block. A gap of about two lines in the body text shows this. Then the plugin reads that band of the page again. A line of the second read stays only with a mean word confidence of 60 or more. The cut edge of a line or a picture gives marks with a confidence of 14-52 in our test books.
- **Unknown words.** The best models read a doubtful word better than the fast models, but they are slower. So the plugin reads only some lines again with the `tessdata_best` model of the language. These lines have a word that the spelling dictionary does not have and that Tesseract read with a confidence below 93. A word that the book has three times or more is a name, so it stays. The new word must be in the dictionary or be such a word of the book. It must also keep most letters of the old word. Joined words come apart: "Arjau" becomes "Ar jau". In four test books, 179 of 223 changes were clearly right and none made a right word wrong. One Tesseract run reads all these lines of a page. This took 7.9 s for 70 pages, and one run for each line took 12.5 s. The first such book downloads the best model. The engine `tesseract_best` does not need this step.
- **Unknown words of PaddleOCR.** If Tesseract is installed, its `tessdata_best` model also reads the lines with unknown words of PaddleOCR again, with the same rules. PaddleOCR can be sure about a wrong letter, so its confidence does not matter here. On 70 Lithuanian pages, 454 of 986 unknown words changed. In short texts in nine languages, the word error rate went down or stayed the same. The plugin does not download the Tesseract program for this step.
- **Lost marks of letters.** PaddleOCR often reads a letter without its mark, such as "i" for "į". Each word has the confidence of its worst letter. A word below 90 that the dictionary does not know gets its marks from the dictionary, when one form is the clear choice. In pages of 12 Lithuanian books, this repaired 242 of 518 wrong words and changed 3 correct words. A word with a capital can be a name, so it changes only when the book has the repaired word at another place. The repair works for both engines, also without autocorrect.
- **Drop caps.** PaddleOCR reads a large first letter as a line of its own, so the plugin joins the letter to the word beside it. Tesseract often does not read the large first letter of a chapter, so the first word loses it ("uran" for "Duran"). The first two or three lines of such a paragraph start right of the column. The plugin reads the place left of them again as one letter. An ornate letter can read as another letter, so the words of the book choose it. For example, "Xeista" becomes "Keista" when only "keista" is a word of the book.
- **Split rows and text around pictures.** OCR can cut one row into two lines, so a line that starts just right of the end of the previous line in the same row goes on with it. Text around a picture of free shape starts at a different place in each row. There, only a step to the right of the line above starts a new paragraph.
- **Marks in drawings.** OCR reads small letters in a drawing as marks, such as "1ESS -" or "'TflEASU". A small line in or at the edge of a picture goes when it has no word of the book and no token with the letter cases of a word. A label such as "NATURAL" or a web address stays.
- **Text layer lines.** This repair is for Force OCR on a PDF with a text layer. Sometimes the text layer has a line where Tesseract found no line, for example an underlined heading. Then this line goes into the OCR text, and the plugin removes the OCR marks inside it. Pages where Tesseract found no text get nothing from the text layer.
- **Word repairs after OCR** (`repair/word_repair.py`). After OCR with either engine, the plugin repairs words in the book with the spelling dictionary of the language. If calibre has no such dictionary, the plugin downloads it before these repairs, also without autocorrect. Without the dictionary, a word split at a line end keeps its hyphen. In a word in capitals, a digit becomes the letter of its shape when the dictionary knows only one such word, as in "2EMĖ" for "ŽEMĖ". A digit at the end stays, because it can be a note mark. A title in spaced letters, such as "P IR M IE J I METAI", gets its words back when the dictionary knows them all.
  - **Paragraphs split inside a sentence.** This repair is for calibre's reflow of a text layer, because the OCR engines and the book model of a text layer make their paragraphs from the line positions. calibre's reflow can end a paragraph inside a sentence, often at a page break. The plugin joins two paragraphs if the second one starts with a lower-case letter, and the first one ends with a hyphen. It also joins them if the first one has 120 characters or more and ends with a letter or a comma. Short lines, such as verse lines and list items, stay as they are, and so does a paragraph that is a link target. A page anchor of calibre goes into an empty span, so it does not stop the join. The page layout also shows a paragraph that goes on: a line that ends at the right margin with a letter, then a line at the left margin that starts with a lower-case letter. Such a split joins also when the first part is short, such as a line of dialogue at a page end. On a page without a right margin, an indent shows a paragraph start, so a line at the left margin goes on with the paragraph. A full line that ends with a comma goes on too. On a dialogue page, the next line can go back to the indent of the narration instead of the margin. A paragraph that ends with a dash after a space joins only when the page layout shows that it goes on. calibre joins a line that ends with a dash after a space, or a line that starts with a dash, without a space, so the plugin puts the space back. A soft hyphen of the text layer at a paragraph end joins the two parts into one word, without a space. The joins also work without a dictionary, and in the OCR text layer of a searchable PDF. A hyphen at the break goes only if the document or the dictionary knows the joined word, as calibre's dehyphenator decides. The same rule applies to a hyphen inside a word, such as "nume-ryje". But the hyphen stays if both parts are words, or if the book has the word with the hyphen at least as often.
  - **Words that keep the hyphen of a line end.** The rule for the paragraphs joins only a line that starts with a small letter. Thus the dictionary also joins a split word in capitals ("GE-RESNĖ"), a word with a capital that OCR read by mistake ("žmo-Nių"), and a word with a space after the hyphen, such as in a table cell ("neno- rėtumėte"). It must know the joined word. A compound of two known words, a range of Roman numbers, a suspended hyphen ("Vor- und") and a word that the book writes with its hyphen at least as often stay.
  - **Verse lines.** This repair is for the text layer. calibre joins long verse lines, such as hexameters, into paragraphs. The plugin finds verse pages from the page layout: most lines start at the left margin with a capital letter, also inside a sentence, and few lines start with a dash. Between two lines of such a page, the plugin puts a line break back into the paragraph, and the paragraph joins do not join these lines. A centred title page stays as it is, and a line that starts with a lower-case letter goes on with the line before it. The plugin looks for the verse lines in the order of the pages, so the same words in other parts of the book get no line break.
  - **Merged words.** OCR can merge two words, such as "Arjis" for "Ar jis". The plugin splits an unknown word into two known words only if all of these conditions are true:
    - the book has the two words as a pair at least twice, and more often than the merged word;
    - the text layer never has the merged form.

     Thus names, such as "Džaspero", stay.
  - **Text layer repairs.** For a PDF with a text layer, a text layer word at the same place can replace an OCR word. The plugin replaces the word only if all of these conditions are true:
    - the dictionary knows only the text layer word;
    - the OCR word has 3 letters or more and starts with a lower-case letter;
    - the two words differ by two letters or less.

     A broader vote with a third text, from another OCR engine, gave no better result and changed names, so the plugin does not use it.
  - Results: we used 65 test pages with EPUB text. With the text layer repairs, the character error rate of Tesseract went from 4.7 to 4.6 %. The word error rate went from 9.5 to 9.4 %. In a 364-page book with Tesseract, the plugin joined 60 paragraphs. Thus 65 paragraphs ended inside a sentence instead of 125. Most of the other 65 are single lines of letters and reports, which the 120-character limit keeps. Also, the plugin split 18 merged words, and the text layer repaired 15 words.
  - calibre 9.20 and newer also join more split words and pages themselves. The plugin uses the same rule as calibre's dehyphenator, so the two do not undo each other.
- **Images.** The Tesseract engine cuts the pictures from each page and puts them into the book, near their place in the text. The plugin removes the words that Tesseract reads with a high confidence from the page image. The ink that stays and makes a large area is a picture. Thus a picture of fine lines stays one picture, also when Tesseract reads parts of it as text. A map, a drawing or a form of thin lines is a picture when it has lines inside, but a frame around text is not. Body text that goes around a picture, as at the start of a chapter, stays in the text. The picture gets the paper colour there. A small area, a thin rule and a scan border stay out of the book. A table is not a picture, see "Tables". Without the Pillow module in calibre, the plugin uses the blocks without words of Tesseract. With `--no-images`, the book has only the text. The log line "Tesseract pictures" gives the number of pictures.
- **Tables** (`page/tables.py`). OCR reads a table as lines of text, so the plugin finds the tables itself, for both engines. It finds three kinds:
  - a grid: three or more horizontal and vertical lines that cross, with a frame around all cells;
  - shaded rows: two or more gray bands of one tone and the same width;
  - columns without lines: three or more rows of short cells, with empty gaps between the columns and other text around them.

  The plugin removes the lines and the gray fill from the table area, and the engine reads this clean image again. Each word goes into its cell. The book gets an HTML table in its place, also with `--no-images`, because a table is text. A table area with much ink, or with words of a low confidence, is a picture and stays a picture. The log line "Tesseract tables" gives the number of tables.

  In a PDF with a text layer, the plugin finds only the tables with lines, and the words of the layer go into the cells. A table with a picture in a cell, or with fewer than three rows, stays as lines of text.
- **Bold and italics** (`page/font_style.py`). The OCR engines do not give the style of a word, so the plugin measures each word in the page image:
  - Bold: the ink of a word divided by the number of its ink runs across and down gives the stroke width. A word is bold if its strokes are at least 1.3 times as wide as the usual strokes of the page.
  - Italic: the plugin shears the word to the left and to the right. An italic word has sharp vertical strokes after the shear that sets its letters upright.

  A word with one letter, or with a measure that is not clear, gets the style of the words on its two sides. A word in capitals is never italic, because the diagonal strokes of A, V and W lean. The plugin measures each line once, because many small image steps make the parallel page jobs slower. In our test, the OCR took about 5 % more time. The log line "Tesseract styles" gives the number of bold and italic words.
- **Chapter headings** (`repair/structure.py`). calibre finds chapter titles only for English words, so the plugin finds them itself. A title is a short text at the top of a page that calibre centres, or that it aligns to the right on a verse page. A text that repeats near the top of nearby pages is a running head, and the plugin removes it. A title in the middle of a page, such as the title of the next poem, can be a chapter too. It must look like the titles at the top of a page. It stands after a blank line, and a blank line or an indented paragraph follows it. A plain title, which is not bold or large, needs the indented paragraph and two words or capitals. A bold title between two blank lines can end with a question or an exclamation mark. A chapter number just above the title goes into the same heading, and so does a subtitle below a chapter title. When a text layer or OCR lost or misread the number above a title, the numbers of the chapters before and after give it (`model/model_labels.py`). The title must stand as low as the titles under a number, and the order must have exactly this place free. These pages get no chapter: a printed contents page, and a page before the first chapter with fewer than 12 words after its title, such as a half title or a copyright page. A part title with the look of later titles stays a chapter. A contents page has three or more lines that end with a page number after dots, or that give the titles of the chapters. Its headings become paragraphs, so that the table of contents of the book points to the chapters and not to the contents page.
- **Running heads and captions** (`model/model_furniture.py`, `page/picture_cut.py`). A running head is the top line of a page with the page number at one end. On most pages, the printed number differs from the PDF page by the same offset, so the plugin finds that offset first. OCR can misread the small number, so a top line at the same place and with the same gap to the text is a head too. A page number or a small printer's mark under the text goes too. The lowest row of a full page also goes below a gap in three cases. Its number goes on from the foot of a page near it, or the row has no letters and a gap of a full line above it. A row between two page numbers goes too when its number fits their offset, also with a chapter title, or when OCR adds or drops a digit, as in 327 for 32. A row that ends with a full stop is a footnote, and it stays. calibre cuts the text of all pages below the page number of one page, so a book with pages of different sizes lost lines before. A caption is a short text just above or below a picture, inside its width and apart from the text beside it. Tesseract can join a caption and a line of the text beside the picture, so the plugin uses the box of each word. The caption goes after the picture as a centred line, and into the alt text of the picture. Thus the search and the read-aloud function of the reader find it.
- **Page list** (`repair/structure.py`). The offset of the printed page numbers also gives the page list of the book (the NCX `pageList` in EPUB 2, the `page-list` navigation in EPUB 3). A page without an anchor of calibre points to the last anchor before it. Such a page continues the paragraph of the page before it, or has no text. With calibre 9.21 or newer, the list starts at the first printed page of the PDF, and the roman pages of the front matter come before page 1. calibre 9.20 and older label each entry with its place in the list, so there the list always starts at printed page 1. When the PDF starts at a later printed page, the missing pages point to the start of the book. The list stops at the last page with a printed number. Without a clear offset, the book has no page list.
- **Page list with several offsets** (`model/model_furniture.py`, `offset_parts`). In some books the offset changes. Examples are blank pages that the scan skips, an insert of photos, or pages that the scan has twice. Then each part of the book has its own offset. A part needs at least four pages with its offset near each other, and the printed numbers must go up through the book. Thus a number that OCR misread on several pages makes no part.
- **Foreign words** (`engines/paddle/foreign_words.py`). The Tesseract model of one language misreads the letters of other languages. Thus "Inquiry" becomes "Inguiry", "Weisæth" becomes "Weiseth", and a Cyrillic word becomes a row of Latin letters. An OCR text layer has the same errors. One PaddleOCR model reads many Latin languages, so it reads the words that the dictionary does not have again, together with the word on each side. In a text layer, the places of the words are estimates, so there it reads the whole line. No list of languages is necessary. A word changes only when the model is sure of each letter and the two reads are similar. At least half of the places of the word must agree. A read that loses a mark or a letter does not count. When only the mark of a letter differs, as in "ė" and "é", the ink above the letter decides. When both reads are not sure, the Cyrillic and the Greek model read the line too. A word of another script needs three letters, and a shorter word changes only beside such a word. A word with only letters that both scripts have, such as "KOBAK", needs another word of that script in its line. When the new read misses a word, a number or a mark, the line keeps its text. In a Lithuanian book with many Polish and Russian names, 898 more words agreed with the reference text, and 173 with the step below. Old Greek accents and breathings are often wrong, because the model knows only modern Greek. The log line "foreign words", or "text layer foreign words" for a text layer, gives the number of words. This step needs calibre 9.0 or newer and a book in a Latin script. PaddleOCR books do not use it.
- **Foreign names without PaddleOCR** (`engines/tesseract/foreign_marks.py`). With an older calibre, or when the PaddleOCR model cannot download, the plugin repairs only the marks of names. The model of the book language does not know the marks of other languages, so "Römeris" becomes "Romeris" and "Miłosz" becomes "Milosz". An OCR text layer has the same errors. For each word that the dictionary does not have, the plugin looks at the ink above the letters. Two dots, or a stroke that leans, show a mark. Then the German, Polish and French models read only these words. A word gets a mark only when a model reads it and the ink shows the same mark. The stroke of "ł" has no ink above the letter, so it needs a name and a sure read of the Polish model. The log line "foreign names", or "text layer foreign names" for a text layer, gives the number of words. An "ė" with a stress mark has its own dot, so it does not become "é".
- **Labels on picture pages** (`model/model_html.py`). A line in small type inside a picture is a label, not a heading. On some pages, pictures cover 30 % or more of the area. There, a line in smaller type than the text is a caption or a label of a map, not a heading. A line in the type of the text is a caption there when the page has no other text.
- **Autocorrect** is off by default: in our test, it did not reduce the errors of Tesseract. Without it, the plugin still joins split words and repairs merged words with the dictionary (see "Word repairs after OCR"). But it changes no letters. With `--pdf-ocr-autocorrect`, the dictionary also corrects OCR words, and the plugin downloads a missing dictionary.
- If Tesseract fails, PaddleOCR reads the pages. With calibre older than 9.0, the conversion stops with an error. For a PDF with a text layer, the book model of the text layer makes the book.

### onnxruntime

The plugin loads the ONNX Runtime library of calibre with `ctypes` (`engines/paddle/onnx.py`), so it needs no `numpy` and no Python package.
It asks the library for one version of the C interface. When a library does not have that version, the conversion stops with a clear error and calibre does not crash.
Each page job uses one thread of the library, and several pages go at the same time.

### Searchable PDFs from OCR programs

ABBYY FineReader, OCRmyPDF and other OCR programs make searchable PDFs: each page is one scanned image with invisible OCR text over it. The plugin (`searchable/hidden_text.py`) finds such a PDF with two fast checks without images. With `-hidden`, most pages must have text; without it, fewer than half of them.

The plugin makes the book of a searchable PDF from the book model (step 3 of the conversion flow), with the PDF engines "calibre" and "pdftohtml". In our test of 26 searchable books, this gave fewer text errors, split paragraphs and wrong page breaks than calibre's reflow. If the model step fails, Tesseract reads the page images. Without Tesseract, calibre's conversion gets the text layer.

Then the plugin joins the parts of words that calibre leaves split:

- A soft hyphen at the end of a line, with spaces or inline font tags after it, always joins the two parts.
- In a searchable PDF, a hyphen and a space can split a word too. The plugin joins the parts only if the joined word is elsewhere in the document, or the dictionary knows it. calibre's own check uses the same rule. Otherwise the text stays as calibre gave it. These joins change no letters, so they run also without the spelling correction.

calibre 9.19 and older versions, and the pdftohtml engine, convert a searchable PDF to an empty book. The plugin has no workaround for this. Without Tesseract, the log and the check list then tell you to install Tesseract or to use the calibre engine of calibre 9.20 or newer. calibre 9.20 converts the text, but it leaves out the page scans, so the book has no pictures. Its verse lines can join, and some words that a soft hyphen splits stay split. The log and the check list tell you about the pictures.

calibre after 9.19 also has the PDF engine "images". It makes each page an image and extracts no text, as for a comic. The plugin does OCR and repairs only with the PDF engines "calibre" and "pdftohtml". With any other engine, calibre converts the PDF alone, and the plugin options have no effect. The Convert dialog then shows a note, and the OCR group is gray. If Force OCR or autocorrect is on, the log shows a warning.

**Pictures of searchable PDFs.** The page scans of a searchable PDF hold its pictures, so the plugin cuts the pictures from the page images (`searchable/layer_pictures.py`). It uses the same picture search as the Tesseract engine: ink that is not near text. On light paper, the light gray tones of a photo count as ink. A caption under a picture stays text after the picture, as in the OCR route. With `--no-images`, the plugin does no picture search.

In the Convert dialog, the OCR group first has the check boxes Autocorrect and "Force OCR for searchable PDFs". Then it has the OCR engine and the OCR language (the list "OCR language model").

### Autocorrect of OCR text

OCR often loses or changes the marks on letters (pradejo for pradėjo, hektary for hektarų). After OCR, the plugin uses a hunspell dictionary of calibre to correct these words:

- The book language selects the dictionary that calibre chose for the language. It can be a dictionary of calibre or a dictionary that you added with Edit book > Tools > Spelling > Download dictionaries. If calibre has no dictionary for the language, the plugin downloads one from the LibreOffice dictionaries. It uses the same function and nickname as that calibre dialog. calibre then shows it with its other dictionaries. The word repairs after OCR and the text layer check download it too, also with the correction off (the default). A language can have more than one dictionary, for example Serbian in Cyrillic and in Latin script. Another dictionary wins only if it knows clearly more of the OCR words, by 10 % of the sample or more. Without a book language, the same rule applies to all dictionaries.
- Only a word that the dictionary does not know can change. The plugin tries up to three letter changes. A letter can change to a letter with the same base letter, for example e to ė or ę, or l to ł. The alphabet comes from the `TRY` line of the `.aff` file. If the file has no `TRY` line, the letters of the word list give the alphabet. A few OCR confusions are also possible (y to ų, c to o, j to į).
- A letter with a wrong mark changes to a letter with a correct mark of the language, for example é to ė in Lithuanian. The plugin does not remove a mark. Only when the language has no marked form of the letter, the mark goes (ô to o in Lithuanian).
- A mark on the same side of the letter costs less than a mark on the other side. OCR finds the side (above or below) more reliably than the shape, so é gives ė before ę, and ü gives ū before ų. The Unicode class of the mark gives its side.
- The change with the lowest cost wins: a wrong mark costs less than a missing mark.
- A speck of the paper can give a mark between two words of a sentence, as in "jau • reikia" or "jau* reikia". The mark goes when the dictionary knows both words. A row of such marks and the stars of a book with star notes stay.
- OCR can read the low quote mark as a comma or a dot, and the high one as a star. The other mark of the pair shows the error, as in ",.Vagos“" for "„Vagos“".
- OCR can read "į" as an open brace, as in "{domu" for "įdomu". The dictionary must know the new word, and a book with a closing brace does not change.
- OCR can read "//" as one "H", as in "the title. H The Journal". The slashes come back only in a book that has slashes at other places too.
- Spaced type gives spaces between the digits of years, as in "19 0 4—1 973". The digits join when two years with a dash stand there.
- A text layer can lose the space after a comma or a sentence. The space comes back when the dictionary knows the words on both sides.
- A line break can split a word: "sody- bas" or "sody bas". If the joined word is in the dictionary, or a change of marks makes it known, the two parts become one word. Without a hyphen, the plugin joins the parts only if one of them is not a valid word alone.
- OCR can give ¬ or ‐ for the hyphen at the end of a line. The plugin reads these as a hyphen. An en dash (–) is punctuation, so it stays.
- For "X- Y" with a joined word that the dictionary does not know, the plugin decides in this order:
  1. The document shows "XY" or "X-Y" more often: that form wins, as in calibre's reflow.
  2. Both parts are valid words: the text stays as OCR gave it. This keeps a suspended hyphen, as in "Vor- und Nachteile".
  3. Another form of the word is in the document (Vilkapėdis for Vilkapė- džio): the parts become one word.
  4. The hyphenation patterns of calibre allow a break at this point: the parts become one word.
  5. Otherwise "X-Y" stays.
- A capital letter after the hyphen (Baden- Württemberger) shows a compound, so only the space goes.
- Some languages (Polish, Czech, Portuguese and others) repeat the hyphen of a compound at the start of the next line: "biało- -czerwony". The plugin keeps only one hyphen: "biało-czerwony".
- A word that is still unknown gets a second check with the suggestions of the dictionary. The plugin accepts a suggestion only with three conditions. It is a small edit, no other suggestion is as good, and the suggested word is also in the document. Thus a correct word that the dictionary does not know (colour in an en-US dictionary) does not change. In tests, this check rarely applies, because many suggestions are equally good. Letter frequency from the `TRY` line breaks a tie. If two changes have the same score, the word stays as OCR gave it.

We tested two Lithuanian book pages (about 440 words). The character error rate went from 6.0 % to 2.6 %, and the word error rate from 38.7 % to 18.3 %. It cannot correct a wrong word that is in the dictionary (manta for mantą).

### OCR language support

By default the language comes from the book metadata. The **OCR language** (`--pdf-ocr-language`, the list "OCR language model" in the Convert dialog) sets another language; the dialog lists the languages of the chosen engine. Tesseract uses the `tessdata_fast` model of the language. When the book has no language, the plugin finds it from the frequent words of some pages or from their script. It writes the language into the book metadata (`dc:language`), because calibre would write its own interface language. An OCR language from the dialog also goes into the metadata of a book without a language.

For PaddleOCR, the plugin maps ISO 639-1 codes to PaddleOCR models. To find the language, PaddleOCR reads the sample with the `latin` model, which also reads English, Chinese and Japanese. Then it reads the sample with the `eslav` model for Cyrillic. It cannot find the other scripts, so set the language of such a book. A book whose language the plugin does not find uses the `latin` model.

| Languages | OCR Model |
|-----------|-----------|
| English, Chinese, Japanese, Lithuanian, Latvian, Estonian, Polish, Czech, German, French, Spanish, Italian, Portuguese, Dutch, Swedish, Danish, Norwegian, Finnish, Turkish, etc. | `latin` |
| Russian, Ukrainian, Bulgarian, Serbian, Belarusian | `eslav` |
| Korean | `korean` |
| Arabic | `arabic` |
| Greek | `greek` |
| Hindi, Tamil, Telugu, Thai | dedicated models |
| Vietnamese | none, so Tesseract reads the book |

The plugin downloads a model from HuggingFace (~8 MB per language) when a conversion needs it.

## File Structure

```
calibre-pdf-ocr-<version>.zip
├── __init__.py                 # Plugin class + options (cheap to import)
├── convert_flow.py             # Conversion of one PDF: the order of the routes and the repairs after each
├── pdf_ocr_converter.py        # GUI widget for the Convert dialog (PluginWidget); calibre finds it by this name
├── route.py                    # Text layer check, engine choice, OCR language, preview copy
├── downloads.py                # Download of a pinned file, download locks
├── conversion_cache.py         # PDF tool output and spelling dictionary of one conversion
├── ocr_cache.py                # Disk cache of the OCR output of each page, for both engines
├── language.py                 # Language of a book without one, from the frequent words of a text
├── quality.py                  # Quality check of the finished book for the log; it changes nothing
├── report.py                   # Report in the conversion log
├── engines/
│   ├── __init__.py             # Interface of the OCR engines
│   ├── page_run.py             # Parallel page jobs of each engine, with a second try of a failed page
│   ├── paddle/                 # PaddleOCR engine
│   │   ├── __init__.py         # The only entry from the other modules: engine choice, book model
│   │   ├── models.py           # Models of each language, their downloads, dict.txt from inference.yml, ONNX Runtime of calibre
│   │   ├── onnx.py             # Calls of the ONNX Runtime library with ctypes
│   │   ├── reading.py          # Text lines of a page image, their letters and words
│   │   ├── ocr.py              # The OCR lines of each page for the book model
│   │   └── foreign_words.py    # Second read of the words of other languages and scripts
│   └── tesseract/              # Tesseract engine
│       ├── book.py             # Whole PDF: page images, parallel page jobs, language search
│       ├── page_ocr.py         # One page: Tesseract TSV, turned or unreadable pages, lost lines, drop caps
│       ├── word_reread.py      # Second read of words with digits among letters
│       ├── line_reread.py      # Second read of lines with unknown words, with the best model
│       ├── foreign_marks.py    # Marks of other languages in names, such as ö and ł
│       ├── second_read.py      # The read of small parts of the pages for these two
│       ├── layout.py           # Footnote marks and OCR marks
│       └── binary.py           # Tesseract program and language models: search and downloads
├── model/                      # Book model, the same for the text layer and for each engine
│   ├── book_model.py           # Pages, lines with roles, words with boxes, styles and confidence, and blocks
│   ├── layer_model.py          # Book model from the lines of a text layer or of PaddleOCR
│   ├── convert.py              # HTML, pictures and OPF of the book from its model
│   ├── model_html.py           # Blocks of the book from the model: paragraphs, headings, footnotes, verse
│   ├── model_outline.py        # PDF bookmarks and their headings
│   ├── model_separators.py     # Rows of stars between scenes and above poems
│   ├── model_contents.py       # Entries of the printed table of contents and their titles in the book
│   ├── model_geometry.py       # Line measures, margins and columns of a page
│   ├── model_insets.py         # Short texts in small type beside the text
│   ├── model_furniture.py      # Running heads, page numbers, page offset and OCR noise
│   ├── model_labels.py         # Order of the chapter numbers and the chapter labels
│   └── model_writer.py         # HTML of the blocks
├── page/
│   ├── common.py               # Values and small helpers for the pages of a PDF
│   ├── ink_pictures.py         # Picture search in a page image
│   ├── picture_cut.py          # Pictures cut from the page image, picture captions
│   ├── tables.py               # Tables of a scanned page: the search in the page image, the cells, and the HTML tables
│   ├── turned.py               # Upright image of a turned page for PaddleOCR and its picture search
│   └── font_style.py           # Bold and italic words of a scanned page, from the width and the slant of their strokes
├── searchable/
│   ├── hidden_text.py          # Text layer checks of a PDF, and the repair of split words after calibre's reflow
│   ├── scan_pages.py           # OCR of the pages without text in a PDF with a text layer
│   ├── layer_lines.py          # Text layer lines that fill the lines that OCR did not read
│   ├── foreign_lines.py        # OCR of the lines in another language of an OCR text layer
│   ├── lost_lines.py           # OCR of the lines that an OCR text layer lost
│   └── layer_pictures.py       # Pictures of a searchable PDF
├── repair/
│   ├── structure.py            # Chapter headings, running heads, contents pages, page list, table of contents
│   ├── word_repair.py          # Word repairs after OCR: paragraph and hyphen joins, merged words, text layer repairs
│   └── spelling.py             # Spelling dictionaries and autocorrect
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
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/det.onnx` | Detection model; a new pinned model replaces it |
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/{lang}/` | Per-language rec.onnx, inference.yml and the dict.txt that the plugin writes from it |
| `{calibre_config}/plugins/pdf_ocr_deps/tessdata_fast/`, `tessdata_best/` | Tesseract language models (`<lang>.traineddata`) of each engine choice |
| `{calibre_config}/plugins/pdf_ocr_deps/tesseract/tesseract-ocr-w64-portable-<version>/` | The plugin's own Tesseract on Windows; a conversion removes the folders of older versions one day after the new version came |
| `{calibre_config}/plugins/pdf_ocr_deps/ocr_cache/` | The OCR cache: the OCR output of each page, about 300 MB |

Up to 1.27.0, the plugin downloaded another OCR library into `pdf_ocr_deps/`. The next conversion removes it.

Up to 1.7.0, the name of the plugin was "PDF Oxide Converter", and it used `pdf_oxide_deps/`. You can delete that directory. Copy `ocr_models/` from it first, so that the plugin does not download the models again. `install.sh` moves the old `PDF Oxide Converter.zip` aside.

## Building from Source

The plugin does not need a Rust build. One zip serves Windows, Linux and macOS.
The zip has no OCR program and no model. The first OCR downloads them, so it needs a network connection.
After that, OCR needs no network.

`ocr_models.json` pins the PaddleOCR models. Each URL
has a HuggingFace commit instead of `main`, and `engines/paddle/models.py` accepts a file only with
its SHA-256. A model file that is already on disk with the correct SHA-256 needs
no download. To change a model, update the commit and the SHA-256 in
`ocr_models.json`, and run `python tools/check_models.py`.

The `check-deps` workflow checks each pinned model, and the `e2e` workflow converts test PDFs with both engines.
A monthly run shows a notice when the model repositories have new commits.

We tested full conversions with calibre 9.19 on Windows, and with calibre 7.20, 8.8, 9.0, 9.15, 9.16, 9.19, 9.20 and 9.21 on Linux x86_64. On macOS, we tested only PaddleOCR, with calibre 9.20 on Apple silicon and Intel.

## Report a Problem

Read [CONTRIBUTING.md](CONTRIBUTING.md) before you open an issue or a pull request. Search the open and the closed issues first. **Do not attach the PDF**: most books are under copyright, and we cannot accept them. Attach the conversion log.

Each conversion writes a report into the conversion log (Jobs > Show job details in calibre). Please attach the log to a bug report. The report has:

- at the start:
  - the versions of the plugin, calibre, the operating system and Python;
  - the plugin options;
  - the PDF file name (not its folder) and its size;
  - the pdfinfo data of the PDF, such as the producer, the page count and the page size;
- at the end, after "PDF OCR: summary":
  - the route: calibre text layer, Tesseract OCR or PaddleOCR;
  - the text layer check;
  - the OCR engine with its version and path, and the OCR models with their SHA-256;
  - the spelling dictionary;
  - the pages and the failed pages;
  - the OCR time and the time of the plugin;
- in the same summary, a quality check of the finished book (`quality.py`), which changes nothing:
  - the number of paragraphs that end inside a sentence, with up to three examples;
  - the number of words that a hyphen still splits;
  - the share of lower-case words that the installed dictionary does not know (names do not count);
  - after OCR of a PDF with a text layer, the share of the text layer words that are also in the OCR text, and for a text layer book, in the book text;
  - advice when a number is bad, for example to check the OCR language or to try Tesseract best.
- last, after "PDF OCR: check in the book", a short list of what to check, with the PDF page numbers: a preview, the language that the plugin found, a text layer that Tesseract replaced, turned pages, pages that stay pictures, failed pages and the advice of the quality check. calibre then writes the steps of the output format.

The repairs after OCR change only clear cases. The quality check shows the number of unclear cases that stay. With this number, you can decide that you check the book or change a setting.

The report does not have the title, the author or the full path of the PDF.

## Known Issues

- **Pictures that the plugin does not find** — A chart with thin, light lines can have too little ink. Then it is not in the book.
- **Tables that the plugin does not find** — a table with light text on dark cells stays a picture. A table without lines needs three rows. In a table without lines, a cell with two lines of text becomes two rows. A table without a frame, with lines only between the rows, stays text. The book model of a PDF with a text layer finds no tables, so it gives a table as text.
- **Bold and italics that the plugin does not find** — a two-letter italic word, such as "me", is italic only next to another italic word. A word in capitals is never italic. The book model of a PDF with a text layer keeps the styles of the text layer only.
- **Captions that the plugin does not find** — a caption with more than 8 words, or wider than 80 % of its picture, stays in the text. A caption beside a picture, not above or below it, stays in the text too.
- **Chapter titles that the plugin does not find** — a title that is a part of a picture, as in some old books, is not text. A title in the middle of a page needs a blank line above it and the look of the other titles.
- **PaddleOCR** — a conversion needs up to 2.3 GB of memory. The book has no raised note marks inside a line. In short Arabic lines, the model sometimes misses digits and brackets. The models do not have the Vietnamese letters with two marks, such as "ế". Tesseract reads a Vietnamese book, also when you select PaddleOCR. Without Tesseract, PaddleOCR reads it, and many words are wrong.
- **Word repairs need a dictionary** — the plugin downloads the dictionary of the book language. If the download fails, or the LibreOffice dictionaries have no dictionary for the language, the word repairs after OCR do not run.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). AI agents also read [AGENTS.md](AGENTS.md).

## License

Licensed under the [GNU General Public License, version 3](LICENSE) (GPL-3.0), the same license as calibre. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists the third-party components and their licenses.
