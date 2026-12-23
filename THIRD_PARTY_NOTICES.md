# Third-party components

PDF OCR Converter itself is licensed under the GNU General Public License,
version 3 (GPL-3.0), the same license as calibre (see `LICENSE`). It uses the
following components.

## Downloaded on Windows when no new Tesseract is installed (not bundled)

| Component | License | Source |
|-----------|---------|--------|
| [Tesseract](https://github.com/tesseract-ocr/tesseract) 5.5.5, a portable Windows build with the files of the official installer | Apache-2.0 (`doc/LICENSE` in the zip); the DLL files in it come from MSYS2 packages with their own licenses | Releases of [andriusval/tesseract](https://github.com/andriusval/tesseract/releases), made by the official workflow "Cross build for Windows" on the branch `nsis-portable-zip`; version, URL and SHA-256 in `tesseract_bin.json` |

It is stored in `{calibre_config}/plugins/pdf_ocr_deps/tesseract/`.

## Downloaded on first OCR use (not bundled)

| Component | License | Source |
|-----------|---------|--------|
| PaddleOCR PP-OCRv6 small text detection and recognition models (ONNX) | Apache-2.0 | [PaddlePaddle](https://huggingface.co/PaddlePaddle), commits in `ocr_models.json` |
| PaddleOCR PP-OCRv5 mobile recognition models for the other scripts (ONNX) | Apache-2.0 | [PaddlePaddle](https://huggingface.co/PaddlePaddle), commits in `ocr_models.json` |

The models are stored in `{calibre_config}/plugins/pdf_ocr_deps/ocr_models/`.

## Provided by Calibre (not bundled)

| Component | License |
|-----------|---------|
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT |
| [calibre](https://calibre-ebook.com/) | GPL-3.0 |

The plugin runs inside calibre, subclasses its PDF Input and calls its Python
API, so it uses the license of calibre, GPL-3.0. The components above keep
their own licenses (MIT, Apache-2.0 and others), which are compatible with
GPL-3.0.
