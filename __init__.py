"""PDF OCR Converter — calibre's PDF Input with an OCR engine for scanned PDFs.

Loading this module must stay cheap: Calibre imports every plugin on each
start (GUI, calibre-debug, ebook-convert, every worker process). Anything
heavy — downloading the pdf_oxide wheel, loading pdf_oxide / onnxruntime,
downloading OCR models — happens in convert() via engines/pdfoxide/deps.py.
"""

from calibre.customize.conversion import OptionRecommendation
from calibre.ebooks.conversion.plugins.pdf_input import PDFInput

# The recognition model folders on HuggingFace (monkt/paddleocr-onnx, languages/).
OCR_MODELS = ('latin', 'english', 'eslav', 'cyrillic', 'greek', 'arabic', 'chinese',
              'korean', 'hindi', 'tamil', 'telugu', 'thai')

# The options that this plugin adds to the options of calibre's PDF Input, in the order of the Convert dialog.
OCR_OPTIONS = ('pdf_ocr_engine', 'pdf_ocr_language', 'pdf_ocr_force_ocr', 'pdf_ocr_autocorrect', 'pdf_ocr_preview')

# The calibre PDF engines that extract text, so OCR can replace it; calibre after 9.19 adds "images", which does not.
OCR_PDF_ENGINES = ('calibre', 'pdftohtml')

# calibre shows the option help as the tool tip and in the help panel of the Convert dialog, so it is for users.
PREVIEW_HELP = ('Convert only 10 pages from the middle of the PDF, to check the OCR settings, the language and the '
                'paragraphs before a long conversion. Turn it off for the whole book.')

FORCE_HELP = ('Read the page images with OCR also for a searchable PDF, which already has invisible text from an '
              'earlier OCR (for example from ABBYY FineReader or OCRmyPDF). Use it when that text has many errors. '
              'With Tesseract, the text of the PDF fills in the lines that OCR missed, for example an underlined '
              'heading, and repairs some OCR words. Without this option, the plugin uses Tesseract itself when OCR of a few sample pages is clearly better than the text of the PDF. With PDFOxide, this option has no effect: the text layer goes '
              'into the book model, as without this option, and the log shows a warning.')


# The OCR engines, with the text that the Convert dialog shows for them.
OCR_ENGINES = (
    ('tesseract', 'Tesseract fast (best accuracy for Latin-script languages)'),
    ('tesseract_best', 'Tesseract best (slow)'),
    ('pdf_oxide', 'PDFOxide (PaddleOCR models, also for non-Latin scripts)'),
)

# Both Tesseract choices run the same program, so they share the text about it.
TESSERACT_TIP = ('Tesseract: more accurate for Latin-script languages. In our test of 65 Lithuanian book pages, it had '
                 '4.8 % character errors and 9.3 % word errors, against 5.8 % and 16.2 % for PDFOxide. It also finds '
                 'tables, bold and italic words. On Windows, the plugin downloads '
                 'Tesseract if Tesseract 5.5 or newer is not installed. On macOS and Linux, you install it.')

# The strong and weak points of each engine, for the option help and the tool tips of the Convert dialog.
ENGINE_TIPS = {
    'tesseract': ('Tesseract fast uses the tessdata_fast language models. In our test of a 364-page book with '
                  'Tesseract 5.5.5, it read about 0.6 s per page and CPU thread, and its text was as good as that '
                  'of the best models. ' + TESSERACT_TIP),
    'tesseract_best': ('Tesseract best uses the tessdata_best language models, which are larger. In the same test, '
                       'it read about 1.5 s per page and CPU thread, about 2.4 times slower than the fast models. '
                       'Try it when the fast models give too many errors. ' + TESSERACT_TIP),
    'pdf_oxide': ('PDFOxide: PaddleOCR models, also for scripts such as Cyrillic, Greek, Arabic, Chinese and Thai. '
                  'The plugin downloads it and uses the ONNX Runtime of calibre. Its lines go into the same book model '
                  'as the lines of Tesseract, so the book gets paragraphs, headings and pictures. Weak points: more '
                  'word errors for Latin-script languages, no tables, bold or italic words, and Force OCR does not work '
                  'for a PDF with a text layer. It needs calibre 9.0 or newer.'),
}


# The package command of each Linux family; a distribution names its family in ID or ID_LIKE of /etc/os-release.
LINUX_INSTALL = (
    (('debian', 'ubuntu'), 'run "sudo apt install tesseract-ocr"'),
    # RHEL and its rebuilds have Tesseract only in EPEL, and their ID_LIKE also names fedora, so they come first.
    (('rhel', 'centos'), 'run "sudo dnf install epel-release", then "sudo dnf install tesseract"'),
    (('fedora',), 'run "sudo dnf install tesseract"'),
    (('arch',), 'run "sudo pacman -S tesseract"'),
    (('suse', 'opensuse'), 'run "sudo zypper install tesseract-ocr"'),
)

# Every install text ends with this, because users often install language packages that the plugin does not use.
NO_LANGUAGE_PACKAGES = ' You do not need language packages: the plugin downloads the language models itself.'


