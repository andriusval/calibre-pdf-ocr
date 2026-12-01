# Texts of the e2e test

These texts are in the public domain in Lithuania, because each author died more than 70 years ago. `corpus.json` gives the author, the year of death and the work.

The texts come from editions of the "Mokinio skaitiniai" series and of other books. We took only the text of the author, without the prefaces and the notes of the editors. We corrected the line-end hyphens of the OCR and the verse lines.

`make_pdfs.py` makes its own page images from these texts. Thus the test uses no scans of a printed edition.

Add a text only if its author died more than 70 years ago. Also give the author, the year of death and the work in `corpus.json`.
