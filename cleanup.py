"""Post-process pdf_oxide extraction into clean HTML with proper paragraphs.

Builds HTML directly from extract_spans() data — groups lines into paragraphs
using indentation and vertical gaps, removes page numbers, joins hyphenated words.
"""

import html as html_mod
import re
from collections import Counter


def extract_lines(doc, page_idx):
    """Extract spans from a page and group them into lines by Y position."""
    spans = doc.extract_spans(page_idx)
    if not spans:
        return []

    # Group spans by Y coordinate (tolerance 1pt)
    y_groups = {}
    for s in spans:
        y = round(s.bbox[1], 0)
        matched = False
        for gy in y_groups:
            if abs(gy - y) < 1.5:
                y_groups[gy].append(s)
                matched = True
                break
        if not matched:
            y_groups[y] = [s]

    lines = []
    for y in sorted(y_groups.keys(), reverse=True):  # top to bottom
        group = sorted(y_groups[y], key=lambda s: s.bbox[0])
        x0 = group[0].bbox[0]
        font_size = group[0].font_size

        # Build line with formatting
        parts = []
        for s in group:
            parts.append({
                'text': s.text,
                'bold': s.is_bold,
                'italic': s.is_italic,
                'font_size': s.font_size,
            })

        lines.append({
            'y': y,
            'x0': x0,
            'font_size': font_size,
            'parts': parts,
            'is_bold': all(p['bold'] for p in parts),
            'is_italic': all(p['italic'] for p in parts),
        })

    return lines


def is_page_number(line, page_idx, total_pages):
    """Detect if a line is a page number."""
    text = ''.join(p['text'] for p in line['parts']).strip()
    if not text:
        return True
    # Page numbers may have spaces between digits (e.g. "1 6" = 16, "2 0 0" = 200)
    collapsed = text.replace(' ', '')
    if re.match(r'^\d{1,4}$', collapsed):
        num = int(collapsed)
        if num <= total_pages + 10:
            return True
    return False


def is_paragraph_start(line, prev_line, left_margin, indent_threshold):
    """Determine if this line starts a new paragraph."""
    # First line of page/section
    if prev_line is None:
        return True

    # Indented line (text-indent) = new paragraph
    if line['x0'] > left_margin + indent_threshold:
        return True

    # Large vertical gap between lines = new paragraph
    if prev_line is not None:
        gap = prev_line['y'] - line['y']
        expected_gap = line['font_size'] * 1.6  # normal line spacing
        if gap > expected_gap * 1.5:
            return True

    # Previous line ended a sentence and was short (didn't fill the line)
    if prev_line is not None:
        prev_text = ''.join(p['text'] for p in prev_line['parts']).rstrip()
        if prev_text and prev_text[-1] in '.!?»"' and len(prev_text) < 50:
            return True

    return False


def join_hyphenated(text):
    """Join words split by soft-hyphen at line boundaries."""
    # Soft-hyphen + space/newline continuation
    text = re.sub(r'\xad\s*', '', text)
    # Regular hyphen at end of line before continuation (only when clearly split)
    text = re.sub(r'­\s*', '', text)
    return text


def _style_key(part):
    """Return a formatting key for a span part."""
    return (part['bold'], part['italic'])


def lines_to_formatted_text(parts):
    """Convert span parts to HTML with bold/italic markup.

    Merges consecutive spans that share the same formatting to avoid
    fragmented tags like <em>a </em><em>b</em>.
    """
    # Merge consecutive parts with the same style
    merged = []
    for p in parts:
        if merged and _style_key(merged[-1]) == _style_key(p):
            merged[-1] = {**merged[-1], 'text': merged[-1]['text'] + p['text']}
        else:
            merged.append(dict(p))

    result = []
    for p in merged:
        text = html_mod.escape(p['text'])
        if p['bold'] and p['italic']:
            text = f'<strong><em>{text}</em></strong>'
        elif p['bold']:
            text = f'<strong>{text}</strong>'
        elif p['italic']:
            text = f'<em>{text}</em>'
        result.append(text)
    return ''.join(result)


def detect_left_margin(all_lines):
    """Detect the most common left margin (x0) across all lines."""
    x_values = [l['x0'] for l in all_lines if l['parts']]
    if not x_values:
        return 32.0
    # Most common x0 rounded to integer
    counts = Counter(round(x) for x in x_values)
    return float(counts.most_common(1)[0][0])


