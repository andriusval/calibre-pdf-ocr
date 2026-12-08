"""PDF OCR Converter options widget for Calibre's conversion dialog.

Imported lazily: PDFOCRPlugin.gui_configuration_widget() for the single
Convert dialog, and Calibre's bulk-convert defaults look up
calibre_plugins.pdf_ocr.pdf_ocr_converter.PluginWidget by the plugin name.
"""

from html import escape

from qt.core import QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPalette, Qt, QWidget

from calibre.gui2.convert.pdf_input import PluginWidget as CalibrePDFWidget

from calibre_plugins.pdf_ocr import ENGINE_TIPS, KEEP_HELP, OCR_ENGINES, OCR_OPTIONS, OCR_PDF_ENGINES
from calibre_plugins.pdf_ocr.engines.pdfoxide import LANG_TO_OCR, ocr_model_for
from calibre_plugins.pdf_ocr.engines.tesseract.binary import LANG_TO_TESS

GROUP_TITLE = 'OCR (Optical Character Recognition)'

# A QGroupBox title does not wrap, so the explanation is a label in the group.
GROUP_INTRO = 'OCR runs on scanned PDFs with no text. For searchable PDFs, use Force OCR.'


CALIBRE_NOTE = 'Upgrade to calibre 9.20 or later is recommended for the best paragraphs.'

CALIBRE_NOTE_TIP = ('calibre 9.20 joins the lines of a paragraph better: also on scanned pages whose text an OCR '
                    'program moved to the side, and in the text of searchable PDFs, which it also reads itself. '
                    'With calibre 9.19 and older, the plugin repairs only some of these paragraphs.')

OLD_TESSERACT_TIP = ('Tesseract older than 5.5 drops whole text lines on some pages. The plugin finds the gaps and '
                     'reads these lines again, which takes more time. Tesseract 5.5 reads them at once.')


def rich_tip(*paragraphs):
    # Rich text wraps in a tool tip, as in the tool tips that calibre makes from the option help.
    return ''.join(f'<p>{escape(p)}</p>' for p in paragraphs)


def calibre_is_old():
    # A preview build has the version 9.19.100 or higher, so the check also looks for a function of the new reflow.
    from calibre.constants import numeric_version
    if numeric_version >= (9, 20, 0):
        return False
    try:
        from calibre.ebooks.pdf import reflow
    except Exception:
        # A failed import says nothing about the version, and a wrong red note is worse than no note.
        return False
    return not hasattr(reflow, 'align_page_margins')


# Both engines use the same two texts, so that the status line reads the same for each engine; they are rich text.
def ready_text(engine, version, source, warning=''):
    return escape(f'{engine} {version} ({source}).') + (' ' + warning if warning else '')


