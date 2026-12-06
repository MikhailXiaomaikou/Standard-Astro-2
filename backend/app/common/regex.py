"""Shared regular expressions for provenance and citation handling."""

from __future__ import annotations

import re

BIBCODE_RE = re.compile(r"\b(\d{4}[A-Za-z][A-Za-z&.]+\.+[A-Za-z0-9&.]+)")
# Group 1 is the identifier.  Besides the "arXiv:ID" prefix this recognises
# the forms a reply uses to cite the same paper without it: an arxiv.org URL
# and "arXiv 2404.03002" / "arXiv ID 2404.03002" (audit A7).
ARXIV_ID_RE = re.compile(
    r"\b(?:arXiv\s*:\s*"
    r"|arxiv\.org/(?:abs|pdf|html|ps|format|e-print)/"
    r"|arXiv\s+(?:(?:ID|e-?print|preprint|number|no\.?)\s+)?(?=\d{4}\.\d{4,5}))"
    r"([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z-]+/[0-9]{7}(?:v\d+)?)\b",
    re.I,
)
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b", re.I)

# Latin-1 and Latin Extended-A letters, so surnames such as "Hernández",
# "Böhringer" or "Łokas" are recognised like ASCII ones.
_NAME_UPPER = (
    "A-ZÀ-ÖØ-Þ"
    "ĀĂĄĆĈĊČĎĐĒĔĖĘĚĜĞĠĢĤĦĨĪĬĮİĴĶĹĻĽĿŁŃŅŇŊŌŎŐŒŔŖŘŚŜŞŠŢŤŦŨŪŬŮŰŲŴŶŸŹŻŽ"
)
_NAME_LETTER = "A-Za-zÀ-ÖØ-öø-ÿĀ-ſ"
_CITATION_YEAR = r"(?:1[5-9]|20|21)\d{2}"
# Group 1 is the (first) author surname, group 2 the four-digit year.
# Recognised shapes: "Riess 2022", "Riess (2022)", "Riess et al. 2022",
# "(Riess et al., 2022)", "(Riess, 2022)", "Riess, A. G., et al. 2022", year
# suffixes "2022a", and compound surnames "Abdul-Karim" / "O'Brien".  A comma
# after a bare surname counts only inside a bracketed citation, so
# "in March, 2022 the ..." and ordinary clauses are not read as citations.
AUTHOR_YEAR_RE = re.compile(
    # Any letter, in any script, glues the candidate to a longer word:
    # "ΛCDM (1998)" is a model name, not a paper by "CDM".
    r"(?<!\w)"
    rf"((?:[{_NAME_UPPER}]['’])?[{_NAME_UPPER}][{_NAME_LETTER}]+(?:['’\-][{_NAME_UPPER}][{_NAME_LETTER}]+)*)"
    rf"(?:(?:,?[ \t]*(?:[{_NAME_UPPER}]\.[ \t]?){{1,4}},?)?\s+et\s+al\.?,?"
    rf"|,(?=\s*[\(\[]?{_CITATION_YEAR}[a-h]?\s*[\)\];]))?"
    rf"\s*[\(\[]?({_CITATION_YEAR})[a-h]?[\)\]]?(?=\W|$)"
)
IVOID_RE = re.compile(r"ivo://[\w./+-]+")
