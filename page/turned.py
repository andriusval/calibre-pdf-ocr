# A page that is upside down or on its side: its upright image, for the OCR and for the picture search.

import collections

# The top and the bottom share of a page where a running head or a page number can stay upright on a turned page.
MARGIN_BAND = 0.12

# The clockwise angle, and the boxes (left, top, right, bottom) of the upright lines in the margins as parts of the page.
Turn = collections.namedtuple('Turn', 'angle heads')


def upright(image, turn):
    # The upright lines go above and below the turned page, because the running head search takes the first and the last line.
    from PIL import Image
    from calibre_plugins.pdf_ocr.page.ink_pictures import paper_level
    # White areas on gray paper would make the paper look like ink in the picture search.
    paper = (paper_level(image.convert('L')),) * len(image.getbands())
    paper = paper if len(paper) > 1 else paper[0]
    width, height = image.size
    heads = [tuple(round(v * side) for v, side in zip(box, (width, height) * 2)) for box in turn.heads]
    body = image.copy()
    for box in heads:
        body.paste(paper, box)
    # Pillow turns counter-clockwise.
    body = body.rotate(-turn.angle, expand=True, fillcolor=paper)
    above = max((box[3] for box in heads if box[1] < height / 2), default=0)
    below = height - min((box[1] for box in heads if box[1] >= height / 2), default=height)
    out = Image.new(image.mode, (max(width, body.width), above + body.height + below), paper)
    out.paste(body, ((out.width - body.width) // 2, above))
    for box in heads:
        # Each line keeps its distance from its page edge, as on the other pages.
        top = box[1] if box[1] < height / 2 else out.height - height + box[1]
        out.paste(image.crop(box), (box[0] + (out.width - width) // 2, top))
    return out
