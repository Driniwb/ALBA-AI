"""Conservative article/paragraph/letter splitting for a 7-column Word ToC.

Article heading and title belong to the FIRST substantive unit, not to a
separate introductory row. No source character may be silently omitted.
"""
from __future__ import annotations

import re
from toc_builder import Provision, split_provisions, TRANSITIONAL_HEADING

# Standalone paragraph/letter numbering at the start of a line. Never match
# decimals or technical references such as 1.8.7.
PARAGRAPH = re.compile(
    r"^\s*(?:(\d{1,3}(?:/\d{1,3})?)\.(?!\d)|\((\d{1,3}(?:/\d{1,3})?)\))(?=\s|$)"
)
# A dash list has no official point number. Bracketed ordinals identify
# its source order for the ToC, without pretending they appear in the act.
DASH_ITEM = re.compile(r"^[ \t]*[-—–•][ \t]+\S")
LETTER = re.compile(r"^\s*\(([a-z])\)(?=\s|$)", re.IGNORECASE)
_AL_LETTERS = tuple("a b c ç d dh e ë f g gj h i j k l ll m n nj o p q r rr s sh t th u v x xh y z zh".split())
_AL_TOKEN = "|".join(sorted(_AL_LETTERS,key=len,reverse=True))
_AL_LETTER = re.compile(r"^\s*(?:\((" + _AL_TOKEN + r")\)|(" + _AL_TOKEN + r")\))(?=\s|$)",re.I)
def _letter_order(letter, albanian):
    return _AL_LETTERS.index(letter) if albanian and letter in _AL_LETTERS else ord(letter) if len(letter)==1 else -1
ROMAN = re.compile(
    r"^\s*\((x|ix|iv|v?i{1,3}|v)\)(?=\s|$)", re.IGNORECASE
)
_WRAPPED_POINT_REFERENCE = re.compile(
    r"(?i)\b(?:point|points|paragraph|paragraphs)\s*$"
)
# Official Journal citation footnotes often start with '(1) OJ L ...'.
# They are NOT legislative paragraphs even when they look numbered.
_OJ_CITATION_FOOTNOTE = re.compile(
    r"^\s*\(\s*\d{1,3}\s*\)\s+OJ\s+[LC]\b", re.IGNORECASE
)

ARTICLE_NUM = re.compile(r"^(?:Article|Neni)\s+(\d+[a-z]?(?:/\d+[a-z]?)?)\b", re.I)
ANNEX_NUM = re.compile(r"^(?:ANNEX|ANEKSI|ANEKS|SHTOJCA)\s+([IVXLCDM]+|\d+)\b", re.I)
MAX_SELECTED_ARTICLES = 120