def linux_distribution():
    # Returns the name and the ID words of the distribution, or ('Linux', set()) when os-release is missing.
    fields = {}
    # The os-release specification names /usr/lib/os-release as the fallback when /etc/os-release is missing.
    for path in ('/etc/os-release', '/usr/lib/os-release'):
        try:
            with open(path, encoding='utf-8') as f:
                for line in f:
                    key, _, value = line.strip().partition('=')
                    fields[key] = value.strip('"\'')
            break
        except OSError:
            continue
    ids = set((fields.get('ID', '') + ' ' + fields.get('ID_LIKE', '')).lower().split())
    return fields.get('NAME') or 'Linux', ids


def tesseract_install_hint(upgrade=False):
    # Only the steps of the user's system, so that the hint stays short; upgrade=True is for a Tesseract older than 5.5.
    from calibre.constants import ismacos, iswindows
    if iswindows:
        # The plugin downloads Tesseract itself on Windows, so this text helps only when the download failed.
        return ('The plugin downloads Tesseract itself; check the network if the download failed. Or install Tesseract '
                'from https://github.com/tesseract-ocr/tesseract/releases into C:\\Program Files\\Tesseract-OCR.'
                + NO_LANGUAGE_PACKAGES)
    if ismacos:
        return ('Run "brew upgrade tesseract" in a Terminal.' if upgrade else
                'To install Tesseract, install Homebrew from https://brew.sh, then run "brew install tesseract" in a '
                'Terminal.' + NO_LANGUAGE_PACKAGES)
    name, ids = linux_distribution()
    steps = next((text for family, text in LINUX_INSTALL if ids & set(family)), None)
    if upgrade:
        # The package of an older release is often older than 5.5, so the hint names a source of 5.5.
        release = name if ids else 'the distribution'
        return f'For Tesseract 5.5, run "conda install -c conda-forge tesseract", or use a newer release of {release}.'
    if steps:
        return f'To install Tesseract on {name}, {steps}.' + NO_LANGUAGE_PACKAGES
    return ('To install Tesseract, use the package manager of the distribution (package "tesseract" or '
            '"tesseract-ocr").' + NO_LANGUAGE_PACKAGES)


# The subclass keeps calibre's options, text conversion and later steps, and only adds OCR.
class PDFOCRPlugin(PDFInput):
    name        = 'PDF OCR Converter'
    author      = 'Andrius'
    version     = (1, 25, 0)
    description = ('calibre\'s PDF Input with OCR for scanned PDFs. A PDF with a text layer goes into the same '
                   'book model as an OCR book; OCR uses Tesseract or PDFOxide.')
    file_types  = {'pdf'}
    supported_platforms = ['windows', 'osx', 'linux']
    # calibre 7.20 is the first version with the pdf_engine option; PDFOxide checks for calibre 9.0 itself.
    minimum_calibre_version = (7, 20, 0)
    commit_name = 'pdf_ocr_input'

    options = PDFInput.options | {
        OptionRecommendation(
            name='pdf_ocr_engine',
            recommended_value='tesseract',
            choices=[k for k, _ in OCR_ENGINES],
            help='The OCR engine. "tesseract": Tesseract with the fast models, best accuracy for Latin-script '
                 'languages. "tesseract_best": Tesseract with the best models, slow. "pdf_oxide": PaddleOCR models, '
                 'also for non-Latin scripts.\n' + ENGINE_TIPS['tesseract'] + '\n'
                 + ENGINE_TIPS['tesseract_best'] + '\n' + ENGINE_TIPS['pdf_oxide']
        ),
        OptionRecommendation(
            name='pdf_ocr_language',
            recommended_value='auto',
            help='The OCR language as an ISO 639-1 code, for example lt, de or ru. "auto": the language of the '
                 'book. Tesseract uses the model of this language. PDFOxide uses the model of its script, for '
                 'example latin for lt and de, eslav for ru and uk, cyrillic for bg and sr.'
        ),
        OptionRecommendation(
            name='pdf_ocr_force_ocr',
            recommended_value=False,
            help=FORCE_HELP
        ),
        OptionRecommendation(
            name='pdf_ocr_preview',
            recommended_value=False,
            help=PREVIEW_HELP
        ),
        OptionRecommendation(
            name='pdf_ocr_autocorrect',
            recommended_value=False,
            help='Autocorrect the words with the spelling dictionary of the OCR language. A word that the '
                 'dictionary does not know changes to one clear dictionary word, for example a missing accent mark '
                 '(pradejo -> pradėjo). It works for '
                 'Tesseract, PDFOxide and, without Force OCR, for the text layer of a searchable PDF. In our test, it did '
                 'not reduce the errors of Tesseract. If calibre has no dictionary for the language, the plugin '
                 'downloads it once from the LibreOffice dictionaries, and calibre keeps it.'
        ),
    }

    def gui_configuration_widget(self, parent, get_option_by_name, get_option_help, db, book_id=None):
        # Imported only when the Convert dialog is opened (Qt is not needed otherwise)
        from calibre_plugins.pdf_ocr.pdf_ocr_converter import PluginWidget
        return PluginWidget(parent, get_option_by_name, get_option_help, db, book_id)

    def convert(self, stream, options, file_ext, log, accelerators):
        # calibre imports this module at each start, so the conversion code is in a module of its own.
        from calibre_plugins.pdf_ocr import convert_flow
        return convert_flow.convert(self, stream, options, file_ext, log, accelerators)
