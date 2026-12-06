# Texts of the e2e test

These texts are in the public domain in Lithuania, because each author died more than 70 years ago. `corpus.json` gives the author, the year of death and the work.

The texts come from editions of the "Mokinio skaitiniai" series and of other books. We took only the text of the author, without the prefaces and the notes of the editors. We corrected the line-end hyphens of the OCR and the verse lines.

`make_pdfs.py` makes its own page images from these texts. Thus the test uses no scans of a printed edition.

The texts are Markdown files, and each file is also the expected book:

- `# ` starts a heading. An empty line separates the paragraphs. A verse paragraph keeps its lines.
- `**bold**` and `*italic*` give the style of the words.
- `![](draw:<name>)` is a picture between two paragraphs. `make_pdfs.py` draws it: a name that starts with `gray` gives a grayscale picture, and other names give line art.
- A table has the Markdown table form.
- A comment changes the layout of the next block: `<!-- picture inside the next paragraph -->`, `<!-- table: grid -->`, `<!-- table: shaded -->` and `<!-- table: plain -->`.
- `word[^1]` puts the footnote mark 1 after the word, and a line `[^1]: text` after the paragraph gives the footnote. `make_pdfs.py` draws the footnotes at the bottom of the page of the mark. The book must keep each footnote as a separate block after the paragraph of its mark.
- `<!-- contents page -->` and `<!-- blank page -->` add a page that the book must not have as a separate page.

`knyga.md` is a short book from parts of three texts. Each chapter starts on a new page. We added the tables, the pictures, and the bold and italic words.

The `footer` field of a text in `corpus.json` gives the footer text, which `make_pdfs.py` draws with the page number at the bottom of each page. The book must not have the footers, the page numbers and the running heads.

Add a text only if its author died more than 70 years ago. Also give the author, the year of death and the work in `corpus.json`.
