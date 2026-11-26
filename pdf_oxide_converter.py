"""PDF Oxide conversion options UI widget for Calibre's conversion dialog.

Imported lazily: PDFOxidePlugin.gui_configuration_widget() for the single
Convert dialog, and Calibre's bulk-convert defaults look up
calibre_plugins.pdf_oxide.pdf_oxide_converter.PluginWidget by the plugin name.
"""

from qt.core import (
    QCheckBox, QComboBox, QFormLayout, QLabel, QWidget,
)

from calibre.gui2.convert import Widget


class PluginWidget(Widget):
    """Options panel shown in Calibre's conversion dialog."""

    TITLE       = 'PDF Oxide Input'
    HELP        = 'Options for the PDF Oxide converter'
    COMMIT_NAME = 'pdf_oxide_input'
    ICON        = 'mimetypes/pdf.png'

    def __init__(self, parent, get_option, get_help, db=None, book_id=None):
        # Tell the base Widget which option names we manage
        Widget.__init__(self, parent, [
            'pdf_oxide_images',
            'pdf_oxide_detect_headings',
            'pdf_oxide_force_ocr',
            'pdf_oxide_page_by_page',
        ])
        self.db = db
        self.book_id = book_id

        # Populate the images combo box from option choices
        for choice in get_option('pdf_oxide_images').option.choices:
            self.opt_pdf_oxide_images.addItem(choice)

        self.initialize_options(get_option, get_help, db, book_id)

    def setupUi(self, _parent):
        """Create the UI widgets programmatically (no .ui file needed)."""
        layout = QFormLayout(self)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # ── Images ─────────────────────────────────────────────────────
        self.opt_pdf_oxide_images = QComboBox(self)
        layout.addRow(QLabel('Image handling:'), self.opt_pdf_oxide_images)

        # ── Detect headings ────────────────────────────────────────────
        self.opt_pdf_oxide_detect_headings = QCheckBox(
            'Detect headings from font size', self
        )
        layout.addRow(self.opt_pdf_oxide_detect_headings)

        # ── Force OCR ──────────────────────────────────────────────────
        self.opt_pdf_oxide_force_ocr = QCheckBox(
            'Force OCR (ignore text layer)', self
        )
        layout.addRow(self.opt_pdf_oxide_force_ocr)

        # ── Page by page ───────────────────────────────────────────────
        self.opt_pdf_oxide_page_by_page = QCheckBox(
            'Process page by page (less memory)', self
        )
        layout.addRow(self.opt_pdf_oxide_page_by_page)

        self.setLayout(layout)
