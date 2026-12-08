# The results of the last Tesseract conversion, for the log and the book model.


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
# The PDF pages that Tesseract turned upright or kept as pictures, by state, for the report of the pages to check.
PAGE_STATES = {}
