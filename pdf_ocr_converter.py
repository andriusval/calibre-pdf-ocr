"""PDF OCR Converter options widget for Calibre's conversion dialog.

Imported lazily: PDFOCRPlugin.gui_configuration_widget() for the single
Convert dialog, and Calibre's bulk-convert defaults look up
calibre_plugins.pdf_ocr.pdf_ocr_converter.PluginWidget by the plugin name.
"""

from qt.core import QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel

from calibre.gui2.convert.pdf_input import PluginWidget as CalibrePDFWidget

from calibre_plugins.pdf_ocr import OCR_MODELS, OCR_OPTIONS
from calibre_plugins.pdf_ocr.deps import LANG_TO_OCR, ocr_model_for


# The subclass shows the same fields as calibre's PDF Input, with an OCR group below them.
class PluginWidget(CalibrePDFWidget):

    TITLE       = 'PDF OCR input'
    COMMIT_NAME = 'pdf_ocr_input'

    def setupUi(self, form):
        CalibrePDFWidget.setupUi(self, form)
        box = QGroupBox('OCR (PDFs without a text layer)', self)
        layout = QFormLayout(box)
        self.opt_pdf_ocr_force_ocr = QCheckBox('Force OCR (ignore the text layer)', box)
        layout.addRow(self.opt_pdf_ocr_force_ocr)
        self.opt_pdf_ocr_language = QComboBox(box)
        layout.addRow(QLabel('OCR language:', box), self.opt_pdf_ocr_language)
        self.opt_pdf_ocr_no_spell_correction = QCheckBox('No spelling correction of OCR words', box)
        layout.addRow(self.opt_pdf_ocr_no_spell_correction)
        grid = self.layout()
        grid.addWidget(box, grid.rowCount(), 0, 1, grid.columnCount())

    def initialize_options(self, get_option, get_help, db=None, book_id=None):
        # calibre's widget names only its own options, so the OCR options join the list here.
        if OCR_OPTIONS[0] not in self._options:
            self._options = list(self._options) + list(OCR_OPTIONS)
            for name in OCR_OPTIONS:
                self.connect_gui_obj(getattr(self, 'opt_' + name))
            self._fill_ocr_languages()
        CalibrePDFWidget.initialize_options(self, get_option, get_help, db, book_id)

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
        return CalibrePDFWidget.get_value_handler(self, g)

    def set_value_handler(self, g, val):
        if g is self.opt_pdf_ocr_language:
            idx = g.findData(val or 'auto')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        return CalibrePDFWidget.set_value_handler(self, g, val)
