# The unit tests of the choice between the image in the PDF and the drawn page for PDFOxide.
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engines  # noqa: E402,F401
from calibre_plugins.pdf_ocr.engines.pdfoxide import ocr  # noqa: E402
from calibre_plugins.pdf_ocr.page import common  # noqa: E402
try:
    from PIL import Image, ImageDraw
except ImportError:
    raise unittest.SkipTest('this test needs Pillow')


def page(size=(800, 1200), lines=20):
    im = Image.new('L', (800, 1200), 255)
    draw = ImageDraw.Draw(im)
    for n in range(lines):
        draw.rectangle((100, 100 + 40 * n, 500 + 10 * n, 116 + 40 * n), fill=0)
    return im.resize(size)


def data(im, kind):
    out = io.BytesIO()
    im.save(out, kind)
    return out.getvalue()


class Doc:
    def __init__(self, *images):
        self.images = [{'width': im.width, 'height': im.height, 'data': data(im, 'PNG')} for im in images]

    def extract_image_bytes(self, index):
        return self.images


class PageImageTest(unittest.TestCase):
    def uses_pdf_image(self, *images):
        drawn, doc = data(page(), 'JPEG'), Doc(*images)
        got = ocr._page_image(doc, 1, drawn)
        self.assertIn(got, [drawn] + [i['data'] for i in doc.images])
        return got != drawn

    def test_an_image_of_the_same_page(self):
        self.assertTrue(self.uses_pdf_image(page()))
        self.assertTrue(self.uses_pdf_image(page((1600, 2400))))

    def test_an_image_without_a_text_line_of_the_page(self):
        self.assertFalse(self.uses_pdf_image(page(lines=19)))

    def test_an_image_without_a_gray_line_of_the_page(self):
        with_note = page()
        ImageDraw.Draw(with_note).rectangle((300, 1000, 420, 1008), fill=150)
        doc, drawn = Doc(page()), data(with_note, 'JPEG')
        self.assertEqual(ocr._page_image(doc, 1, drawn), drawn)

    def test_a_turned_or_inverted_image(self):
        self.assertFalse(self.uses_pdf_image(page().rotate(180)))
        self.assertFalse(self.uses_pdf_image(page().point(lambda v: 255 - v)))

    def test_a_page_with_no_image_or_two_images(self):
        self.assertFalse(self.uses_pdf_image())
        self.assertFalse(self.uses_pdf_image(page(), page()))

    def test_a_page_file_is_not_mapped(self):
        # Windows does not delete a mapped file, and then the page has no pictures.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'page.pgm')
            page().save(path)
            image = common.open_image(path)
            image.load()
            self.assertIsNone(getattr(image, 'map', None))
            self.assertEqual(image.size, (800, 1200))

    def test_a_broken_image(self):
        doc = Doc(page())
        doc.images[0]['data'] = b'no image'
        self.assertEqual(ocr._page_image(doc, 1, b'drawn'), b'drawn')


if __name__ == '__main__':
    unittest.main()
