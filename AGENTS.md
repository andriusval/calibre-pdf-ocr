# Rules for AI agents

Read [CONTRIBUTING.md](CONTRIBUTING.md) completely before you change code, open an issue, open a pull request (PR) or write a comment. The rules in it apply to you. This file gives the most important rules again.

## Rules that you must not break

- Never attach, upload or link a PDF, a scan or a book file from the library or the disk of your person.
- Never add a PDF, a scan or a book file to the repository, also not as a test file.
- Do not open an issue, a PR or a comment without the approval of your person.
- Do not open an issue before you search the open and the closed issues for the same problem.
- Write in English, and follow the writing rules in CONTRIBUTING.md. Run `python3 tools/check_text.py` on each text before you post it.
- Do not add AI attribution lines to commits or PRs.
- Give only the results of tests that ran. Do not guess a test result.
- Do not change the version in `__init__.py`.
- Do not tune a rule or a limit to one book, and do not put book names into the code. See "Rules must be general" in CONTRIBUTING.md.

## Before an issue

1. Search the open and the closed issues for the same problem, for example with `gh issue list --state all --search "<words>"`.
2. If an issue about the same problem exists, add your data to it with the approval of your person. Do not open a new issue.
3. Give the links of similar issues in the "Similar issues" field.
4. Use the issue form, and fill in each field.
5. Attach the conversion log, not the PDF.
6. Remove private data from the log.

## Before a pull request

1. For a new feature or a large change, make sure that a maintainer agreed to it in an issue.
2. Run the local checks in CONTRIBUTING.md, section "Test".
3. Make sure that your person converted real PDF files with the change in calibre.
4. Fill in the PR template.

## Code map

calibre loads the plugin from a zip. `build.py` puts the files into the zip with their folders, without `tools/`, `tests/`, `.github/` and the docs.