def split_toc_units(text: str, *, max_units: int = 750) -> list[Provision]:
    """Split by legal unit, merging article title into the next paragraph.

    For an unnumbered article keep the complete article as one row. For
    numbered articles place 'Article X', its heading and point 1 in the SAME
    row (reference X.1); subsequent paragraphs and letters become new rows.
    """
    articles = split_provisions(text)
    result: list[Provision] = []
    for article in articles:
        match = ARTICLE_NUM.match(article.reference)
        annex = ANNEX_NUM.match(article.reference)
        transitional=TRANSITIONAL_HEADING.fullmatch(article.reference)
        if not match and not annex and not transitional:
            result.append(article)
            continue

        base = match.group(1) if match else article.reference
        albanian=bool(transitional) or bool(re.match(r"(?i)^(?:Neni|ANEKSI|ANEKS|SHTOJCA)\s",article.reference))
        lines = article.text.split("\n")
        markers: list[tuple[int, str]] = []
        active_paragraph: str | None = None
        active_letter: str | None = None
        active_roman: str | None = None
        bullet_count: dict[str, int] = {}
        dash_lines = [i for i,line in enumerate(lines) if DASH_ITEM.match(line)]
        for i, line in enumerate(lines[1:], 1):
            if _OJ_CITATION_FOOTNOTE.match(line):
                # Bibliographic citations are not legal paragraph labels.
                continue
            pm = PARAGRAPH.match(line)
            lm = (_AL_LETTER if albanian else LETTER).match(line)
            letter_token = next((g.lower() for g in lm.groups() if g),None) if lm else None
            rm = ROMAN.match(line)
            prefix = f"{base}.{active_paragraph}" if active_paragraph else base
            if pm:
                num = pm.group(1) or pm.group(2)
                active_paragraph = num
                active_letter = None
                active_roman = None
                ref = f"{base}.{num}"
            elif lm or rm:
                token = (
                    rm.group(1).lower() if rm is not None
                    else letter_token
                )
                next_letter = (
                    active_letter is not None
                    and _letter_order(token,albanian) == _letter_order(active_letter,albanian) + 1
                )
                # Parenthesised (i), (ii), ... are nested Roman points,
                # except (i) immediately after a top-level (h), which is
                # alphabetically the next top-level letter. This also keeps
                # Article 4(1)(i) and (ii) at the same hierarchical level.
                roman_point = bool(
                    rm is not None and (
                        len(token) > 1
                        or active_roman is not None
                        or (active_letter is not None and not next_letter)
                        or (active_letter is None and active_paragraph is not None)
                    )
                )
                if roman_point:
                    ref = (
                        f"{prefix}.{active_letter}.{token}"
                        if active_letter else f"{prefix}.{token}"
                    )
                    active_roman = token
                elif lm:
                    letter = letter_token
                    if active_letter is not None and _letter_order(letter,albanian) <= _letter_order(active_letter,albanian):
                        # EUR-Lex PDFs may wrap "referred to in point (a)"
                        # over a line break. A repeated/regressing marker
                        # after 'point' is part of that sentence, not a new
                        # legal subpoint. Preserve the complete source line.
                        if i > 0 and _WRAPPED_POINT_REFERENCE.search(
                            lines[i - 1].strip()
                        ):
                            continue
                        raise ValueError(
                            "Ambiguous repeated letter point; inspect source."
                        )
                    active_letter = letter
                    active_roman = None
                    ref = f"{prefix}.{letter}"
                else:
                    continue
            elif (len(dash_lines)>=2 and DASH_ITEM.match(line)
                  and active_letter is None and active_roman is None):
                # Accept standalone dash-led items in a list, not a dash
                # appearing mid-sentence. The ordinal is editorial only.
                parent=prefix + ("."+active_letter if active_letter else "")
                if active_roman:
                    parent+="."+active_roman
                bullet_count[parent]=bullet_count.get(parent,0)+1
                ref=f"{parent}.[{bullet_count[parent]}]"
            else:
                continue
            markers.append((i, ref))

        if not markers:
            # No separate 'Neni X (hyrja)' row.
            result.append(Provision(f"Neni {base}" if match else base, article.text))
            continue

        for i, (start, ref) in enumerate(markers):
            # Keep heading + title and all text before point 1 in point 1.
            from_line = 0 if i == 0 else start
            to_line = markers[i + 1][0] if i + 1 < len(markers) else len(lines)
            part = "\n".join(lines[from_line:to_line])
            if part:
                result.append(Provision(ref, part))

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    reconstruction = "\n".join(unit.text for unit in result)
    if reconstruction != normalized:
        raise AssertionError("Segmentation did not preserve every source character.")
    if len(result) > max_units:
        raise ValueError(f"Too many legal units (more than {max_units}); split the document.")
    return result


def first_n_articles(text: str, count: int = 3) -> list[Provision]:
    """Select up to N articles; heading/title stay in their first row."""
    if not 1 <= count <= MAX_SELECTED_ARTICLES:
        raise ValueError(f"Choose between 1 and {MAX_SELECTED_ARTICLES} articles.")
    all_units = split_toc_units(text)
    output: list[Provision] = []
    for unit in all_units:
        match = re.match(
            r"^(?:Neni\s+)?(\d+[a-z]?)(?:\.|$|\s*\()", unit.reference, re.I
        )
        if match:
            article_num = re.match(r"\d+", match.group(1))
            if article_num and 1 <= int(article_num.group(0)) <= count:
                output.append(unit)
    if not output:
        raise ValueError("Nenet e kërkuara nuk u identifikuan nga dokumenti.")
    return output
