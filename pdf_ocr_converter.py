"""PDF OCR Converter options widget for Calibre's conversion dialog.

Imported lazily: PDFOCRPlugin.gui_configuration_widget() for the single
Convert dialog, and Calibre's bulk-convert defaults look up
calibre_plugins.pdf_ocr.pdf_ocr_converter.PluginWidget by the plugin name.
"""

from qt.core import QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPalette, Qt, QWidget

from calibre.gui2.convert.pdf_input import PluginWidget as CalibrePDFWidget

from calibre_plugins.pdf_ocr import ENGINE_TIPS, OCR_ENGINES, OCR_OPTIONS, OCR_PDF_ENGINES
from calibre_plugins.pdf_ocr.deps import LANG_TO_OCR, ocr_model_for
from calibre_plugins.pdf_ocr.tesseract import LANG_TO_TESS

SPELL_TIP = ('Autocorrect the words with the spelling dictionary of the OCR language, for example a missing mark '
             '(pradejo to pradėjo). Recommended for PDFOxide, which often loses marks. It works also for Tesseract '
             'and, without Force OCR, for the text layer of a searchable PDF. If calibre has no dictionary for the '
             'language, the plugin downloads it once from the LibreOffice dictionaries.')

KEEP_TIP = ('A searchable PDF has scanned pages with invisible OCR text. By default, the plugin skips the page '
            'scans: about ten times faster, but the book has no illustrations. With this option, calibre extracts '
            'the images, and the plugin removes the full-page scans, so smaller illustrations stay.')

FORCE_TIP = ('Read the page images with OCR also when the PDF has a text layer, for example when the text layer is '
             'wrong. With Tesseract, the text layer fills a line that Tesseract did not read. After OCR with either engine, '
             'the text layer also repairs some OCR words. PDFOxide cannot '
             'do this yet, so a PDF with a text layer then goes to calibre\'s conversion.')


# Both engines use the same two texts, so that the status line reads the same for each engine.
def ready_text(engine, version, source, path):
    return f'{engine} {version} ({source}): {path}. The model of a language downloads at its first OCR.'


def download_text(engine, version):
    return f'{engine} {version} downloads at the first OCR, with the model of the language.'


def language_name(code):
    try:
        from calibre.utils.localization import get_language
        return get_language(code)
    except Exception:
        return code


