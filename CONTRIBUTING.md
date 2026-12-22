# Contribute to PDF OCR Converter

This file is for people and for AI agents. Read all of it before you open an issue, a pull request (PR) or a comment. We can close an issue or a PR that does not follow these rules without a review.

The short version:

1. Never send us a PDF or a scan of a book that is not yours to share.
2. Use the issue forms and the PR template, and attach the conversion log.
3. Search the open and the closed issues before you open a new issue.
4. Write in English, and follow the writing rules below.
5. Make one topic for each issue and for each PR.
6. A person is the author of each issue and each PR, also when an AI tool wrote the text.

## PDF files and scans

Most books are under copyright. A PDF of a book that you bought, or a scan that you made of it, is not yours to share. We cannot accept these files, and we delete them.

- Do not attach a book file or a page image to an issue, a PR or a comment. This rule includes PDF, DjVu, EPUB and archive files.
- Do not send these files by email or as a download link.
- Do not add them to the repository, also not as test files. The CI rejects a PR that adds them.

Usually, the conversion log has all the data that we need. It has the versions, the options, the pdfinfo data of the PDF, the OCR route and a quality check. See "Report a Problem" in the README.

When we need a sample, use one of these:

- A small PDF that you made yourself, for example a scan of a page with your own text.
- A public domain book from a public source, such as the Internet Archive, Project Gutenberg or a national library. Give the link and the page numbers. Do not attach the file.

Before you attach a log, remove private data from it. The log has the file name of the PDF, but not its folder. If the file name has private data, rename the PDF and convert it again.

## Writing rules

Issues, PRs, comments, commit messages, code comments and docs use English. They follow the ASD-STE100 Simplified Technical English writing rules. Short and clear text is easy to read for all users, also for users with a different first language, and for translation tools.

- Write 20 words or fewer in an instruction, and 25 words or fewer in other sentences.
- Write 6 sentences or fewer in a paragraph.
- Write one instruction or one topic in each sentence.
- Use the active voice in instructions. Start an instruction with a verb, for example "Open the Convert dialog".
- Use simple tenses, for example "The conversion stopped". Do not use the perfect or the progressive tenses.
- Do not use an -ing word as a verb, a noun or a modifier, except in a technical name.
- Keep the articles and the word "that": "Make sure that the log is complete".
- Use 3 nouns or fewer in a noun cluster.
- Use one name for one thing, every time.
- Do not use slang, idioms or metaphors.

We do not use the approved-word dictionary of the standard. Thus we say that a text follows the ASD-STE100 writing rules, not that it is "compliant".

The script `tools/ste100_check.py` checks the mechanical rules. Run it on your text before you post it:

```
python3 tools/check_text.py issue my-issue.md        # an issue or a comment
python3 tools/check_text.py "pull request" pr.md     # a PR description
python3 tools/ste100_check.py --diff origin/main     # the lines that your branch adds
```

The checker can be wrong. If a finding is not correct, tell us in the PR, and we decide.

## Report a problem

1. Use the newest plugin version and, if possible, the newest calibre.
2. Search the open and the closed issues for the same problem. This step is mandatory. Use words from the error message and the log.
3. If you find the same problem, add your data to that issue. Do not open a new issue.
4. If you find a similar issue that is not the same problem, give its link in the "Similar issues" field.
5. Open the "Bug report" form. Blank issues are not available.
6. Write one problem in each issue.
7. Attach the full conversion log (Jobs > Show job details in calibre).

A good bug report has these items:

- the plugin, calibre and operating system versions (the log has them);
- the OCR engine and the options that you changed;
- the steps, the result that you expected and the result that you got;
- the type of the PDF: a scan without text, a searchable PDF from an OCR program, or a PDF with text;
- the program that made the PDF, if you know it.

Send security problems through a private security advisory of this repository, not as an issue. See [SECURITY.md](SECURITY.md). Questions about calibre itself go to the calibre forum on MobileRead.

## Change the code

Open an issue before you start work on a new feature, a new dependency or a large change. Wait for an answer from a maintainer, so that you do not do work that we cannot accept.

### Set up

- Install calibre 7.20 or newer, and calibre 9.0 or newer for the PDFOxide engine. We test with the newest calibre release.
- Make a fork, and make a branch from `main` for each topic.
- Make the plugin zip with `python3 build.py`. Close calibre and install it with `./install.sh`, or use Preferences > Plugins > Load plugin from file.

### Code rules

- Keep `__init__.py` light. calibre imports it at each start, so import heavy modules (pdf_oxide, onnxruntime, Qt widgets) only inside the functions that use them.
- Pin each new download to a version and its SHA-256, as `requirements.txt`, `ocr_models.json` and `tessdata_*.json` do. Then run the scripts in `tools/` that check these files.
- PDFOxide and Tesseract give their lines to the same book model, so a change of the model rules applies to both. Check such a change also with PDFOxide. Keep the PDFOxide code in `engines/pdfoxide/`. The plugin modules outside this folder call only `engines/pdfoxide/__init__.py`. Both engines implement `Engine` in `engines/__init__.py`. Shared code must not check the name of an engine; add an ability to `Engine` or use the data of the model.
- Do not add a Python dependency without an issue first. calibre has its own Python, and users cannot install packages into it.
- Write comments as one line with `#`. A comment has one sentence of 25 words or fewer, and it gives a reason. It does not repeat what the code does.
- Do not add docstrings and block comments.
- Do not change the version in `__init__.py`. The maintainers change it for a release.

