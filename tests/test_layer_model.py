# Unit tests of the text layer reader on small pdftohtml XML texts that the tests make, so no PDF is necessary.

import os
import sys
import tempfile
import unittest
from unittest import mock
import load_plugin  # noqa: F401
from PIL import Image, ImageDraw
from calibre_plugins.pdf_ocr.model import book_model, layer_model
from calibre_plugins.pdf_ocr.page import common, font_style, ink_pictures, picture_cut, tables
from calibre_plugins.pdf_ocr.searchable import layer_lines, layer_pictures

FONTS = '<fontspec id="0" size="12" family="Times" color="#000000"/><fontspec id="1" size="12" family="Times-Italic" color="#000000"/>'


def xml(*texts, width=600, height=800):
    body = ''.join(f'<text top="{t}" left="{x}" width="{w}" height="{h}" font="{f}">{s}</text>' for x, t, w, h, s, f in texts)
    return f'<pdf2xml>{FONTS}<page number="1" position="absolute" top="0" left="0" height="{height}" width="{width}">{body}</page></pdf2xml>'


def page_lines(raw, texts=None):
    # Each line is (left, top, width, height, words) and each word (text, box, style).
    return layer_model._read(raw, texts)[0][0][3]


def words(raw):
    return [[w[0] for w in ln[4]] for ln in page_lines(raw)]


class Log:
    def warn(self, text):
        pass


class PictureCaptions(unittest.TestCase):
    def test_a_caption_beside_text_leaves_only_its_words(self):
        texts = [(0, y, 1000, 20, 'a whole line of the body text of the page') for y in (20, 50, 500, 530)]
        lines = layer_pictures._lines(texts, 1)
        for n, (y, words) in enumerate(((302, [(200, 'The'), (260, 'old'), (320, 'mill')]), (318, [(200, 'of'), (240, 'Anna'), (700, 'beside'), (800, 'it')])), 4):
            text = font_style.Text(' '.join(t for _, t in words))
            text.boxes, text.source = [(x, y, 15 * len(t), 20) for x, t in words], n
            lines.append((200, y, words[-1][0] - 200 + 15 * len(words[-1][1]), 20, text))
        kept, pictures, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, [(180, 100, 300, 200)], lines, [], marks=False)
        self.assertEqual([p[5] for p in pictures], ['The old mill of Anna'])
        self.assertEqual([(line[4].source, str(line[4])) for line in kept][4:], [(5, 'beside it')])

    def test_a_caption_over_the_edge_of_the_picture_goes_out_of_the_image(self):
        texts = [(0, y, 1000, 20, 'a whole line of the body text of the page') for y in (20, 50, 500, 530)]
        lines = layer_pictures._lines(texts + [(200, 285, 200, 20, 'The old mill of Anna')], 1)
        with mock.patch.object(picture_cut, '_cover_text', return_value=b'covered') as covered:
            _, pictures, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, [(180, 100, 300, 200)], lines, [])
        self.assertEqual([(p[4], p[5]) for p in pictures], [(b'covered', 'The old mill of Anna')])
        self.assertEqual(covered.call_args.args[2], [(180, 273, 220, 27)])

    def test_a_page_of_photos_has_only_captions(self):
        boxes = [(100, 100, 800, 500), (100, 700, 800, 500)]

        def cut(*texts):
            lines = layer_pictures._lines(texts, 1)
            kept, pictures, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, boxes, lines, [], marks=False)
            return [str(line[4]) for line in kept], [p[5] for p in pictures]
        wide = 'the family of the old miller beside the gate of their mill in the vil-'
        self.assertEqual(cut((100, 620, 800, 20, 'the first of the two photos of the mill'), (100, 1230, 800, 20, wide), (100, 1255, 100, 20, 'lage')),
                         ([], ['the first of the two photos of the mill', wide[:-1] + 'lage']))
        self.assertEqual(cut((100, 60, 800, 20, 'A title above the photo'))[1], ['', ''])
        self.assertEqual(cut((100, 1250, 800, 20, 'THE TITLE OF A PART'))[0], ['THE TITLE OF A PART'])
        # The end of a caption has no word, and a page number is no caption.
        self.assertEqual(cut((100, 1230, 800, 20, 'the mill as the miller of the village saw'), (100, 1255, 30, 20, 'it.'), (450, 1290, 30, 20, '53')),
                         (['53'], ['', 'the mill as the miller of the village saw it.']))
        # A title and its text under an illustration, and the labels of a map, stay lines.
        self.assertEqual(len(cut((100, 1230, 300, 40, 'The old mill'), (100, 1290, 800, 20, 'It stood beside the river for many years'))[0]), 2)
        self.assertEqual(cut((300, 950, 200, 20, 'the northern river'))[1], ['', ''])
        text = [(0, 1220 + 25 * n, 1000, 20, 'a whole line of the body text of the page') for n in range(6)]
        self.assertEqual(len(cut(*text)[0]), 6)

    def test_a_title_below_a_drawing_stays_a_line(self):
        def cut(*texts, body=20):
            lines = layer_pictures._lines(texts, 1)
            kept, pictures, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, [(100, 100, 800, 900)], lines, [], marks=False, body=body)
            return [str(line[4]) for line in kept], [p[5] for p in pictures]
        title = (500, 1080, 150, 27, 'The young'), (500, 1120, 150, 27, 'miller')
        self.assertEqual(cut(*title), (['The young', 'miller'], ['']))
        self.assertEqual(cut((500, 1010, 150, 27, 'Miller')), (['Miller'], ['']))
        self.assertEqual(cut(*title, body=27), ([], ['The young miller']))
        self.assertEqual(cut(*title, body=None), ([], ['The young miller']))

    def test_only_body_text_goes_out_of_the_image(self):
        lines = layer_pictures._lines([(200, 150, 200, 20, 'a long label of the map')], 1)
        self.assertEqual(picture_cut._text_cover((180, 100, 300, 200), lines, 10), [])
        text = layer_pictures._lines([(200, y, 200, 20, 'a line of the body text') for y in (130, 155, 180)], 1)
        self.assertEqual(len(picture_cut._text_cover((180, 100, 300, 200), text, 10)), 3)
        # One line in the body type is text, and a line in small type is a label.
        page = layer_pictures._lines([(200, y, 400, 20, 'a line of the body text') for y in (500, 525, 550)], 1)
        self.assertEqual(len(picture_cut._text_cover((180, 100, 300, 200), text[:1] + page, 10)), 1)
        small = layer_pictures._lines([(200, 150, 200, 12, 'a long label of the map')], 1)
        self.assertEqual(picture_cut._text_cover((180, 100, 300, 200), small + page, 10), [])

    def test_a_picture_without_an_image_keeps_all_lines(self):
        lines = layer_pictures._lines([(0, 20, 1000, 20, 'a whole line of the body text')], 1)
        failed = []
        self.assertEqual(picture_cut.cut_pictures(mock.Mock(side_effect=OSError('disk full')), 300, [(180, 100, 300, 200)], lines, failed), (lines, [], 0))
        # The log shows the reason, because the book has no sign of the lost picture.
        self.assertEqual([str(e) for e in failed], ['disk full'])


