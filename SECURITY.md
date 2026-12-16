# Security policy

The plugin reads PDF files from any source. Treat each PDF as hostile input. This page tells what the plugin does to protect you, what it does not do, and how to report a problem.

## Report a vulnerability

Do not open a public issue for a security problem. Send it through a private security advisory of this repository: open the **Security** tab, then **Report a vulnerability** (<https://github.com/andriusval/calibre-pdf-ocr/security/advisories/new>).

Give the plugin version, the calibre version, the operating system and the steps. If a crafted PDF shows the problem, attach it to the advisory only. Do not attach a book that is not yours to share. We try to answer within one week. We fix a confirmed problem before we tell the public about it.

## Supported versions

Only the newest plugin version gets security fixes.

## What the plugin does to protect you

- **PDF files.** The plugin reads a PDF with the programs of calibre, with Tesseract and with pdf_oxide. It does not run the JavaScript of a PDF, and it does not open the links of a PDF. A fault in one of these programs is a fault of that program. Use the newest calibre and the newest plugin version.
- **Downloads.** The plugin pins each download to a version and a SHA-256. These are the pdf_oxide wheels (`requirements.txt`), the OCR models (`ocr_models.json`, `tessdata_*.json`) and the portable Tesseract for Windows (`tesseract_bin.json`). It does not use a file with a different SHA-256. The workflow `check-deps` checks these pins.
- **Exceptions.** calibre downloads the spelling dictionaries from its own catalog, with its own code. On each system, the plugin first uses a Tesseract 5.5 or newer that you installed. On Windows, it downloads the pinned portable Tesseract only when it finds no such program.
- **Files on your computer.** The plugin writes its downloads and its OCR cache only to `plugins/pdf_ocr_deps` in the calibre configuration folder. The conversion writes its other files to its own temporary folder.

## What the plugin does not do

- **Time and memory.** A PDF can use much time and memory, for example with many pages or very large images. The plugin has no time limit of its own. calibre runs each conversion as a separate job, so you can stop it in the calibre Jobs list.
- **Other programs.** The plugin does not check the SHA-256 of a Tesseract program that you installed.

If one of these protections fails, that is a vulnerability. Report it as this page tells.
