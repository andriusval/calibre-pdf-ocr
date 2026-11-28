"""PDF OCR Converter options widget for Calibre's conversion dialog.

Imported lazily: PDFOCRPlugin.gui_configuration_widget() for the single
Convert dialog, and Calibre's bulk-convert defaults look up
calibre_plugins.pdf_ocr.pdf_ocr_converter.PluginWidget by the plugin name.
"""

from qt.core import QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel, QLineEdit, Qt

from calibre.gui2.convert.pdf_input import PluginWidget as CalibrePDFWidget

from calibre_plugins.pdf_ocr import (ENGINE_TIPS, OCR_ENGINES, OCR_MODELS, OCR_OPTIONS, PAGE_SCANS, SPELL_MODES,
                                     TESSERACT_DOWNLOADS)
from calibre_plugins.pdf_ocr.deps import LANG_TO_OCR, ocr_model_for

# Item tool tips, so that each choice explains itself in the list.
PAGE_SCAN_TIPS = {
    'skip': 'Do not extract the scanned images. About ten times faster. The book has only the text, '
            'without illustrations, as they are part of the scans.',
    'remove': 'Extract the images, then remove the images that cover a full page. Smaller images stay. Slow.',
}

SPELL_TIPS = {
    'auto': 'On for PDFOxide, which often loses accents (pradejo to pradėjo), and for a PDF with a text layer. '
            'Off for Tesseract, because in our test the correction did not reduce its errors.',
    'on': 'Correct the OCR words of both engines with the dictionary of the book language.',
    'off': 'Keep the OCR words as the engine gave them. The plugin downloads no dictionary.',
}
# A missing dictionary is downloaded only when the correction runs, so the tool tips say when that is.
DOWNLOAD_TIP = ('If calibre has no dictionary for the book language, the plugin downloads it once from the '
                'LibreOffice dictionaries, as Edit book > Download dictionaries does.')
SPELL_TIPS['auto'] += ' With PDFOxide or a text layer: ' + DOWNLOAD_TIP[0].lower() + DOWNLOAD_TIP[1:]
SPELL_TIPS['on'] += ' ' + DOWNLOAD_TIP