class LinePictures(unittest.TestCase):
    def boxes(self, *lines):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest('no Pillow')
        image = Image.new('L', (1500, 1500), 250)
        draw = ImageDraw.Draw(image)
        for points in (((300, 300), (1200, 300), (1200, 1100), (300, 1100), (300, 300)), *lines):
            draw.line(points, fill=20, width=4)
        return ink_pictures.ink_pictures(None, [], 300, image=image)

    def sketches(self, *lefts, words=(), height=320):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest('no Pillow')
        image = Image.new('L', (1500, 1500), 250)
        draw = ImageDraw.Draw(image)
        for left in lefts:
            draw.line(((left, 400), (left + 30, 380 + height), (left + 160, 400 + height), (left + 130, 400)), fill=20, width=4)
        return ink_pictures.ink_pictures(None, list(words), 300, image=image)

    def test_a_photo_that_fills_a_page_without_text_is_one_picture(self):
        # The upper half is a light sky and the lower half is dark water.
        photo = Image.linear_gradient('L').resize((1500, 1500)).point([80 + v // 2 for v in range(256)]).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        self.assertEqual(ink_pictures.ink_pictures(None, [], 300, image=photo), [(0, 0, 1500, 1500)])
        # OCR must still see the print on dark paper with a shadow at the gutter.
        paper = Image.new('L', (1500, 1500), 190)
        paper.paste(90, (0, 0, 250, 1500))
        ImageDraw.Draw(paper).rectangle((600, 600, 1000, 640), fill=20)
        self.assertNotEqual(ink_pictures.ink_pictures(None, [], 300, image=paper), [(0, 0, 1500, 1500)])
        # A page of one colour has nothing for the book.
        self.assertEqual(ink_pictures.ink_pictures(None, [], 300, image=Image.new('L', (1500, 1500), 180)), [])
        self.assertNotEqual(ink_pictures.ink_pictures(None, [(300, 300, 200, 40, 99.0, 'word', (0,))], 300, image=photo), [(0, 0, 1500, 1500)])

    def test_a_row_of_small_sketches_is_one_picture(self):
        found = self.sketches(300, 600, 900)
        self.assertEqual(len(found), 1)
        self.assertGreater(found[0][2], 700)

    def test_one_small_sketch_is_no_picture(self):
        self.assertEqual(self.sketches(300), [])

    def test_a_number_between_two_ornaments_stays_text(self):
        self.assertEqual(self.sketches(300, 600, words=[(500, 500, 20, 40, 99.0, '5', (0,))]), [])

    def test_a_low_row_can_be_an_unread_heading(self):
        self.assertEqual(self.sketches(300, 600, 900, height=130), [])

    def test_a_shadow_strip_does_not_make_a_photo_larger(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest('no Pillow')
        image = Image.new('L', (2000, 3000), 250)
        draw = ImageDraw.Draw(image)
        draw.rectangle((300, 800, 1200, 1500), fill=90)
        draw.rectangle((1380, 300, 1450, 2700), fill=90)
        found = ink_pictures.ink_pictures(None, [], 300, image=image)
        self.assertEqual(len(found), 1)
        self.assertLess(found[0][3], 800)

    def test_sketches_with_text_between_them_are_no_picture(self):
        self.assertEqual(self.sketches(300, 600, words=[(470, 500, 90, 40, 99.0, 'word', (0,))]), [])

    def test_a_frame_around_text_is_no_picture(self):
        self.assertEqual(self.boxes(), [])

    def test_a_map_of_thin_lines_is_a_picture(self):
        found = self.boxes(*(((300, 380 + 80 * k), (750, 340 + 80 * k), (1200, 380 + 80 * k)) for k in range(9)))
        self.assertEqual(len(found), 1)
        self.assertGreater(found[0][2] * found[0][3], 0.9 * 900 * 800)


class PhotoGroups(unittest.TestCase):
    def found(self, *shapes, words=(), shade=250, names=()):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest('no Pillow')
        image = Image.new('L', (1500, 2100), 250)
        draw = ImageDraw.Draw(image)
        for shape in shapes:
            draw.rectangle(shape, fill=90)
        out = []
        for n, (x, y) in enumerate(words):
            draw.rectangle((x - 20, y - 20, x + 220, y + 50), fill=shade)
            for k in range(8):
                draw.rectangle((x + 25 * k, y, x + 25 * k + 8, y + 30), fill=20)
            out.append((x, y, 200, 30, 99.0, names[n] if names else 'name', (n,)))
        return ink_pictures.ink_pictures(None, out, 300, image=image)

    def test_photos_that_touch_and_the_names_beside_them_are_one_picture(self):
        photos = (200, 200, 700, 900), (700, 800, 1200, 1500), (200, 1400, 700, 1900)
        found = self.found(*photos, words=[(850, 300), (850, 600), (300, 1100), (850, 1700)])
        self.assertEqual(len(found), 1)
        self.assertGreater(found[0][2] * found[0][3], 0.95 * 1000 * 1700)

    def test_a_table_with_numbers_beside_shaded_empty_cells_stays_text(self):
        photos = (200, 200, 700, 900), (700, 800, 1200, 1500), (200, 1400, 700, 1900)
        places = [(850, 300), (850, 600), (300, 1100), (850, 1700)]
        self.assertEqual(self.found(*photos, words=places, names=('name', 'name', '1250', '14')), [])

    def test_a_lone_short_name_keeps_the_box_as_text_and_a_mark_does_not(self):
        photos = (200, 200, 700, 900), (700, 800, 1200, 1500), (200, 1400, 700, 1900)
        places = [(850, 300), (850, 340), (850, 600), (300, 1000), (850, 1700), (850, 1740)]
        for name, count in (('Ona', 0), ('-250', 0), ('^.ys^fsa', 1)):
            self.assertEqual(len(self.found(*photos, words=places, names=('name', 'name', 'name', name, 'name', 'name'))), count)
        # A short line of a caption stays in the text, so it does not stop the photos.
        self.assertEqual(len(self.found(*photos, words=places, names=('name', 'Ona', 'name', 'name', 'name', '1912'))), 1)

    def test_a_short_line_of_a_caption_inside_a_picture_stays(self):
        texts = [(200, 120, 200, 20, 'the keeper of the mill'), (200, 145, 60, 20, 'Ona'), (400, 250, 40, 20, '12')]
        lines = layer_pictures._lines(texts, 1)
        kept, _, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, [(100, 100, 800, 900)], lines, [], marks=False)
        self.assertEqual([str(line[4]) for line in kept], ['the keeper of the mill', 'Ona'])

    def test_a_large_mark_from_a_drawing_below_the_text_goes(self):
        texts = [(180, 1337, 1336, 47, 'the last full line above the drawing'), (180, 1980, 1336, 42, 'the next line of the text')]
        for mark, count in (((493, 1520, 234, 94, 'AS'), 2), ((493, 1395, 90, 60, 'Ona'), 3)):
            kept, _, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, [(180, 1390, 1344, 540)], [texts[0], mark, texts[1]], [])
            self.assertEqual(len(kept), count)

    def test_a_large_number_above_a_small_caption_stays(self):
        for y, height in ((130, 60), (140, 45), (135, 40)):
            texts = [(200, y, 120, height, '1863'), (200, 200, 200, 20, 'the keeper of the mill')]
            kept, _, _ = picture_cut.cut_pictures(lambda box, lossless: b'data', 300, [(100, 100, 800, 900)], texts, [])
            self.assertEqual([line[4] for line in kept], ['1863', 'the keeper of the mill'])

    def test_a_table_with_shaded_cells_stays_text(self):
        words = [(300 + 400 * k, 300 + 200 * n) for k in range(2) for n in range(8)]
        self.assertEqual(self.found((200, 200, 1200, 1900), words=words, shade=90), [])


class NamesUnderPhotos(unittest.TestCase):
    def test_only_lines_over_the_height_of_the_box_make_a_table(self):
        def table(*tops):
            return ink_pictures._table((0, 0, 1000, 1000), [(100, top, 200, 30, 99.0, 'name', (n,)) for n, top in enumerate(tops)])
        self.assertTrue(table(50, 300, 600, 900))
        self.assertFalse(table(800, 900))
        digits = [(100, top, 20, 30, 99.0, '7', (9,)) for top in (300, 600)]
        self.assertTrue(ink_pictures._table((0, 0, 1000, 1000), [(100, top, 200, 30, 99.0, 'name', (top,)) for top in (50, 100)], digits))


class DrawingParts(unittest.TestCase):
    def test_a_strip_beside_a_drawing_joins_it_but_not_over_text(self):
        drawing, strip = (100, 100, 600, 600), (100, 760, 600, 40)
        both = (100, 100, 600, 700)
        self.assertEqual(ink_pictures._with_parts([drawing], [strip], [], 90), [both])
        self.assertEqual(ink_pictures._with_parts([drawing], [(100, 900, 600, 40)], [], 90), [drawing])
        # Marks that OCR reads in the drawing do not stop the join, but a line of text does.
        self.assertEqual(ink_pictures._with_parts([drawing], [strip], [(200, 720, 60, 30, 99.0, 'II', (1,))], 90), [both])
        for text in ('caption', 'Jo', '7', '圖3'):
            self.assertEqual(ink_pictures._with_parts([drawing], [strip], [(200, 720, 200, 30, 99.0, text, (1,))], 90), [drawing], text)

    def test_the_text_between_two_pictures_stops_the_join(self):
        photos, strip = [(100, 100, 500, 400), (560, 600, 600, 500)], (100, 560, 40, 340)
        self.assertEqual(ink_pictures._with_parts(photos, [strip, (620, 100, 40, 520)], [(700, 540, 60, 30, 99.0, '1913', (1,))], 90), photos)
        self.assertEqual(len(ink_pictures._with_parts(photos, [strip], [], 90)), 1)

    def test_a_line_that_nobody_read_is_no_part_of_a_drawing(self):
        image = Image.new('L', (900, 200), 0)
        draw = ImageDraw.Draw(image)
        for x in range(20, 800, 30):
            draw.rectangle((x, 20, x + 18, 50), fill=255)
        draw.rectangle((20, 120, 800, 160), outline=255, width=3)
        self.assertTrue(ink_pictures._printed(image, (10, 10, 800, 50)))
        self.assertFalse(ink_pictures._printed(image, (10, 110, 800, 60)))

    def test_a_frame_around_text_does_not_join_a_drawing(self):
        self.assertEqual(ink_pictures._with_parts([(100, 100, 600, 600)], [(100, 720, 600, 200)], [(200, 800, 200, 30, 99.0, 'text', (1,))], 90), [(100, 100, 600, 600)])


class LayerTables(unittest.TestCase):
    def page(self, downs):
        # Four rows with lines between them, as a scan at 300 DPI, and the words of a text layer.
        image = Image.new('L', (1500, 900), 255)
        draw = ImageDraw.Draw(image)
        for y in (100, 200, 300, 400, 500):
            draw.rectangle((100, y, 1400, y + 3), fill=0)
        for x in downs:
            draw.rectangle((x, 100, x + 3, 503), fill=0)
        words = [(x, y, 120, 30, 99.0, text, n) for n, y in enumerate((130, 230, 330, 430)) for x, text in ((120, str(1960 + n)), (600, 'Name'), (1050, 'Place'))]
        return image, words

    def test_the_words_go_into_the_cells_of_a_grid(self):
        for downs in ((100, 500, 1000, 1397), (500, 1000)):
            image, words = self.page(downs)
            found, used = tables.from_words(image, words, 300)
            self.assertEqual([t[4] for t in found], [[[str(1960 + n), 'Name', 'Place'] for n in range(4)]])
            self.assertEqual(used, {0, 1, 2, 3})

    def test_a_grid_with_a_picture_or_a_line_that_goes_on_stays(self):
        image, words = self.page((100, 500, 1000, 1397))
        self.assertEqual(tables.from_words(image, [*words, (1430, 130, 60, 30, 99.0, 'more', 0)], 300), ([], set()))
        ImageDraw.Draw(image).rectangle((750, 210, 980, 290), fill=0)
        self.assertEqual(tables.from_words(image, words, 300), ([], set()))

    def test_a_row_or_a_photo_that_the_words_do_not_show_keeps_the_text(self):
        for gray, box in ((0, (620, 335, 650, 350)), (150, (600, 215, 950, 285))):
            image, words = self.page((100, 500, 1000, 1397))
            ImageDraw.Draw(image).rectangle(box, fill=gray)
            words = [w for w in words if not (box[0] <= w[0] + w[2] / 2 and w[1] // 100 == box[1] // 100 and w[0] == 600)]
            self.assertEqual(tables.from_words(image, words, 300), ([], set()), gray)

    def test_a_lost_second_line_in_a_cell_keeps_the_text(self):
        # The first box is a second line, and the second box is the end of a tilted line at the side of the cell.
        for box, count in (((610, 270, 640, 290), 0), ((900, 296, 990, 299), 1)):
            image, words = self.page((100, 500, 1000, 1397))
            ImageDraw.Draw(image).rectangle(box, fill=0)
            self.assertEqual(len(tables.from_words(image, [(x, 215 if y == 230 else y, *rest) for x, y, *rest in words], 300)[0]), count)

    def test_the_gray_fill_of_a_row_is_no_photo(self):
        image, words = self.page((100, 500, 1000, 1397))
        ImageDraw.Draw(image).rectangle((104, 104, 1396, 199), fill=190)
        for x in (500, 1000):
            ImageDraw.Draw(image).rectangle((x, 100, x + 3, 503), fill=0)
        self.assertEqual(len(tables.from_words(image, words[1:], 300)[0]), 1)

    def test_columns_of_prose_with_lines_are_no_table(self):
        image = Image.new('L', (1500, 2000), 255)
        draw = ImageDraw.Draw(image)
        for y in (100, 200, 1000, 1900):
            draw.rectangle((100, y, 1400, y + 3), fill=0)
        for x in (500, 1000):
            draw.rectangle((x, 100, x + 3, 1903), fill=0)
        words = [(x, y, 300, 30, 99.0, 'prose', (x, y)) for x in (120, 520, 1020) for y in (130, *range(220, 960, 50), *range(1020, 1860, 50))]
        self.assertEqual(tables.from_words(image, words, 300), ([], set()))

    def test_a_frame_around_text_is_no_table(self):
        image, words = self.page((100, 1397))
        self.assertEqual(tables.from_words(image, words, 300), ([], set()))

    def test_a_word_cut_in_a_cell_is_whole_again(self):
        def word(y, text):
            return (0, y, 90, 30, 99.0, text, y)
        self.assertEqual(tables._cell_text([word(0, 'asso-'), word(50, 'ciation')]), 'association')
        self.assertEqual(tables._cell_text([word(0, '1990-'), word(50, '1995')]), '1990- 1995')


class PicturePlaces(unittest.TestCase):
    def book(self, folder, tmp):
        # A page with two lines, and a picture between them whose caption left the lines.
        rows = [(10, top, 300, 12, [('words', (10, 12), 300, '', (top, 12))]) for top in (20, 200)]
        cut = [((10, 40, 100, 80), b'data', 'The mill', (10, 40, 100, 100))]
        tools = {name: mock.MagicMock() for name in ('calibre', 'calibre.ebooks', 'calibre.ebooks.metadata', 'calibre.ebooks.metadata.pdf')}
        pdf = os.path.join(tmp, 'a.pdf')
        open(pdf, 'w').close()
        with mock.patch.dict(sys.modules, tools), mock.patch.object(layer_model, '_pictures', lambda job: ((1, cut, [], {}, []), None)):
            return layer_model.book_from_lines(pdf, 'en', [(1, 600, 800, rows)], tmp, Log(), folder, 'paddle', tables={1: [(10, 300, 100, 50, [['cell']], True)]}).pages[0]

    def test_pictures_and_tables_get_their_places(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = self.book(tmp, tmp)
            self.assertEqual([(p.name, p.kind, p.caption) for p in page.pictures], [('ocr-picture-1-1.jpg', 'picture', 'The mill'), ('ocr-table-1-1.jpg', 'table', '')])
            self.assertEqual([ln.text for ln in page.lines], ['words', 'words'])

    def test_a_picture_that_cannot_be_saved_keeps_its_caption_as_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = self.book(os.path.join(tmp, 'missing'), tmp)
            self.assertEqual([p.kind for p in page.pictures], ['table'])
            self.assertEqual([ln.text for ln in page.lines], ['words', 'The mill', 'words'])


class LayerLines(unittest.TestCase):
    def test_parts_of_a_row_are_one_line(self):
        raw = xml((50, 100, 100, 18, 'plain <b>bold</b> &amp;', 0), (160, 101, 80, 18, 'end', 1), (400, 100, 80, 18, 'column', 0), (50, 130, 80, 18, ' ', 0))
        with mock.patch.object(common, 'hidden_xml', return_value=raw.encode()):
            self.assertEqual(layer_lines.text_layer_lines('a.pdf', 'tmp'), {1: (600, 800, [(50, 100, 190, 19, 'plain bold & end'), (400, 100, 80, 18, 'column')])})


class ScriptSigns(unittest.TestCase):
    def test_raised_and_lowered_signs_after_a_word(self):
        raw = ('<page width="100" height="100">'
               '<word xMin="10.0" yMin="10.0" xMax="20.0" yMax="20.0">m</word>'
               '<word xMin="20.0" yMin="9.0" xMax="23.0" yMax="15.0">2</word>'
               '<word xMin="30.0" yMin="10.0" xMax="40.0" yMax="20.0">H</word>'
               '<word xMin="40.0" yMin="16.0" xMax="43.0" yMax="22.0">2</word>'
               '<word xMin="50.0" yMin="10.0" xMax="60.0" yMax="20.0">word</word>'
               '<word xMin="61.0" yMin="16.0" xMax="64.0" yMax="22.0">|</word>'
               '<word xMin="70.0" yMin="10.0" xMax="80.0" yMax="20.0">next</word></page>')
        self.assertEqual(layer_model._script_signs(raw), {1: [('m', '2', '^'), ('H', '2', '_')]})

    def test_a_raised_minus_and_its_number_are_one_sign(self):
        raw = ('<page width="100" height="100">'
               '<word xMin="10.0" yMin="10.0" xMax="20.0" yMax="20.0">10</word>'
               '<word xMin="20.0" yMin="9.0" xMax="23.0" yMax="15.0">–</word>'
               '<word xMin="23.0" yMin="9.0" xMax="26.0" yMax="15.0">1</word>'
               '<word xMin="30.0" yMin="10.0" xMax="40.0" yMax="20.0">deci</word></page>')
        self.assertEqual(layer_model._script_signs(raw), {1: [('10', '–1', '^')]})
        self.assertEqual(layer_model._script_signs(raw.replace('yMin="9.0" xMax="26.0" yMax="15.0"', 'yMin="10.0" xMax="26.0" yMax="20.0"')), {})

    def test_a_sign_is_not_found_inside_a_longer_number(self):
        self.assertEqual(layer_model._sign_place('1066', '106', True), -1)
        self.assertEqual(layer_model._sign_place('H2O', 'H2', True), 0)
        self.assertEqual(layer_model._sign_place('Hm2', 'm2', True), -1)

    def test_signs_mark_the_letters_of_the_model_word(self):
        word = book_model.Word('m2,', (0, 0, 10, 10))
        book = book_model.Book('lt', pages=[book_model.Page(1, 100, 100, 300, '', [book_model.Line((0, 0, 10, 10), 'm2,', [word])], [])])
        self.assertEqual(layer_model._mark_scripts(book, {1: [('m', '2', '^')]}), 1)
        self.assertEqual(word.script, ' ^ ')


class Lines(unittest.TestCase):
    def test_spacing_accent_after_a_letter_becomes_a_combining_accent(self):
        self.assertEqual(layer_model._accents('mi`nuso rai˜dė'), 'mìnuso raĩdė')

    def test_apostrophe_signs_stay(self):
        self.assertEqual(layer_model._accents("It´s don`t O´Brien"), "It´s don`t O´Brien")

    def test_accent_at_the_word_end_becomes_a_combining_accent(self):
        self.assertEqual(layer_model._accents('graži` gėlė˜,'), 'gražì gėlė' + chr(0x303) + ',')

    def test_spacing_accent_alone_stays(self):
        self.assertEqual(layer_model._accents('[`], [´]'), '[`], [´]')

    def test_soft_hyphen_parts_join_only_as_the_plain_text_gives_them(self):
        # pdftohtml gives a space at a soft hyphen, but pdftotext keeps the word whole, so only its parts join.
        raw = xml((50, 100, 400, 18, 'todėl mo kyk los ir mo kyk la', 0))
        found = [[w[0] for w in ln[4]] for ln in page_lines(raw, ['todėl mo\xadkyk\xadlos ir mo kyk la'])]
        self.assertEqual(found, [['todėl', 'mokyklos', 'ir', 'mo', 'kyk', 'la']])

    def test_soft_hyphen_join_when_pdftohtml_kept_some_of_them(self):
        raw = xml((50, 100, 400, 18, 'reikia pa rodyti', 0))
        found = [[w[0] for w in ln[4]] for ln in page_lines(raw, ['reikia pa\xadro\xaddyti'])]
        self.assertEqual(found, [['reikia', 'parodyti']])

    def test_soft_hyphen_parts_before_a_line_end_keep_the_end_hyphen(self):
        raw = xml((50, 100, 400, 18, 'tiesų ste buk\xad', 0))
        found = [[w[0] for w in ln[4]] for ln in page_lines(raw, ['tiesų ste\xadbuk\xad'])]
        self.assertEqual(found, [['tiesų', 'stebuk-']])

    def test_soft_hyphen_parts_of_a_word_over_two_lines(self):
        # pdftotext joins the two lines into one word, so each line has a part of it.
        raw = xml((50, 100, 400, 18, 'tiesų ste buk\xad', 0), (50, 120, 400, 18, 'lin gas reginys', 0))
        found = [[w[0] for w in ln[4]] for ln in page_lines(raw, ['tiesų ste\xadbuklin\xadgas reginys'])]
        self.assertEqual(found, [['tiesų', 'stebuk-'], ['lingas', 'reginys']])

    def test_soft_hyphen_at_a_line_end_joins_nothing(self):
        raw = xml((50, 100, 400, 18, 'plokš tel ės', 0))
        found = [[w[0] for w in ln[4]] for ln in page_lines(raw, ['plokš\xad'])]
        self.assertEqual(found, [['plokš', 'tel', 'ės']])

    def test_space_of_its_own_separates_two_words(self):
        # A born-digital PDF can give the space between two words as a narrow element of its own.
        found = words(xml((50, 100, 160, 18, 'he lives in Iowa,', 0), (210, 99, 2, 18, '<b> </b>', 0), (212, 100, 80, 18, 'has three', 0)))
        self.assertEqual(found, [['he', 'lives', 'in', 'Iowa,', 'has', 'three']])

    def test_a_word_a_pixel_lower_in_a_wide_gap_stays_at_its_place(self):
        def item(left, top, w, text):
            return (left, top, w, 15, [(text, '')])
        line = [item(66, 273, 16, '—'), item(90, 273, 47, 'Such'), item(154, 274, 48, 'things'), item(214, 273, 54, 'must'), item(286, 273, 30, 'be')]
        body = [item(46 + 50 * k, 300 + 21 * n, 46, 'letter') for n in range(12) for k in range(6)]
        self.assertIn('— Such things must be', [' '.join(w[0] for w in ln[4]) for ln in layer_model._page_lines(line + body)])

    def test_a_row_is_in_a_gap_only_at_the_height_of_its_line(self):
        def row(left, right, top, *parts):
            return [left, top, right, top + 15, [(x, w, 15, [('word', '')], top) for x, w in parts], {(top, 15)}]
        host = [(50, 40), (200, 40)]
        for top, left, count in ((101, 110, 1), (108, 110, 2), (101, 80, 2), (101, 260, 2)):
            self.assertEqual(len(layer_model._fill_gaps([row(50, 240, 100, *host), row(left, left + 40, top, (left, 40))])), count, (top, left))

    def test_large_initial_starts_its_word_and_keeps_the_line_order(self):
        # A large initial covers the lines beside it, so a join with all of them would mix their words.
        found = words(xml((50, 100, 40, 60, 'A', 0), (95, 104, 250, 18, 'lice was tired of sitting', 0), (95, 124, 250, 18, 'by her sister on the bank', 0),
                          (95, 144, 250, 18, 'and of having nothing to do', 0), (50, 164, 300, 18, 'Then Alice saw the rabbit go', 0),
                          (50, 184, 300, 18, 'by, and Alice ran after it', 0), (50, 204, 300, 18, 'Alice was not a bit hurt', 0)))
        self.assertEqual(found[0][:2], ['Alice', 'was'])
        self.assertEqual(found[1][:3], ['by', 'her', 'sister'])

    def words_of_elements(self, cap, first, *rows, height=60):
        # An OCR program gives each word as an element, and its box of the initial starts below the top of the first line.
        items = [(50, 114, 27, height, cap, 0)]
        for k, text in enumerate((first, *rows)):
            left = 75 if k < 3 else 50
            for word in text.split():
                items.append((left, 100 + 22 * k, 9 * len(word), 15, word, 0))
                left += 9 * len(word) + 6
        return words(xml(*items))

    def test_large_initial_beside_lines_of_word_elements_keeps_their_order(self):
        found = self.words_of_elements('A', 'lice was tired of sitting', 'by her sister on the bank', 'and of having nothing to do', 'Then Alice saw the rabbit')
        self.assertEqual([' '.join(ln) for ln in found], ['Alice was tired of sitting', 'by her sister on the bank', 'and of having nothing to do', 'Then Alice saw the rabbit'])

    def test_letter_of_an_abbreviation_is_no_word(self):
        rows = ['p. 12 p. 14 p. 16', 'p. 18 p. 20 p. 22', 'po to jis ėjo namo', 'o jis ėjo, o ji ne, o mes']
        self.assertEqual(self.words_of_elements('P', 'o metų jis grįžo namo', *rows)[0][:2], ['Po', 'metų'])

    def test_large_letter_beside_one_line_stays_in_it(self):
        self.assertEqual(self.words_of_elements('B', 'vitamin is in the food', height=26)[0][0][:1], 'B')

    def test_letter_that_is_a_word_stays_before_a_rare_word(self):
        # "A" is a word of the book, so it joins only a word that the book has elsewhere.
        rows = [(50, 100, 40, 60, 'A', 0), (95, 104, 250, 18, 'sumptuous feast was laid out', 0)]
        rows += [(50, 124 + 20 * k, 300, 18, 'a cat and a dog and a bird', 0) for k in range(3)]
        found = words(xml(*rows))
        self.assertEqual(found[0][:2], ['A', 'sumptuous'])

    def test_letter_that_is_a_word_stays_before_a_more_frequent_word(self):
        # "A long" stays two words, because the book has "long" more often than "along".
        rows = [(50, 100, 40, 60, 'A', 0), (95, 104, 250, 18, 'long time ago there was', 0)]
        rows += [(50, 124 + 20 * k, 300, 18, 'a long way and a long day along', 0) for k in range(3)]
        found = words(xml(*rows))
        self.assertEqual(found[0][:2], ['A', 'long'])

    def test_letter_that_is_no_word_starts_a_frequent_word(self):
        # "T" is no word of the book, so "T" and "his" make "This" even with "his" more frequent.
        rows = [(50, 100, 40, 60, 'T', 0), (95, 104, 250, 18, 'his was the day of his', 0)]
        rows += [(50, 124 + 20 * k, 300, 18, 'his dog and his cat and this', 0) for k in range(3)]
        found = words(xml(*rows))
        self.assertEqual(found[0][:2], ['This', 'was'])

    def test_footnote_over_the_gutter_stays_one_line(self):
        # A footnote in two elements goes over the gutter of the columns above it, and the gutter does not cut it.
        rows = [(50, 100 + 20 * k, 200, 18, f'left column line {k} with words', 0) for k in range(12)]
        rows += [(270, 100 + 20 * k, 200, 18, f'right column line {k} with words', 0) for k in range(12)]
        rows += [(50, 360, 120, 14, '1 See the long', 0), (175, 360, 280, 14, 'history of the whole matter in the book', 0)]
        found = words(xml(*rows))
        self.assertIn(['1', 'See', 'the', 'long', 'history', 'of', 'the', 'whole', 'matter', 'in', 'the', 'book'], found)

    def test_soft_hyphen_ends_a_split_word(self):
        found = words(xml((50, 100, 300, 18, 'the old auto\xadmo\xad', 0), (50, 122, 300, 18, 'bile went on', 0)))
        self.assertEqual(found, [['the', 'old', 'automo-'], ['bile', 'went', 'on']])

    def test_soft_hyphen_with_a_space_after_it_ends_a_split_word(self):
        found = words(xml((50, 100, 300, 18, 'the old auto\xadmo\xad ', 0), (50, 122, 300, 18, 'bile went on', 0)))
        self.assertEqual(found, [['the', 'old', 'automo-'], ['bile', 'went', 'on']])

    def test_formulas_stay_apart_and_spaced_numbers_join(self):
        # A table cell is an element of its own, so only the single characters of one element can join.
        found = words(xml((50, 100, 300, 18, 'x = y + z', 0), (50, 122, 300, 18, 'VILNIUS 2 0 0 4', 0)))
        self.assertEqual(found, [['x', '=', 'y', '+', 'z'], ['VILNIUS', '2004']])

    def test_letter_spaced_heading_becomes_words(self):
        found = words(xml((100, 100, 300, 18, 'P A S T A N G Ų   P R A S M Ė', 0)))
        self.assertEqual(found, [['PASTANGŲ', 'PRASMĖ']])

    def test_letter_spaced_word_in_a_line_becomes_one_word(self):
        found = words(xml((100, 100, 400, 18, 'Vyras j u o d a i s drabužiais bėgo, tarė j i s .', 0)))
        self.assertEqual(found, [['Vyras', 'juodais', 'drabužiais', 'bėgo,', 'tarė', 'jis.']])

    def test_letter_spaced_word_keeps_its_marks(self):
        found = words(xml((100, 100, 400, 18, '- N e , - tarė ji. "Hey J u d e . . . " choras', 0)))
        self.assertEqual(found, [['-', 'Ne,', '-', 'tarė', 'ji.', '"Hey', 'Jude..."', 'choras']])

    def test_small_word_lower_than_its_line_stays_in_it(self):
        # Tom Sawyer: an "I" of a smaller font has its own top, but it is inside the height of its line.
        found = words(xml((46, 164, 5, 7, '"', 0), (54, 169, 3, 5, 'I', 0), (63, 167, 48, 8, 'never did', 0), (116, 168, 15, 6, 'see', 0),
                          (50, 190, 120, 8, 'She went to the door', 0)))
        self.assertEqual(found, [['"', 'I', 'never', 'did', 'see'], ['She', 'went', 'to', 'the', 'door']])

    def test_normal_short_words_stay(self):
        found = words(xml((100, 100, 300, 18, 'he is in a big old house', 0)))
        self.assertEqual(found, [['he', 'is', 'in', 'a', 'big', 'old', 'house']])

    def test_words_with_own_tops_make_one_line(self):
        # An old OCR layer gives each word its own top and height.
        found = words(xml((40, 103, 23, 10, 'Why', 0), (68, 105, 14, 5, "it's", 0), (86, 104, 41, 8, 'you', 0),
                          (132, 101, 30, 11, 'Ben', 0), (40, 121, 25, 8, 'Say', 0), (70, 118, 20, 8, 'go', 0)))
        self.assertEqual(found, [['Why', "it's", 'you', 'Ben'], ['Say', 'go']])

    def test_words_of_one_ocr_line_join_over_dirt_gaps(self):
        # An OCR program gives the words of its line the same top and height, also with wide gaps between them.
        found = words(xml((50, 100, 60, 18, 'one', 0), (118, 100, 62, 18, 'two', 0), (290, 100, 60, 18, 'three', 0),
                          (50, 130, 60, 18, 'next', 0), (115, 130, 60, 18, 'line', 0)))
        self.assertEqual(found, [['one', 'two', 'three'], ['next', 'line']])

    def test_columns_stay_apart(self):
        # pdftohtml gives each line of a column as one element, so a gap between two elements is a gutter.
        texts = []
        for k in range(8):
            texts.append((50, 100 + 20 * k, 220, 16, 'left column words of a line here', 0))
            texts.append((292, 100 + 20 * k, 220, 16, 'right column words of a line here', 0))
        lines = page_lines(xml(*texts))
        self.assertEqual(len(lines), 16)
        self.assertTrue(all(ln[2] < 250 for ln in lines))

    def column(self, left, lines, top=100):
        # An OCR program can give each word as an element, and all words of a line have one top and height.
        return [(left + 44 * k, top + 20 * n, 38, 16, f'w{n}{chr(97 + k)}', 0) for n in range(lines) for k in range(5)]

    def test_columns_of_words_with_a_narrow_gutter_stay_apart(self):
        # The gutter is as wide as a word gap, so only the order of the words shows it, also beside the short last lines.
        title = [(200, 60, 60, 16, 'Title', 0), (262, 60, 60, 16, 'words', 0)]
        lines = page_lines(xml(*title, *self.column(50, 13), *self.column(280, 11)))
        self.assertEqual(len(lines), 25)
        self.assertEqual({ln[0] for ln in lines}, {200, 50, 280})

    def test_a_short_column_beside_a_long_one_stays_apart(self):
        # The left column has too few lines in each band of the page, but the whole page shows the gutter.
        left = self.column(50, 3) + self.column(50, 3, top=300)
        lines = page_lines(xml(*left, *self.column(280, 13)))
        self.assertEqual(len(lines), 19)

    def test_columns_stay_apart_below_a_row_that_crosses_the_gutter(self):
        left, right = self.column(50, 28), self.column(280, 28)
        across = [item for item in left + right if item[1] == 580]
        lines = page_lines(xml(*[i for i in left if i[1] < 580], *across, *[i for i in left if i[1] > 580], *[i for i in right if i[1] != 580]))
        self.assertEqual(len(lines), 55)

    def test_a_table_row_of_words_below_columns_stays_one_line(self):
        rows = [(50 + 90 * k, 420 + 20 * n, 30, 16, f'{n}.{k}', 0) for n in range(4) for k in range(5)]
        lines = page_lines(xml(*self.column(50, 12), *self.column(280, 12), *rows))
        self.assertEqual([len(ln[4]) for ln in lines if ln[1] >= 420], [5] * 4)

    def test_words_that_go_over_both_columns_row_by_row_do_not_change(self):
        rows = sorted(self.column(50, 12) + self.column(280, 12), key=lambda item: item[1])
        self.assertEqual(len(page_lines(xml(*rows))), 12)

    def test_style_comes_from_tags_and_font_name(self):
        lines = page_lines(xml((50, 100, 400, 18, 'plain <b>bold</b> words', 0), (50, 122, 400, 18, 'all italic', 1)))
        self.assertEqual([(w[0], w[3]) for w in lines[0][4]], [('plain', ''), ('bold', 'b'), ('words', '')])
        self.assertEqual([w[3] for w in lines[1][4]], ['i', 'i'])

    def test_model_lines_get_the_scale(self):
        lines = page_lines(xml((50, 100, 300, 18, 'two words', 0)))
        out = layer_model.to_lines(lines, 2, 2)
        self.assertEqual(out[0].box, (100, 200, 600, 36))
        self.assertEqual(out[0].text, 'two words')
        self.assertEqual(out[0].words[0].box[0], 100)



def bbox(*rows):
    # Each row is a list of (word, width), and each word stands after a gap of its own.
    out = []
    for top, words in rows:
        x = 50.0
        for text, width, gap in words:
            out.append(f'<word xMin="{x}" yMin="{top}" xMax="{x + width}" yMax="{top + 14}">{text}</word>')
            x += width + gap
    return '<page width="400" height="600">' + ''.join(out) + '</page>'


class SpacedLetters(unittest.TestCase):
    NORMAL = [('Daug', 25, 2.5), ('žodžių', 35, 2.5), ('rašomi', 30, 3)]

    def found(self, *rows):
        return {n: [letters for letters, _ in v] for n, v in layer_model._spaced_words(bbox(*rows)).items()}

    def test_spaced_emphasis_in_a_line_joins(self):
        spaced = [(c, 4, 1.6) for c in 'atskira'] + [('i,', 6, 6), ('pvz.', 20, 2.5)]
        self.assertEqual(self.found((100, self.NORMAL + spaced), (120, self.NORMAL * 3)), {1: ['atskirai']})
        # A kerned pair with almost no gap keeps the even gap of the other letters.
        kerned = [(c, 4, 1.6) for c in 'atsk'] + [('i', 4, 0.1)] + [(c, 4, 1.6) for c in 'ra'] + [('i', 4, 6), ('pvz.', 20, 2.5)]
        self.assertEqual(self.found((100, self.NORMAL + kerned), (120, self.NORMAL * 3)), {1: ['atskirai']})
        # A letter with a combining mark is one letter of the word.
        accent = [(c, 4, 1.6) for c in ['t', 'i', 'k', 'a\N{COMBINING OGONEK}', 's', 't', 'a']] + [('i', 4, 6), ('pvz.', 20, 2.5)]
        self.assertEqual(self.found((100, self.NORMAL + accent), (120, self.NORMAL * 3)), {1: ['tikąstai']})

    def test_spaced_word_joins_at_its_place(self):
        line = book_model.Line((0, 0, 100, 10), 'a t s k i r a i, pvz.', [book_model.Word(t, (100 + 10 * k, 400, 8, 40)) for k, t in enumerate('a t s k i r a i, pvz.'.split())])
        other = book_model.Line((0, 0, 100, 10), 'a t s k i r a i', [book_model.Word(t, (100 + 10 * k, 100, 8, 40)) for k, t in enumerate('a t s k i r a i'.split())])
        book = book_model.Book('lt', pages=[book_model.Page(1, 100, 100, 72, lines=[other, line])])
        self.assertEqual(layer_model._join_spaced(book, {1: [('atskirai', (100, 400, 178, 440))]}), 1)
        self.assertEqual((line.text, other.text), ('atskirai, pvz.', 'a t s k i r a i'))
        self.assertEqual(line.words[0].box, (100, 400, 78, 40))

    def test_labels_and_a_spaced_head_line_stay(self):
        labels = [('Trikampio', 40, 1.8), ('A', 4, 1.8), ('B', 4, 1.8), ('C', 4, 1.8), ('kampai', 30, 1.8), ('yra', 15, 1.8), ('lygūs', 25, 1.8)]
        head = [(c, 4, 1.3) for c in 'RAŠTA'] + [('S', 4, 4)] + [('I', 3, 1.3), ('R', 4, 4)] + [(c, 4, 1.3) for c in 'PAGRINDINIAI']
        self.assertEqual(self.found((100, labels), (120, head), (140, self.NORMAL * 4)), {})


class OwnLetters(unittest.TestCase):
    def test_a_romanian_letter_in_a_lithuanian_layer_is_the_letter_of_the_language(self):
        self.assertEqual(layer_model.own_letters('Ţmogus ţino, kaž', 'lt'), 'Žmogus žino, kaž')
        self.assertEqual(layer_model.own_letters('Žmogus žino, Constanţa', 'lt'), 'Žmogus žino, Constanţa')
        self.assertEqual(layer_model.own_letters('Constanţa ' + 'upe tek pro nama ' * 50, 'lt')[:9], 'Constanţa')
        tagged = '<word xMin="28.320000" yMin="5.259720" xMax="66.215640" yMax="31.592280">upetekpronamai</word>' * 10 + '<word>ţmogus</word>'
        self.assertIn('žmogus', layer_model.own_letters(tagged, 'lt'))
        self.assertEqual(layer_model.own_letters('Constanţa', 'ro'), 'Constanţa')
        self.assertEqual(layer_model.own_letters('Constanţa', None), 'Constanţa')


if __name__ == '__main__':
    unittest.main()