def download_text(engine, version):
    return escape(f'{engine} {version} downloads on first use.')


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
        box = self.ocr_box = QGroupBox(GROUP_TITLE, self)
        layout = QFormLayout(box)
        intro = QLabel(GROUP_INTRO, box)
        intro.setWordWrap(True)
        layout.addRow(intro)
        self.calibre_note = QLabel(box)
        self.calibre_note.setWordWrap(True)
        self.calibre_note.setText(self.warning_html(CALIBRE_NOTE))
        self.calibre_note.setToolTip(rich_tip(CALIBRE_NOTE_TIP))
        layout.addRow(self.calibre_note)
        # A hidden widget keeps the spacing of its form row, so the whole row is hidden.
        layout.setRowVisible(self.calibre_note, calibre_is_old())
        # A preview is a short test before the real conversion, so it is the first check box.
        self.opt_pdf_ocr_preview = QCheckBox('Preview: convert only 10 pages from the middle of the PDF', box)
        layout.addRow(self.opt_pdf_ocr_preview)
        # Force OCR changes the whole conversion, so it is the last check box, next to the OCR engine and language.
        self.opt_pdf_ocr_keep_illustrations = QCheckBox(
            'Keep illustrations of searchable PDFs (slow; without it, the plugin cuts the pictures from the pages)', box)
        layout.addRow(self.opt_pdf_ocr_keep_illustrations)
        self.opt_pdf_ocr_autocorrect = QCheckBox('Autocorrect with spelling dictionary (will download if not present)', box)
        layout.addRow(self.opt_pdf_ocr_autocorrect)
        self.opt_pdf_ocr_force_ocr = QCheckBox('Force OCR for searchable PDFs (reads page images, verifies with the text layer if present)', box)
        layout.addRow(self.opt_pdf_ocr_force_ocr)
        self.opt_pdf_ocr_engine = QComboBox(box)
        for value, text in OCR_ENGINES:
            self.opt_pdf_ocr_engine.addItem(text, value)
            self.opt_pdf_ocr_engine.setItemData(self.opt_pdf_ocr_engine.count() - 1, ENGINE_TIPS[value],
                                                Qt.ItemDataRole.ToolTipRole)
        from calibre_plugins.pdf_ocr.engines.pdfoxide import OLD_CALIBRE as PDF_OXIDE_OLD_CALIBRE, supported as pdf_oxide_supported
        if not pdf_oxide_supported():
            # A gray item with its reason is clearer than an engine that disappears from the list.
            item = self.opt_pdf_ocr_engine.model().item(self.opt_pdf_ocr_engine.findData('pdf_oxide'))
            item.setEnabled(False)
            item.setToolTip(PDF_OXIDE_OLD_CALIBRE + '.')
        layout.addRow(QLabel('OCR engine:', box), self.opt_pdf_ocr_engine)
        self.engine_status = QLabel(box)
        self.engine_status.setWordWrap(True)
        # Some states have a red warning, so every state is rich text with escaped plain parts.
        self.engine_status.setTextFormat(Qt.TextFormat.RichText)
        # The user can copy the install command from the label.
        self.engine_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addRow(self.engine_status)
        self.opt_pdf_ocr_language = QComboBox(box)
        # The note is next to the list, because a long label makes the label column and the dialog wider.
        language_row = QWidget(box)
        language_layout = QHBoxLayout(language_row)
        language_layout.setContentsMargins(0, 0, 0, 0)
        language_layout.addWidget(self.opt_pdf_ocr_language)
        language_layout.addWidget(QLabel('(downloads on first use)', language_row))
        language_layout.addStretch()
        layout.addRow(QLabel('OCR language model:', box), language_row)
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
        self.engine_status.setToolTip('')
        from calibre_plugins.pdf_ocr.engines.pdfoxide import OLD_CALIBRE as PDF_OXIDE_OLD_CALIBRE, supported as pdf_oxide_supported
        if self.opt_pdf_ocr_engine.currentData() == 'pdf_oxide' and pdf_oxide_supported():
            self.engine_status.setText(self._pdf_oxide_status())
            return
        from calibre_plugins.pdf_ocr.engines.tesseract.binary import RECOMMENDED_VERSION, find_tesseract
        path, version, _ = find_tesseract()
        # A saved choice of PDFOxide can come from a newer calibre, so the line tells that Tesseract reads the pages.
        old = (self.warning_html(f'{PDF_OXIDE_OLD_CALIBRE}, so OCR uses Tesseract.') + ' '
               if self.opt_pdf_ocr_engine.currentData() == 'pdf_oxide' else '')
        self._set_tesseract_tips(missing=not path)
        own = self._own_tesseract() if not path or version[:2] < RECOMMENDED_VERSION else None
        if own:
            self.engine_status.setText(old + own)
        elif path:
            if version[:2] < RECOMMENDED_VERSION:
                from calibre_plugins.pdf_ocr import tesseract_install_hint
                upgrade = self.warning_html('Upgrade to Tesseract 5.5 or later is recommended.')
                # The install steps stay in the label, because a user can copy text from a label but not from a tool tip.
                text = ready_text('Tesseract', version[2], 'installed', upgrade) + ' ' + escape(tesseract_install_hint(upgrade=True))
                self.engine_status.setToolTip(rich_tip(OLD_TESSERACT_TIP))
            else:
                text = ready_text('Tesseract', version[2], 'installed')
            self.engine_status.setText(old + text)
        else:
            from calibre_plugins.pdf_ocr import tesseract_install_hint
            if pdf_oxide_supported():
                self.engine_status.setText(escape('Tesseract is not available, so OCR uses PDFOxide. ') + self._pdf_oxide_status()
                                           + ' ' + escape(tesseract_install_hint()))
            else:
                self.engine_status.setText(self.warning_html(f'Tesseract is not available, and {PDF_OXIDE_OLD_CALIBRE}, so OCR cannot run.')
                                           + ' ' + escape(tesseract_install_hint()))

    def _set_tesseract_tips(self, missing):
        # The install steps help only when Tesseract is missing; on Windows the plugin downloads it itself.
        from calibre.constants import iswindows
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        combo = self.opt_pdf_ocr_engine
        for i in range(combo.count()):
            value = combo.itemData(i)
            if value == 'pdf_oxide':
                continue
            tip = ENGINE_TIPS[value] + ('\n\n' + tesseract_install_hint() if missing and not iswindows else '')
            combo.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)

    def _pdf_oxide_status(self):
        from calibre.customize.ui import find_plugin
        from calibre_plugins.pdf_ocr.engines.pdfoxide import pdf_oxide_status
        try:
            version, path = pdf_oxide_status(find_plugin('PDF OCR Converter').plugin_path)
        except Exception as e:
            # A broken plugin zip must show in the dialog, not hide behind a promise of a download.
            return escape(f'PDFOxide status unknown: {e}')
        return ready_text('PDFOxide', version, 'downloaded by the plugin') if path else download_text('PDFOxide', version)

    def _own_tesseract(self):
        # Returns the status text of the plugin's own Windows Tesseract, or None on other systems.
        from calibre.constants import iswindows
        if not iswindows:
            return None
        try:
            from calibre.customize.ui import find_plugin
            from calibre.utils.logging import default_log
            from calibre_plugins.pdf_ocr.engines.tesseract.binary import bundled_info, bundled_tesseract
            plugin_path = find_plugin('PDF OCR Converter').plugin_path
            info = bundled_info(plugin_path)
            exe = bundled_tesseract(plugin_path, default_log, download=False)
        except Exception:
            return None
        version = info['folder'].rsplit('-', 1)[-1]
        return ready_text('Tesseract', version, 'downloaded by the plugin') if exe else download_text('Tesseract', version)

    def warning_html(self, text):
        # Bold red, as calibre shows a warning, but gray in a disabled group, where an inline color would stay red.
        style = 'color: red' if self.ocr_box.isEnabled() else ''
        return f'<b style="{style}">{escape(text)}</b>'

    def update_upgrade_notes(self):
        self.calibre_note.setText(self.warning_html(CALIBRE_NOTE))
        self.update_engine_status()

    def update_ocr_box(self):
        # An engine without text, such as "images", makes the OCR options useless, so the group is gray with a note.
        engine = self.opt_pdf_engine.currentText()
        # calibre fills the engine list after it builds the widget, so an empty name needs no note.
        pass_through = bool(engine) and engine not in OCR_PDF_ENGINES
        was_enabled = self.ocr_box.isEnabled()
        self.ocr_box.setEnabled(not pass_through)
        # The status can start a Tesseract process, so it is made again only when the warning color must change.
        if was_enabled != self.ocr_box.isEnabled():
            self.update_upgrade_notes()
        self.ocr_box.setTitle('OCR (not used)' if pass_through else GROUP_TITLE)
        text = (f'The PDF engine "{engine}" extracts no text, so the plugin does no OCR and calibre converts the PDF '
                'alone. For OCR, choose the PDF engine "calibre" or "pdftohtml".') if pass_through else ''
        self.pass_through_note.setText(text)
        self.pass_through_note.setVisible(pass_through)
        self.ocr_box.setToolTip(text)

    def update_keep_illustrations(self):
        # A gray option with its reason is clearer than an option that disappears.
        from calibre_plugins.pdf_ocr.searchable.hidden_text import calibre_has_fix
        if self.opt_pdf_ocr_force_ocr.isChecked():
            reason = 'Force OCR reads the page images, so the book has no illustrations.'
        elif calibre_has_fix() and self.opt_pdf_engine.currentText() == 'calibre':
            reason = 'Your calibre skips the page scans of searchable PDFs itself, so the plugin cannot keep the illustrations.'
        elif self.opt_pdf_engine.currentText() != 'calibre':
            reason = 'It works only with the PDF engine "calibre".'
        else:
            reason = ''
        self.opt_pdf_ocr_keep_illustrations.setEnabled(not reason)
        self.opt_pdf_ocr_keep_illustrations.setToolTip(rich_tip(KEEP_HELP, *(['Not available now: ' + reason] if reason else [])))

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
        from calibre_plugins.pdf_ocr.engines.pdfoxide import supported as pdf_oxide_supported
        tesseract = self.opt_pdf_ocr_engine.currentData() != 'pdf_oxide' or not pdf_oxide_supported()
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