# The subclass shows the same fields as calibre's PDF Input, with an OCR group below them.
class PluginWidget(CalibrePDFWidget):

    TITLE       = 'PDF OCR input'
    COMMIT_NAME = 'pdf_ocr_input'

    def setupUi(self, form):
        CalibrePDFWidget.setupUi(self, form)
        box = QGroupBox('OCR (PDFs without a text layer)', self)
        layout = QFormLayout(box)
        self.opt_pdf_ocr_engine = QComboBox(box)
        for value, text in OCR_ENGINES:
            self.opt_pdf_ocr_engine.addItem(text, value)
            tip = ENGINE_TIPS.get(value) or ENGINE_TIPS['tesseract'] + '\n' + ENGINE_TIPS['pdf_oxide']
            self.opt_pdf_ocr_engine.setItemData(self.opt_pdf_ocr_engine.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        layout.addRow(QLabel('OCR engine:', box), self.opt_pdf_ocr_engine)
        self.opt_pdf_ocr_tesseract_path = QLineEdit(box)
        self.opt_pdf_ocr_tesseract_path.setPlaceholderText('Empty: look in PATH and the usual folders')
        layout.addRow(QLabel('Tesseract path:', box), self.opt_pdf_ocr_tesseract_path)
        self.tesseract_status = QLabel(box)
        self.tesseract_status.setWordWrap(True)
        # The user can copy the install command from the label.
        self.tesseract_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addRow(self.tesseract_status)
        self.opt_pdf_ocr_tesseract_path.editingFinished.connect(self.update_tesseract_status)
        self.opt_pdf_ocr_tesseract_download = QComboBox(box)
        for value, text in TESSERACT_DOWNLOADS:
            self.opt_pdf_ocr_tesseract_download.addItem(text, value)
        layout.addRow(QLabel('Tesseract download (Windows):', box), self.opt_pdf_ocr_tesseract_download)
        self.opt_pdf_ocr_tesseract_download.currentIndexChanged.connect(self.update_tesseract_status)
        self.update_tesseract_status()
        self.opt_pdf_ocr_force_ocr = QCheckBox('Force OCR (read the page images, not the text layer)', box)
        layout.addRow(self.opt_pdf_ocr_force_ocr)
        self.opt_pdf_ocr_language = QComboBox(box)
        layout.addRow(QLabel('OCR language:', box), self.opt_pdf_ocr_language)
        self.opt_pdf_ocr_spell_correction = QComboBox(box)
        for value, text in SPELL_MODES:
            self.opt_pdf_ocr_spell_correction.addItem(text, value)
            self.opt_pdf_ocr_spell_correction.setItemData(self.opt_pdf_ocr_spell_correction.count() - 1,
                                                          SPELL_TIPS[value], Qt.ItemDataRole.ToolTipRole)
        layout.addRow(QLabel('Spelling correction:', box), self.opt_pdf_ocr_spell_correction)
        grid = self.layout()
        grid.addWidget(box, grid.rowCount(), 0, 1, grid.columnCount())
        scans = QGroupBox('Searchable PDFs (scanned pages with invisible OCR text)', self)
        layout = QFormLayout(scans)
        self.opt_pdf_ocr_page_scans = QComboBox(scans)
        for value, text in PAGE_SCANS:
            self.opt_pdf_ocr_page_scans.addItem(text, value)
            self.opt_pdf_ocr_page_scans.setItemData(self.opt_pdf_ocr_page_scans.count() - 1, PAGE_SCAN_TIPS[value], Qt.ItemDataRole.ToolTipRole)
        layout.addRow(QLabel('Page scans:', scans), self.opt_pdf_ocr_page_scans)
        grid.addWidget(scans, grid.rowCount(), 0, 1, grid.columnCount())
        self.page_scans_box = scans
        self.opt_pdf_engine.currentIndexChanged.connect(self.update_page_scans)
        self.update_page_scans()

    def update_tesseract_status(self):
        from calibre_plugins.pdf_ocr.tesseract import find_tesseract
        setting = self.opt_pdf_ocr_tesseract_path.text().strip()
        path, version, from_setting = find_tesseract(setting)
        own = self._own_tesseract() if not from_setting and (not path or version[:2] < (5, 5)) else None
        if own:
            self.tesseract_status.setText(own)
        elif path:
            note = '' if not setting or from_setting else f' (the path {setting} does not work)'
            self.tesseract_status.setText(f'Tesseract {version[0]}.{version[1]} found: {path}{note}')
        else:
            from calibre_plugins.pdf_ocr import tesseract_install_hint
            self.tesseract_status.setText('Tesseract 4 or newer is not found, so OCR uses PDFOxide. Tesseract makes '
                                          'about half as many errors and keeps the paragraphs. '
                                          + tesseract_install_hint())

    def _own_tesseract(self):
        # Returns the status text of the plugin's own Windows Tesseract, or None when it is not used.
        from calibre.constants import iswindows
        download = getattr(self, 'opt_pdf_ocr_tesseract_download', None)
        if not iswindows or download is None or download.currentData() == 'off':
            return None
        try:
            from calibre.customize.ui import find_plugin
            from calibre.utils.logging import default_log
            from calibre_plugins.pdf_ocr.tesseract import bundled_info, bundled_tesseract
            plugin_path = find_plugin('PDF OCR Converter').plugin_path
            info = bundled_info(plugin_path)
            exe = bundled_tesseract(plugin_path, default_log, download=False)
        except Exception:
            return None
        if exe:
            return f"Tesseract {info['version']} of the plugin: {exe}"
        return (f"Tesseract 5.5 or newer is not installed, so the plugin downloads Tesseract {info['version']} "
                f"(about {info['size'] // 1000000} MB) at the first OCR.")

    def update_page_scans(self):
        from calibre_plugins.pdf_ocr.textlayer import calibre_has_fix
        # The calibre engine of calibre after 9.19 does not extract the page scans, so the choice has no effect there.
        self.page_scans_box.setVisible(not (calibre_has_fix() and self.opt_pdf_engine.currentText() == 'calibre'))

    def initialize_options(self, get_option, get_help, db=None, book_id=None):
        # calibre's widget names only its own options, so the OCR options join the list here.
        if OCR_OPTIONS[0] not in self._options:
            self._options = list(self._options) + list(OCR_OPTIONS)
            for name in OCR_OPTIONS:
                self.connect_gui_obj(getattr(self, 'opt_' + name))
            self._fill_ocr_languages()
        CalibrePDFWidget.initialize_options(self, get_option, get_help, db, book_id)
        # The saved path is set only now, and setting the text from code does not emit editingFinished.
        self.update_tesseract_status()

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
        if g is self.opt_pdf_ocr_page_scans:
            return g.currentData() or 'skip'
        if g is self.opt_pdf_ocr_engine:
            return g.currentData() or 'auto'
        if g is self.opt_pdf_ocr_spell_correction or g is self.opt_pdf_ocr_tesseract_download:
            return g.currentData() or 'auto'
        return CalibrePDFWidget.get_value_handler(self, g)

    def set_value_handler(self, g, val):
        if g is self.opt_pdf_ocr_language:
            idx = g.findData(val or 'auto')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        if g is self.opt_pdf_ocr_page_scans:
            idx = g.findData(val or 'skip')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        if g is self.opt_pdf_ocr_engine:
            idx = g.findData(val or 'auto')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        if g is self.opt_pdf_ocr_spell_correction or g is self.opt_pdf_ocr_tesseract_download:
            idx = g.findData(val or 'auto')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        return CalibrePDFWidget.set_value_handler(self, g, val)