def process_document(doc, page_indices=None):
    """Process PDF pages and return clean HTML paragraphs."""
    total_pages = doc.page_count()
    if page_indices is None:
        page_indices = range(total_pages)

    # First pass: collect all lines to detect margins
    all_page_lines = []
    for pg in page_indices:
        lines = extract_lines(doc, pg)
        all_page_lines.append(lines)

    all_lines_flat = [l for page_lines in all_page_lines for l in page_lines]
    left_margin = detect_left_margin(all_lines_flat)
    indent_threshold = 8.0  # typical indent ~14pt, threshold ~8pt

    # Detect body font size (most common)
    from collections import Counter
    fs_counts = Counter(round(l['font_size'], 1) for l in all_lines_flat if l['parts'])
    body_font_size = fs_counts.most_common(1)[0][0] if fs_counts else 11.5

    # Second pass: build paragraphs
    paragraphs = []
    current_parts = []
    prev_line = None
    carry_hyphen = False

    for pg_idx, page_lines in enumerate(all_page_lines):
        page_num = page_indices[pg_idx] if hasattr(page_indices, '__getitem__') else pg_idx

        for line in page_lines:
            # Skip page numbers
            if is_page_number(line, page_num, total_pages):
                continue

            # Skip empty lines
            text = ''.join(p['text'] for p in line['parts']).strip()
            if not text:
                continue

            new_para = is_paragraph_start(line, prev_line, left_margin, indent_threshold)

            if new_para and current_parts:
                # Save previous paragraph
                paragraphs.append(current_parts)
                current_parts = []
                carry_hyphen = False

            if carry_hyphen:
                # Previous line ended with soft-hyphen — join directly
                current_parts.extend(line['parts'])
            else:
                if current_parts:
                    # Add space between lines, matching style of surrounding text
                    prev_style = _style_key(current_parts[-1]) if current_parts else (False, False)
                    next_style = _style_key(line['parts'][0]) if line['parts'] else (False, False)
                    space_style = prev_style if prev_style == next_style else (False, False)
                    current_parts.append({
                        'text': ' ', 'bold': space_style[0], 'italic': space_style[1],
                        'font_size': body_font_size,
                    })
                current_parts.extend(line['parts'])

            # Check if line ends with soft-hyphen
            last_text = line['parts'][-1]['text'] if line['parts'] else ''
            carry_hyphen = last_text.endswith('\xad') or last_text.endswith('­')

            prev_line = line

    if current_parts:
        paragraphs.append(current_parts)

    return paragraphs, body_font_size


def _clean_html_text(text):
    """Final HTML text cleanup: hyphens, whitespace, punctuation."""
    # Remove soft-hyphens
    text = text.replace('\xad', '')
    text = text.replace('­', '')
    # Merge adjacent identical tags: </em><em>, </strong><strong>
    text = re.sub(r'</em>(\s*)<em>', r'\1', text)
    text = re.sub(r'</strong>(\s*)<strong>', r'\1', text)
    text = re.sub(r'</em></strong>(\s*)<strong><em>', r'\1', text)
    # Fix space before punctuation (but not before dash)
    text = re.sub(r' ([,\.\!\?;:])', r'\1', text)
    # Collapse multiple spaces
    text = re.sub(r' {2,}', ' ', text)
    # Fix spaces around tags: <em> word</em> → <em>word</em>
    text = re.sub(r'(<em>) ', r' \1', text)
    text = re.sub(r' (</em>)', r'\1 ', text)
    text = re.sub(r'(<strong>) ', r' \1', text)
    text = re.sub(r' (</strong>)', r'\1 ', text)
    # Remove empty tags
    text = re.sub(r'<em>\s*</em>', '', text)
    text = re.sub(r'<strong>\s*</strong>', '', text)
    # Collapse spaces again after tag cleanup
    text = re.sub(r' {2,}', ' ', text)
    return text.strip()


def paragraphs_to_html(paragraphs, body_font_size, title='PDF'):
    """Convert paragraphs to clean HTML."""
    html_parts = []

    for parts in paragraphs:
        # Build formatted text
        formatted = lines_to_formatted_text(parts)
        formatted = _clean_html_text(formatted)

        if not formatted:
            continue

        # Detect headings by font size
        avg_size = sum(p['font_size'] for p in parts) / len(parts)
        all_bold = all(p['bold'] for p in parts if p['text'].strip())

        if avg_size > body_font_size * 1.8 and all_bold:
            html_parts.append(f'<h1>{formatted}</h1>')
        elif avg_size > body_font_size * 1.3 and all_bold:
            html_parts.append(f'<h2>{formatted}</h2>')
        elif avg_size > body_font_size * 1.1 and all_bold:
            html_parts.append(f'<h3>{formatted}</h3>')
        else:
            html_parts.append(f'<p>{formatted}</p>')

    body = '\n'.join(html_parts)
    return (
        f'<html xmlns="http://www.w3.org/1999/xhtml">'
        f'<head><meta charset="utf-8"/><title>{html_mod.escape(title)}</title></head>'
        f'<body>\n{body}\n</body></html>'
    )