| File | Content |
|---|---|
| `__init__.py` | The plugin class (a subclass of calibre's `PDFInput`) and its options. calibre imports it at each start, so it must stay light. |
| `convert_flow.py` | The conversion of one PDF: the order of the routes (book model of the text layer, Tesseract, PaddleOCR, calibre's reflow) and the repairs after each route. |
| `pdf_ocr_converter.py` | The OCR group of the Convert dialog. calibre finds the bulk convert widget by this module name, so it stays at the root. |
| `route.py` | The text layer check, the choice of the route and the OCR engine, the OCR language and the preview copy. |
| `downloads.py` | The download of a file with a pinned SHA-256, the download locks, and the removal of the folders of older versions. |
| `conversion_cache.py` | The cache of one conversion: the pdftotext and pdftohtml output of the PDF and the loaded spelling dictionary, so that each step does not get them again. |
| `ocr_cache.py` | The disk cache of the OCR output of each page, for both engines. Each engine makes its own key. |
| `language.py` | The language of a book without one, from the frequent words of a text or from the script of sample pages, with any engine. |
| `engines/__init__.py` | The interface `Engine` of the OCR engines. The routes ask an engine for its abilities, not for its name. |
| `engines/page_run.py` | The page jobs of an OCR run, for each engine: the parallel reads, the second try of a failed page, and the failures in the log. |
| `engines/paddle/` | The Paddle engine: the PaddleOCR models in calibre's ONNX Runtime. `__init__.py` has the class `Paddle` and is the only entry for the other modules. `models.py` downloads the models, writes the `dict.txt` of a model from its `inference.yml` and finds calibre's ONNX Runtime library. `onnx.py` calls that library with `ctypes`, `reading.py` finds the text lines of a page image and reads their letters, and `ocr.py` gives the lines of each page to the book model (`layer_model.book_from_lines`), so the HTML step is the same as for Tesseract. `foreign_words.py` reads the words of other languages and scripts again, for the Tesseract route and an OCR text layer. |
| `engines/tesseract/` | The Tesseract engine. `__init__.py` has the class `Tesseract`, `book.py` reads a whole PDF, `page_ocr.py` one page, `layout.py` removes the footnote marks and the OCR marks, `binary.py` finds and downloads Tesseract and its models, `word_reread.py` reads the words with digits among letters again, `line_reread.py` reads the lines with unknown words again with the best model, also for PaddleOCR, and `second_read.py` reads the parts of the pages for both. `foreign_marks.py` gives names the marks of other languages, also for a text layer, when `engines/paddle/foreign_words.py` cannot run. |
| `model/` | The book model, which all routes share. `book_model.py` keeps what OCR or the text layer gives for each page (lines with roles, words with boxes, styles and confidence) and writes it as JSON with `PDF_OCR_DUMP_MODEL`. `layer_model.py` makes the model from the lines of a text layer or of PaddleOCR. `convert.py` makes the HTML, the pictures and the OPF from a model. `model_html.py` finds the blocks of the book (`classify`), `model_outline.py` reads the PDF bookmarks and finds their headings, `model_contents.py` reads the printed table of contents and finds its titles on the pages, `model_separators.py` repairs the rows of stars between scenes, `model_geometry.py` has the line measures and the columns of a page, `model_furniture.py` finds the running heads, the page numbers, the page offset and the noise, `model_captions.py` gives the captions to the photos, `model_insets.py` finds the short texts in small type beside the text of the book, `model_labels.py` repairs the chapter numbers and labels by their order and has the table of the ordinal words, `model_words.py` adds the lost spaces after marks and joins the names of a play that are in pieces, and `model_writer.py` writes the blocks as HTML (`write_html`), without calibre's reflow. |
| `page/common.py` | The values and the small helpers for the pages of a PDF, which all parts use. |
| `page/ink_pictures.py`, `page/picture_cut.py` | The picture search in a page image, the cut of the pictures and their captions. |
| `page/turned.py` | The upright image of a page that is upside down or on its side, for PaddleOCR and its picture search. |
| `page/tables.py` | The tables of a scanned page: the search in the page image, the cells, and the HTML tables in the book. |
| `page/font_style.py` | The bold and italic words of a scanned page, from the width and the slant of their strokes. |
| `searchable/hidden_text.py` | The text layer checks of a PDF (searchable, OCR text), and the repair of the words that calibre's reflow leaves split. |
| `searchable/scan_pages.py` | The pages without text in a PDF with a text layer: OCR of these pages only, and their place in the book model. |
| `searchable/layer_lines.py` | The lines of the text layer that fill the lines that OCR did not read. |
| `searchable/lost_lines.py` | The lines that an OCR text layer lost: the search for ink between the lines, and OCR of only these pages. |
| `searchable/foreign_lines.py` | The lines of another language or script in an OCR text layer, such as a German summary: the search for them by their frequent words, and OCR of only their pages in that language. |
| `searchable/first_letters.py` | The large first letters that an OCR text layer lost: the search for their ink beside the line, and Tesseract on only these letters. |
| `searchable/layer_pictures.py` | The pictures of a searchable PDF: the picture search in the page images for the book model. |
| `repair/structure.py` | The chapter headings and the running heads of an OCR book, because calibre finds them only for English words. It also finds the printed contents pages. |
| `repair/word_repair.py` | The word repairs after OCR: paragraph and hyphen joins, merged words and text layer words. |
| `repair/spelling.py` | The spelling dictionaries and the autocorrect. |
| `quality.py` | The quality check of the finished book for the log. It changes nothing. |
| `report.py` | The report in the conversion log. |
| `ocr_models.json` | The PaddleOCR models, pinned to a HuggingFace commit, with SHA-256. |
| `tessdata_fast.json`, `tessdata_best.json` | The Tesseract language models, pinned to a commit, with SHA-256. |
| `tesseract_bin.json` | The portable Tesseract for Windows, with SHA-256. |
| `build.py`, `install.sh` | The plugin zip, and its installation for development. |
| `tools/check_models.py`, `tools/check_tessdata.py` | The checks of the pinned downloads (workflow `check-deps`). |
| `tests/load_plugin.py` | The package name of the plugin for the unit tests. Each test file imports it first. |
| `tests/test_model_html.py` | The unit tests of the book model rules, on small models that the tests make. |
| `tests/test_model_words.py` | The unit tests of the lost spaces after marks and of the names of a play in pieces. |
| `tests/test_layer_model.py` | The unit tests of the text layer reader, on small pdftohtml XML texts that the tests make. |
| `tests/test_scan_pages.py` | The unit tests of the pages without text in a PDF with a text layer. |
| `tests/test_lost_lines.py` | The unit tests of the lines that an OCR text layer lost. |
| `tests/test_foreign_lines.py` | The unit tests of the lines of another language in an OCR text layer. |
| `tests/test_first_letters.py` | The unit tests of the large first letters that an OCR text layer lost. |
| `tests/test_paddle.py` | The unit tests of the Paddle engine that need no model: the line search, the letters, the word places and the choice of the engine. |
| `tests/test_language.py` | The unit tests of the language search, with an engine that gives fixed texts. |
| `tests/test_engines.py` | The unit tests of the engine interface and of the route after an engine fails. |
| `tests/test_empty_page.py` | The unit tests of the second read of a page where Tesseract finds no text. |
| `tests/test_page_reads.py` | The unit tests of the second reads of one page: the lost lines, the large first letters and the scale of the boxes. |
| `tests/test_split_words.py` | The unit tests of the joins of the words that calibre's reflow leaves split. |
| `tests/test_second_read.py` | The unit tests of the second read of small parts of the pages. |
| `tests/test_letter_repairs.py` | The unit tests of the letters that OCR misreads and the dictionary shows. |
| `tests/test_foreign_marks.py` | The unit tests of the marks of other languages in names. |
| `tests/test_foreign_words.py` | The unit tests of the second read of the words of other languages and scripts. |
| `tests/test_report.py` | The unit tests of the progress in calibre's job list. |
| `tests/test_downloads.py` | The unit tests of the removal of older download versions, in a temporary folder. |
| `tests/make_pdfs.py`, `tests/run_e2e.py`, `tests/e2e_limits.json` | The e2e test (workflow `e2e`): PDF files from the Markdown texts in `tests/corpus/`, EPUB conversions, book structure checks and limits. |
| `tools/check_text.py`, `tools/ste100_check.py`, `tools/similar_issues.py` | The text checks of issues and PRs (workflows `pr-checks` and `issue-check`). |
