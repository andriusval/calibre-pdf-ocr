"""PDF OCR Converter options widget for Calibre's conversion dialog.

Imported lazily: PDFOCRPlugin.gui_configuration_widget() for the single
Convert dialog, and Calibre's bulk-convert defaults look up
calibre_plugins.pdf_ocr.pdf_ocr_converter.PluginWidget by the plugin name.
"""

from qt.core import (
    QCheckBox, QComboBox, QFormLayout, QLabel, QWidget,
)

from calibre.gui2.convert import Widget

from calibre_plugins.pdf_ocr import OCR_MODELS
from calibre_plugins.pdf_ocr.deps import LANG_TO_OCR, ocr_model_for


class PluginWidget(Widget):
    """Options panel shown in Calibre's conversion dialog."""

    TITLE       = 'PDF OCR Input'
    HELP        = 'Options for the PDF OCR converter'
    COMMIT_NAME = 'pdf_ocr_input'
    ICON        = 'mimetypes/pdf.png'

    def __init__(self, parent, get_option, get_help, db=None, book_id=None):
        # Tell the base Widget which option names we manage
        Widget.__init__(self, parent, [
            'pdf_ocr_images',
            'pdf_ocr_detect_headings',
            'pdf_ocr_force_ocr',
            'pdf_ocr_language',
            'pdf_ocr_page_by_page',
        ])
        self.db = db
        self.book_id = book_id

        # Populate the images combo box from option choices
        for choice in get_option('pdf_ocr_images').option.choices:
            self.opt_pdf_ocr_images.addItem(choice)

        self._fill_ocr_languages()

        self.initialize_options(get_option, get_help, db, book_id)

    def setupUi(self, _parent):
        """Create the UI widgets programmatically (no .ui file needed)."""
        layout = QFormLayout(self)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # ── Images ─────────────────────────────────────────────────────
        self.opt_pdf_ocr_images = QComboBox(self)
        layout.addRow(QLabel('Image handling:'), self.opt_pdf_ocr_images)

        # ── Detect headings ────────────────────────────────────────────
        self.opt_pdf_ocr_detect_headings = QCheckBox(
            'Detect headings from font size', self
        )
        layout.addRow(self.opt_pdf_ocr_detect_headings)

        # ── Force OCR ──────────────────────────────────────────────────
        self.opt_pdf_ocr_force_ocr = QCheckBox(
            'Force OCR (ignore text layer)', self
        )
        layout.addRow(self.opt_pdf_ocr_force_ocr)

        # ── OCR language ───────────────────────────────────────────────
        self.opt_pdf_ocr_language = QComboBox(self)
        layout.addRow(QLabel('OCR language:'), self.opt_pdf_ocr_language)

        # ── Page by page ───────────────────────────────────────────────
        self.opt_pdf_ocr_page_by_page = QCheckBox(
            'Process page by page (less memory)', self
        )
        layout.addRow(self.opt_pdf_ocr_page_by_page)

        self.setLayout(layout)

    def _book_language(self):
        # Calibre keeps book languages as ISO 639-2 codes, and LANG_TO_OCR uses ISO 639-1 codes.
        if self.db is None or self.book_id is None:
            return None
        try:
            langs = self.db.new_api.field_for('languages', self.book_id)
        except Exception:
            return None
        if not langs:
            return None
        from calibre.utils.localization import lang_as_iso639_1
        return lang_as_iso639_1(langs[0]) or langs[0]

    def _fill_ocr_languages(self):
        lang = self._book_language()
        if lang:
            auto = f'Auto: book language {lang} → {ocr_model_for(lang)}'
        elif self.book_id is None:
            auto = "Auto: from the language of each book"
        else:
            auto = f'Auto: no book language → {ocr_model_for(None)}'
        self.opt_pdf_ocr_language.addItem(auto, 'auto')
        for model in OCR_MODELS:
            codes = sorted(c for c, m in LANG_TO_OCR.items() if m == model)
            shown = ', '.join(codes[:8]) + (', …' if len(codes) > 8 else '')
            label = f'{model} ({shown})' if codes else model
            self.opt_pdf_ocr_language.addItem(label, model)

    def get_value_handler(self, g):
        # The combo box shows labels, so the option value comes from the item data.
        if g is self.opt_pdf_ocr_language:
            return g.currentData() or 'auto'
        return Widget.get_value_handler(self, g)

    def set_value_handler(self, g, val):
        if g is self.opt_pdf_ocr_language:
            idx = g.findData(val or 'auto')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        return Widget.set_value_handler(self, g, val)
