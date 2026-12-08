# The results of the last Tesseract conversion; the HTML repairs after calibre read them.


# The errors of the picture search, which the page threads add and the conversion log shows.
PICTURE_ERRORS = []
TABLE_ERRORS = []
STYLE_ERRORS = []
# The tables of the last conversion by picture name: (rows, ruled).
TABLES = {}
# The captions of the pictures by picture name; the HTML repair puts each caption after its picture.
CAPTIONS = {}
# The printed page number is the PDF page minus this offset, up to the last numbered PDF page; None when no clear offset.
PAGE_OFFSET = {'offset': None, 'last': None}
# Pairs (last words of a line, first words of the next line) where the paragraph goes on, also across a page break.
JOINED_LINES = set()
# Pairs (last words of a line, first words of the next line) of verse, where calibre must not join the lines.
VERSE_LINES = []
# The PDF pages that Tesseract turned upright or kept as pictures, by state, for the report of the pages to check.
PAGE_STATES = {}