### Rules must be general

A rule of the book model must work on books that nobody tested. We do not merge a rule that fixes one book and helps no other book.

- Do not put the name of a book, a publisher or a file into the code or the tests.
- Take a limit from the measures of the book itself, for example the body type size, the line pitch or a share of the lines. Do not tune a fixed number until one PDF passes.
- Lost text is the worst error. Extra text, such as a running head that stays, is better than a lost paragraph. A rule that removes text must remove only text that repeats, such as running heads and page numbers.

### Test

Test each change with real conversions in calibre, and with PDF files that you can use legally. Test the routes that your change touches:

- a PDF with a text layer, which goes into the book model without OCR;
- a scanned PDF without a text layer, with Tesseract and with PDFOxide if your change touches it;
- a searchable PDF from an OCR program, with and without Force OCR, if your change touches it.

The `e2e` workflow does an automatic test of these routes. `tests/make_pdfs.py` makes book pages from the public domain Markdown texts in `tests/corpus/`, with small scan defects. Then `tests/run_e2e.py` converts the PDF files to EPUB with calibre and compares the books with the texts. It measures the character and word error rates, the paragraphs, the verse lines, the split words and the page headers. One case sets `PDF_OCR_TEST_REFLOW`, which makes the book model and Tesseract fail, so calibre's reflow converts the text layer. That route runs only after such failures, so only this case tests it.

The test also measures the book structure that a reader sees. These are the headings, the table of contents, the page breaks and the empty pages. The test also measures the pictures, the tables, bold and italics, and the seconds per page. For each book, the test writes a Markdown file that you can compare with the source text. `tests/e2e_limits.json` has the limits. To run the test on your computer:

```
pip install pillow pyphen rapidfuzz
python3 tests/make_pdfs.py /tmp/pdfs
python3 build.py --allow-dirty
python3 tests/run_e2e.py /tmp/pdfs --plugin dist/calibre-pdf-ocr-<version>.zip --calibre <folder of ebook-convert>
```

The test uses its own calibre settings folder, so your calibre settings do not change. It needs Tesseract 5.5 in PATH.

The unit tests in `tests/test_model_html.py` check the rules of the book model. They make small book models in the code, so they need no PDF, no calibre and no Tesseract. Add a test for each new rule of `model_html`. The unit tests in `tests/test_layer_model.py` check the lines that `layer_model` reads from the pdftohtml XML of a text layer.

The maintainers also convert each change with private books that we cannot share, and with books that we never use to tune a rule. We give only the totals of these tests. Thus we can reject a change that passes the e2e test.

Before you push, run the same checks as the CI:

```
python3 -m compileall -q .
pip install ruff==0.17.6 pillow && ruff check --select E9,F --target-version py310 .
python3 -m unittest discover -s tests
python3 build.py
python3 tools/ste100_check.py --diff origin/main
```

### Commits

- Write the subject line in the imperative mood, with 72 characters or fewer: "Keep the illustrations of a searchable PDF".
- In the body, tell why the change is necessary. The diff shows the changes.
- Follow the writing rules above.
- Do not add AI attribution lines, such as a `Co-Authored-By` line for an AI tool or a "Generated with" footer. The person who sends the PR is the author.

### Pull requests

- Use the PR template, and fill in each part.
- Tell how you tested the change: the operating system, the calibre version, the OCR engine and the type of each PDF. Do not attach the PDF files.
- Keep the PR small. One PR has one topic.
- Answer the review comments yourself.

## AI agents and AI tools

You can use AI tools for code and text. These rules apply to the person and to the agent:

- An agent reads this file and `AGENTS.md` before it changes code, opens an issue, opens a PR or writes a comment.
- An agent does not open an issue, a PR or a comment without the approval of its person.
- The person reads, runs and tests the change before the PR. The person answers the review comments.
- Do not post text that nobody read. Do not post long summaries, or lists of claims that nobody checked.
- Give only the results of tests that ran. Do not guess the result of a test.
- An agent never attaches or uploads a book or a PDF from the library or the disk of its person.

## What the CI checks

| Workflow | Check |
|---|---|
| `pr-checks` | Python syntax, ruff errors, the plugin zip |
| `pr-checks` | No PDF, scan, book or large file in the PR |
| `pr-checks` | The writing rules on the PR description, the commit messages and the added lines |
| `pr-checks` | No AI attribution lines in the commit messages |
| `e2e` | Conversions of PDF files made from public domain texts, compared with the texts |
| `e2e` (weekly, and each new pdf_oxide version) | A PDFOxide smoke test: the book has the text. A new pdf_oxide version must pass it. On the weekly run, a failure gives only a warning |
| `check-deps` | The pinned wheels and OCR models |
| `issue-check` | A comment on each new issue with the findings of the writing rules, the uploaded files and a list of similar issues |

## License

The plugin uses the GPL-3.0 license, as calibre does. When you send a contribution, you agree that it uses the same license.