# The subclass shows the same fields as calibre's PDF Input, with an OCR group below them.
class PluginWidget(CalibrePDFWidget):

    TITLE       = 'PDF OCR input'
    COMMIT_NAME = 'pdf_ocr_input'

    def setupUi(self, form):
        CalibrePDFWidget.setupUi(self, form)
        box = self.ocr_box = QGroupBox('OCR', self)
        layout = QFormLayout(box)
        self.opt_pdf_ocr_engine = QComboBox(box)
        from calibre.constants import iswindows
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        for value, text in OCR_ENGINES:
            self.opt_pdf_ocr_engine.addItem(text, value)
            tip = ENGINE_TIPS[value]
            # On macOS and Linux the user installs Tesseract, so its item tells how.
            if value != 'pdf_oxide' and not iswindows:
                tip += '\n\n' + tesseract_install_hint()
            self.opt_pdf_ocr_engine.setItemData(self.opt_pdf_ocr_engine.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        layout.addRow(QLabel('OCR engine:', box), self.opt_pdf_ocr_engine)
        self.engine_status = QLabel(box)
        self.engine_status.setWordWrap(True)
        # The user can copy the install command from the label.
        self.engine_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addRow(self.engine_status)
        self.opt_pdf_ocr_language = QComboBox(box)
        layout.addRow(QLabel('OCR language:', box), self.opt_pdf_ocr_language)
        self.opt_pdf_ocr_force_ocr = QCheckBox('Force OCR (read the page images, verify with the text layer if present)', box)
        self.opt_pdf_ocr_force_ocr.setToolTip(FORCE_TIP)
        layout.addRow(self.opt_pdf_ocr_force_ocr)
        # The indent shows that the option belongs to the conversion without Force OCR.
        keep_row = QWidget(box)
        keep_layout = QHBoxLayout(keep_row)
        keep_layout.setContentsMargins(24, 0, 0, 0)
        self.opt_pdf_ocr_keep_illustrations = QCheckBox('Keep illustrations of searchable PDFs (slow)', keep_row)
        keep_layout.addWidget(self.opt_pdf_ocr_keep_illustrations)
        layout.addRow(keep_row)
        self.opt_pdf_ocr_autocorrect = QCheckBox('Autocorrect with spelling dictionary', box)
        self.opt_pdf_ocr_autocorrect.setToolTip(SPELL_TIP)
        layout.addRow(self.opt_pdf_ocr_autocorrect)
        # The calibre palette has black disabled WindowText, so disabled check boxes and labels look enabled without this.
        for widget in [box] + box.findChildren(QWidget):
            palette = widget.palette()
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText,
                             palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
            widget.setPalette(palette)
        grid = self.layout()
        # The note is outside the group, so it stays readable when the group is gray.
        self.pass_through_note = QLabel(self)
        self.pass_through_note.setWordWrap(True)
        grid.addWidget(self.pass_through_note, grid.rowCount(), 0, 1, grid.columnCount())
        grid.addWidget(box, grid.rowCount(), 0, 1, grid.columnCount())
        self.opt_pdf_engine.currentIndexChanged.connect(self.update_keep_illustrations)
        self.opt_pdf_engine.currentIndexChanged.connect(self.update_ocr_box)
        self.update_ocr_box()
        self.opt_pdf_ocr_force_ocr.toggled.connect(self.update_keep_illustrations)
        self.update_keep_illustrations()
        self.opt_pdf_ocr_engine.currentIndexChanged.connect(self.engine_changed)
        # A fill without the chosen language shows Auto, so only a choice of the user changes the remembered language.
        self.opt_pdf_ocr_language.activated.connect(self._language_chosen)
        self.engine_changed()

    def engine_changed(self):
        self._fill_ocr_languages()
        self.update_engine_status()

    def update_engine_status(self):
        # Each engine can be missing for a different reason, so the line names what the conversion will use or download.
        if self.opt_pdf_ocr_engine.currentData() == 'pdf_oxide':
            self.engine_status.setText(self._pdf_oxide_status())
            return
        from calibre_plugins.pdf_ocr.tesseract import RECOMMENDED_VERSION, find_tesseract
        path, version, _ = find_tesseract()
        own = self._own_tesseract() if not path or version[:2] < RECOMMENDED_VERSION else None
        if own:
            self.engine_status.setText(own)
        elif path:
            text = ready_text('Tesseract', version[2], 'installed', path)
            if version[:2] < RECOMMENDED_VERSION:
                from calibre_plugins.pdf_ocr import tesseract_install_hint
                text += ' The plugin reads the lost lines again, but a newer Tesseract is better. ' + tesseract_install_hint()
            self.engine_status.setText(text)
        else:
            from calibre_plugins.pdf_ocr import tesseract_install_hint
            self.engine_status.setText('Tesseract is not available, so OCR uses PDFOxide. ' + self._pdf_oxide_status()
                                       + ' ' + tesseract_install_hint())

    def _pdf_oxide_status(self):
        from calibre.customize.ui import find_plugin
        from calibre_plugins.pdf_ocr.deps import pdf_oxide_status
        try:
            version, path = pdf_oxide_status(find_plugin('PDF OCR Converter').plugin_path)
        except Exception as e:
            # A broken plugin zip must show in the dialog, not hide behind a promise of a download.
            return f'PDFOxide status unknown: {e}'
        return ready_text('PDFOxide', version, 'downloaded by the plugin', path) if path else download_text('PDFOxide', version)

    def _own_tesseract(self):
        # Returns the status text of the plugin's own Windows Tesseract, or None on other systems.
        from calibre.constants import iswindows
        if not iswindows:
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
        version = info['folder'].rsplit('-', 1)[-1]
        return ready_text('Tesseract', version, 'downloaded by the plugin', exe) if exe else download_text('Tesseract', version)

    def update_ocr_box(self):
        # An engine without text, such as "images", makes the OCR options useless, so the group is gray with a note.
        engine = self.opt_pdf_engine.currentText()
        # calibre fills the engine list after it builds the widget, so an empty name needs no note.
        pass_through = bool(engine) and engine not in OCR_PDF_ENGINES
        self.ocr_box.setEnabled(not pass_through)
        self.ocr_box.setTitle('OCR (not used)' if pass_through else 'OCR')
        text = (f'The PDF engine "{engine}" extracts no text, so the plugin does no OCR and calibre converts the PDF '
                'alone. For OCR, choose the PDF engine "calibre" or "pdftohtml".') if pass_through else ''
        self.pass_through_note.setText(text)
        self.pass_through_note.setVisible(pass_through)
        self.ocr_box.setToolTip(text)

    def update_keep_illustrations(self):
        # A gray option with its reason is clearer than an option that disappears.
        from calibre_plugins.pdf_ocr.textlayer import calibre_has_fix
        if self.opt_pdf_ocr_force_ocr.isChecked():
            reason = 'Force OCR reads the page images, so the book has no illustrations.'
        elif calibre_has_fix() and self.opt_pdf_engine.currentText() == 'calibre':
            reason = 'This calibre skips the page scans of searchable PDFs itself.'
        elif self.opt_pdf_engine.currentText() != 'calibre':
            reason = 'This works only with the calibre PDF engine.'
        else:
            reason = ''
        self.opt_pdf_ocr_keep_illustrations.setEnabled(not reason)
        self.opt_pdf_ocr_keep_illustrations.setToolTip(KEEP_TIP + ('\n\nNot available now: ' + reason if reason else ''))

    def initialize_options(self, get_option, get_help, db=None, book_id=None):
        # calibre's widget names only its own options, so the OCR options join the list here.
        if OCR_OPTIONS[0] not in self._options:
            self._options = list(self._options) + list(OCR_OPTIONS)
            for name in OCR_OPTIONS:
                self.connect_gui_obj(getattr(self, 'opt_' + name))
        CalibrePDFWidget.initialize_options(self, get_option, get_help, db, book_id)
        # The book is known only now, so the "auto" item can name its language.
        self._fill_ocr_languages()
        self.update_engine_status()
        self.update_keep_illustrations()
        self.update_ocr_box()

    def _book_language(self):
        # Calibre keeps book languages as ISO 639-2 codes, and the plugin uses ISO 639-1 codes.
        if getattr(self, 'db', None) is None or getattr(self, 'book_id', None) is None:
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
        # Each engine has its own languages, so the list changes with the engine and keeps the chosen language if it can.
        combo = self.opt_pdf_ocr_language
        current = getattr(self, '_saved_language', None) or combo.currentData() or 'auto'
        tesseract = self.opt_pdf_ocr_engine.currentData() != 'pdf_oxide'
        codes = sorted(LANG_TO_TESS if tesseract else set(LANG_TO_OCR) | {'en'}, key=language_name)
        lang = self._book_language()
        combo.blockSignals(True)
        combo.clear()
        if lang:
            auto = f'Auto: book language, {language_name(lang)}'
        elif getattr(self, 'book_id', None) is None:
            auto = 'Auto: the language of each book'
        else:
            auto = 'Auto: no book language, so ' + ('English' if tesseract else 'Latin script')
        combo.addItem(auto, 'auto')
        for code in codes:
            label = f'{language_name(code)} ({code})'
            if not tesseract:
                label += f' → {ocr_model_for(code)}'
            combo.addItem(label, code)
        idx = combo.findData(current)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    def _language_chosen(self, *args):
        self._saved_language = self.opt_pdf_ocr_language.currentData() or 'auto'

    def get_value_handler(self, g):
        # The combo boxes show labels, so the option value comes from the item data.
        if g is self.opt_pdf_ocr_language:
            return g.currentData() or 'auto'
        if g is self.opt_pdf_ocr_engine:
            return g.currentData() or 'tesseract'
        return CalibrePDFWidget.get_value_handler(self, g)

    def set_value_handler(self, g, val):
        if g is self.opt_pdf_ocr_language:
            # The engine can be set after the language, so the value stays for the next fill of the list.
            self._saved_language = val or 'auto'
            idx = g.findData(self._saved_language)
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        if g is self.opt_pdf_ocr_engine:
            idx = g.findData(val or 'tesseract')
            g.setCurrentIndex(idx if idx >= 0 else 0)
            return True
        return CalibrePDFWidget.set_value_handler(self, g, val)
