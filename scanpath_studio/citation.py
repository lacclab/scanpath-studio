"""How to cite Scanpath Studio: the BibTeX and APA entries.

One builder for every place the citation is shown — ❓ Help → About & citation in the app
and the docs site's *Cite* section (``scripts/docs_support.py``) — so the two
print the same entry. It reads ``constants.CITATION`` / ``CITATION_AUTHORS`` and
the package's ``__release__``, which ``tests/test_citation.py`` keeps equal to
``CITATION.cff`` (the file behind GitHub's *Cite this repository* and the Zenodo
record); the installed package has no ``CITATION.cff`` to read.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from scanpath_studio.constants import CITATION, CITATION_AUTHORS

#: Combining mark → the BibTeX accent command that spells it, so the entry
#: compiles under classic BibTeX as well as biber.
_BIBTEX_ACCENTS = {
    "̀": "`",  # grave
    "́": "'",  # acute
    "̂": "^",  # circumflex
    "̃": "~",  # tilde
    "̈": '"',  # diaeresis
    "̊": "r",  # ring
    "̌": "v",  # caron
    "̧": "c",  # cedilla
}


def bibtex_text(text: str) -> str:
    """``Jäger`` → ``J{\\"a}ger``: every accented letter as an escaped group."""
    out: list[str] = []
    for char in unicodedata.normalize("NFD", text):
        accent = _BIBTEX_ACCENTS.get(char)
        if accent and out:
            base = out.pop()
            sep = " " if accent.isalpha() else ""
            out.append(f"{{\\{accent}{sep}{base}}}")
        else:
            out.append(char)
    return unicodedata.normalize("NFC", "".join(out))


def _initials(given: str) -> str:
    """``Deborah N.`` → ``D. N.``; ``Jean-Paul`` → ``J.-P.`` (APA 7)."""
    parts = []
    for name in given.split():
        if name.endswith(".") and len(name) <= 3:
            parts.append(name)
        else:
            parts.append("-".join(f"{piece[0]}." for piece in name.split("-")))
    return " ".join(parts)


def package_release() -> str:
    from scanpath_studio import __release__

    return __release__


def software_bibtex() -> str:
    """The software's BibTeX entry, citing the Zenodo concept DOI."""
    year = CITATION["year"]
    doi = CITATION["doi"]
    # One author per line, so the entry fits a code block without scrolling.
    authors = " and\n             ".join(
        f"{bibtex_text(family)}, {bibtex_text(given)}"
        for given, family in CITATION_AUTHORS
    )
    return "\n".join(
        [
            f"@software{{Shubi_Scanpath_Studio_{year},",
            f"  author  = {{{authors}}},",
            f"  title   = {{{{{CITATION['title']}}}}},",
            f"  year    = {{{year}}},",
            f"  version = {{{package_release()}}},",
            f"  doi     = {{{doi}}},",
            f"  url     = {{https://doi.org/{doi}}},",
            f"  license = {{{CITATION['license']}}},",
            "}",
        ]
    )


def software_apa() -> str:
    """The software's APA 7 reference, in Markdown (the title in italics)."""
    return (
        f"{_apa_names(CITATION_AUTHORS)} ({CITATION['year']}). *{CITATION['title']}* "
        f"(Version {package_release()}) [Computer software]. "
        f"https://doi.org/{CITATION['doi']}"
    )


def _apa_names(authors: Sequence[tuple[str, str]]) -> str:
    names = [f"{family}, {_initials(given)}" for given, family in authors]
    if len(names) == 1:
        return names[0]
    # APA 7 names up to 20 authors; past that, the first 19, an ellipsis and
    # the last.
    if len(names) > 20:
        return ", ".join(names[:19]) + f", . . . {names[-1]}"
    return ", ".join(names[:-1]) + f", & {names[-1]}"


def _short_authors(authors: Sequence[tuple[str, str]], year: object) -> str:
    """``Shubi et al., 2026`` — the in-text form a figure credit carries."""
    family = authors[0][1]
    if len(authors) == 2:
        family = f"{family} & {authors[1][1]}"
    elif len(authors) > 2:
        family = f"{family} et al."
    return f"{family}, {year}"


def _plain(markdown: str) -> str:
    """The APA reference without its Markdown italics, for plain-text files."""
    return markdown.replace("*", "")


def software_ris() -> str:
    """The software as an RIS record, which Zotero, Mendeley and EndNote import."""
    lines = ["TY  - COMP"]
    lines += [f"AU  - {family}, {given}" for given, family in CITATION_AUTHORS]
    lines += [
        f"TI  - {CITATION['title']}",
        f"PY  - {CITATION['year']}",
        f"ET  - {package_release()}",
        f"DO  - {CITATION['doi']}",
        f"UR  - https://doi.org/{CITATION['doi']}",
        "ER  - ",
    ]
    return "\n".join(lines)


def software_csl_json() -> str:
    """The software as CSL-JSON, the format citation managers exchange."""
    import json

    record = {
        "id": f"Shubi_Scanpath_Studio_{CITATION['year']}",
        "type": "software",
        "title": CITATION["title"],
        "author": [
            {"family": family, "given": given} for given, family in CITATION_AUTHORS
        ],
        "issued": {"date-parts": [[CITATION["year"]]]},
        "version": package_release(),
        "DOI": CITATION["doi"],
        "URL": f"https://doi.org/{CITATION['doi']}",
    }
    return json.dumps([record], indent=2, ensure_ascii=False)


def software_credit() -> str:
    """A one-sentence figure credit, ready to paste into a caption."""
    return (
        f"Made with {CITATION['title']} {package_release()} "
        f"({_short_authors(CITATION_AUTHORS, CITATION['year'])}; "
        f"https://doi.org/{CITATION['doi']})."
    )


#: The short credit drawn on a figure when its credit line is on.
CREDIT_LINE = f"Made with {CITATION['title']}"


# --- Built-in corpora ---------------------------------------------------------


@dataclass(frozen=True)
class CorpusCitation:
    """How to cite a public corpus the app ships or downloads (a journal article)."""

    key: str
    name: str
    authors: tuple[tuple[str, str], ...]
    title: str
    year: int
    journal: str
    volume: int
    number: int
    pages: str
    doi: str

    @property
    def page_range(self) -> str:
        """The pages as printed outside BibTeX, with an en dash."""
        return self.pages.replace("--", "\u2013")

    def bibtex(self) -> str:
        authors = " and\n             ".join(
            f"{bibtex_text(family)}, {bibtex_text(given)}"
            for given, family in self.authors
        )
        # Braces keep the proper nouns' capitals under a sentence-case style.
        title = self.title
        for word in (self.name.split()[0], "English", "German"):
            title = title.replace(word, f"{{{word}}}")
        return "\n".join(
            [
                f"@article{{{self.key},",
                f"  author  = {{{authors}}},",
                f"  title   = {{{title}}},",
                f"  journal = {{{self.journal}}},",
                f"  year    = {{{self.year}}},",
                f"  volume  = {{{self.volume}}},",
                f"  number  = {{{self.number}}},",
                f"  pages   = {{{self.pages}}},",
                f"  doi     = {{{self.doi}}},",
                "}",
            ]
        )

    def apa(self) -> str:
        """APA 7, in Markdown (journal and volume in italics)."""
        return (
            f"{_apa_names(self.authors)} ({self.year}). {self.title}. "
            f"*{self.journal}*, *{self.volume}*({self.number}), {self.page_range}. "
            f"https://doi.org/{self.doi}"
        )

    def ris(self) -> str:
        lines = ["TY  - JOUR"]
        lines += [f"AU  - {family}, {given}" for given, family in self.authors]
        lines += [
            f"TI  - {self.title}",
            f"JO  - {self.journal}",
            f"PY  - {self.year}",
            f"VL  - {self.volume}",
            f"IS  - {self.number}",
            f"SP  - {self.page_range}",
            f"DO  - {self.doi}",
            "ER  - ",
        ]
        return "\n".join(lines)

    def csl(self) -> dict[str, Any]:
        return {
            "id": self.key,
            "type": "article-journal",
            "title": self.title,
            "author": [
                {"family": family, "given": given} for given, family in self.authors
            ],
            "issued": {"date-parts": [[self.year]]},
            "container-title": self.journal,
            "volume": str(self.volume),
            "issue": str(self.number),
            "page": self.page_range,
            "DOI": self.doi,
        }

    def credit(self) -> str:
        return f"Data: {self.name} ({_short_authors(self.authors, self.year)})."


#: Every corpus the app can load by name, keyed by ``corpus_for`` below.
CORPORA = {
    "onestop": CorpusCitation(
        key="berzak2025onestop",
        name="OneStop Eye Movements",
        authors=(
            ("Yevgeni", "Berzak"),
            ("Jonathan", "Malmaud"),
            ("Omer", "Shubi"),
            ("Yoav", "Meiri"),
            ("Ella", "Lion"),
            ("Roger P.", "Levy"),
        ),
        title=(
            "OneStop: A 360-participant English eye-tracking dataset with "
            "different reading regimes"
        ),
        year=2025,
        journal="Scientific Data",
        volume=12,
        number=1,
        pages="1995",
        doi="10.1038/s41597-025-06272-2",
    ),
    "potec": CorpusCitation(
        key="jakobi2025potec",
        name="PoTeC",
        authors=(
            ("Deborah N.", "Jakobi"),
            ("Thomas", "Kern"),
            ("David R.", "Reich"),
            ("Patrick", "Haller"),
            ("Lena A.", "Jäger"),
        ),
        title="PoTeC: A German naturalistic eye-tracking-while-reading corpus",
        year=2025,
        journal="Behavior Research Methods",
        volume=57,
        number=8,
        pages="211",
        doi="10.3758/s13428-024-02536-8",
    ),
    # MECO: each reader group and wave has its own paper.
    "meco_l1_wave1": CorpusCitation(
        key="siegelman2022meco",
        name="MECO",
        authors=(
            ("Noam", "Siegelman"),
            ("Sascha", "Schroeder"),
            ("Cengiz", "Acartürk"),
            ("Hee-Don", "Ahn"),
            ("Svetlana", "Alexeeva"),
            ("Simona", "Amenta"),
            ("Raymond", "Bertram"),
            ("Rolando", "Bonandrini"),
            ("Marc", "Brysbaert"),
            ("Daria", "Chernova"),
            ("Sara Maria", "Da Fonseca"),
            ("Nicolas", "Dirix"),
            ("Wouter", "Duyck"),
            ("Argyro", "Fella"),
            ("Ram", "Frost"),
            ("Carolina A.", "Gattei"),
            ("Areti", "Kalaitzi"),
            ("Nayoung", "Kwon"),
            ("Kaidi", "Lõo"),
            ("Marco", "Marelli"),
            ("Timothy C.", "Papadopoulos"),
            ("Athanassios", "Protopapas"),
            ("Satu", "Savo"),
            ("Diego E.", "Shalom"),
            ("Natalia", "Slioussar"),
            ("Roni", "Stein"),
            ("Longjiao", "Sui"),
            ("Analí", "Taboh"),
            ("Veronica", "Tønnesen"),
            ("Kerem Alp", "Usal"),
            ("Victor", "Kuperman"),
        ),
        title=(
            "Expanding horizons of cross-linguistic research on reading: The "
            "Multilingual Eye-movement Corpus (MECO)"
        ),
        year=2022,
        journal="Behavior Research Methods",
        volume=54,
        number=6,
        pages="2843--2863",
        doi="10.3758/s13428-021-01772-6",
    ),
    "meco_l1_wave2": CorpusCitation(
        key="siegelman2025meco",
        name="MECO",
        authors=(
            ("Noam", "Siegelman"),
            ("Sascha", "Schroeder"),
            ("Yaqian Borogjoon", "Bao"),
            ("Cengiz", "Acartürk"),
            ("Niket", "Agrawal"),
            ("Lena S.", "Bolliger"),
            ("Jan", "Brasser"),
            ("César", "Campos-Rojas"),
            ("Denis", "Drieghe"),
            ("Dušica", "Filipović Đurđević"),
            ("Sofya", "Goldina"),
            ("Romualdo", "Ibáñez Orellana"),
            ("Lena A.", "Jäger"),
            ("Ómar I.", "Jóhannesson"),
            ("Anurag", "Khare"),
            ("Nik", "Kharlamov"),
            ("Hanne B. S.", "Knudsen"),
            ("Árni", "Kristjánsson"),
            ("Charlotte E.", "Lee"),
            ("Jun Ren", "Lee"),
            ("Marina P. T.", "Leite"),
            ("Simona", "Mancini"),
            ("Nataša", "Mihajlović"),
            ("Ksenija", "Mišić"),
            ("Miloslava", "Orekhova"),
            ("Olga", "Parshina"),
            ("Milica", "Popović Stijačić"),
            ("Athanassios", "Protopapas"),
            ("David R.", "Reich"),
            ("Anurag", "Rimzhim"),
            ("Rui", "Rothe-Neves"),
            ("Thais M. M.", "Sá"),
            ("Andrea", "Santana-Covarrubias"),
            ("Irina", "Sekerina"),
            ("Heida M.", "Sigurdardottir"),
            ("Anna", "Smirnova"),
            ("Priyanka", "Srivastava"),
            ("Elisangela N.", "Teixeira"),
            ("Ivana", "Ugrinic"),
            ("Kerem Alp", "Usal"),
            ("Karolina", "Vakulya"),
            ("Ark", "Verma"),
            ("João M. M.", "Vieira"),
            ("Denise H.", "Wu"),
            ("Jin", "Xue"),
            ("Sunčica", "Zdravković"),
            ("Junjing", "Zhuo"),
            ("Laoura", "Ziaka"),
            ("Victor", "Kuperman"),
        ),
        title=(
            "Wave 2 of the Multilingual Eye-Movement Corpus (MECO): New text "
            "reading data across languages"
        ),
        year=2025,
        journal="Scientific Data",
        volume=12,
        number=1,
        pages="1183",
        doi="10.1038/s41597-025-05453-3",
    ),
    "meco_l2_wave1": CorpusCitation(
        key="kuperman2023meco",
        name="MECO",
        authors=(
            ("Victor", "Kuperman"),
            ("Noam", "Siegelman"),
            ("Sascha", "Schroeder"),
            ("Cengiz", "Acartürk"),
            ("Svetlana", "Alexeeva"),
            ("Simona", "Amenta"),
            ("Raymond", "Bertram"),
            ("Rolando", "Bonandrini"),
            ("Marc", "Brysbaert"),
            ("Daria", "Chernova"),
            ("Sara Maria", "Da Fonseca"),
            ("Nicolas", "Dirix"),
            ("Wouter", "Duyck"),
            ("Argyro", "Fella"),
            ("Ram", "Frost"),
            ("Carolina A.", "Gattei"),
            ("Areti", "Kalaitzi"),
            ("Kaidi", "Lõo"),
            ("Marco", "Marelli"),
            ("Kelly", "Nisbet"),
            ("Timothy C.", "Papadopoulos"),
            ("Athanassios", "Protopapas"),
            ("Satu", "Savo"),
            ("Diego E.", "Shalom"),
            ("Natalia", "Slioussar"),
            ("Roni", "Stein"),
            ("Longjiao", "Sui"),
            ("Analí", "Taboh"),
            ("Veronica", "Tønnesen"),
            ("Kerem Alp", "Usal"),
        ),
        title=(
            "Text reading in English as a second language: Evidence from the "
            "Multilingual Eye-Movements Corpus"
        ),
        year=2023,
        journal="Studies in Second Language Acquisition",
        volume=45,
        number=1,
        pages="3--37",
        doi="10.1017/S0272263121000954",
    ),
    "meco_l2_wave2": CorpusCitation(
        key="kuperman2025meco",
        name="MECO",
        authors=(
            ("Victor", "Kuperman"),
            ("Sascha", "Schroeder"),
            ("Cengiz", "Acartürk"),
            ("Niket", "Agrawal"),
            ("Dominick M.", "Alexandre"),
            ("Lena S.", "Bolliger"),
            ("Jan", "Brasser"),
            ("César", "Campos-Rojas"),
            ("Denis", "Drieghe"),
            ("Dušica", "Filipović Đurđević"),
            ("Luiz Vinicius", "Gadelha de Freitas"),
            ("Sofya", "Goldina"),
            ("Romualdo", "Ibáñez Orellana"),
            ("Lena A.", "Jäger"),
            ("Ómar I.", "Jóhannesson"),
            ("Anurag", "Khare"),
            ("Nik", "Kharlamov"),
            ("Hanne B. S.", "Knudsen"),
            ("Árni", "Kristjánsson"),
            ("Charlotte E.", "Lee"),
            ("Jun Ren", "Lee"),
            ("Marina P. T.", "Leite"),
            ("Simona", "Mancini"),
            ("Nataša", "Mihajlović"),
            ("Ksenija", "Mišić"),
            ("Miloslava", "Orekhova"),
            ("Olga", "Parshina"),
            ("Milica", "Popović Stijačić"),
            ("Athanassios", "Protopapas"),
            ("David R.", "Reich"),
            ("Anurag", "Rimzhim"),
            ("Rui", "Rothe-Neves"),
            ("Thais M. M.", "Sá"),
            ("Andrea", "Santana Covarrubias"),
            ("Irina", "Sekerina"),
            ("Heida M.", "Sigurdardottir"),
            ("Anna", "Smirnova"),
            ("Priyanka", "Srivastava"),
            ("Elisangela N.", "Teixeira"),
            ("Ivana", "Ugrinic"),
            ("Kerem Alp", "Usal"),
            ("Karolina", "Vakulya"),
            ("João M. M.", "Vieira"),
            ("Ark", "Verma"),
            ("Denise H.", "Wu"),
            ("Jin", "Xue"),
            ("Sunčica", "Zdravković"),
            ("Junjing", "Zhuo"),
            ("Laoura", "Ziaka"),
            ("Noam", "Siegelman"),
        ),
        title=(
            "New data on text reading in English as a second language: The Wave 2 "
            "expansion of the Multilingual Eye-Movement Corpus (MECO)"
        ),
        year=2025,
        journal="Studies in Second Language Acquisition",
        volume=47,
        number=2,
        pages="677--695",
        doi="10.1017/S0272263125000105",
    ),
}


def corpus_for(source: str | None) -> str | None:
    """The `CORPORA` key of the public corpus a data source is, else ``None``.

    ``source`` is the dataset picker's token (``data_source_choice``), matched
    exactly: the sample data and every OneStop dataset are OneStop's, PoTeC is
    PoTeC's, and each MECO dataset is its own release's paper. A dataset the user added is their own, so it has none, even one
    named as a built-in source is shown. A name read from a file goes through
    `constants.builtin_token` first.
    """
    from .constants import (
        DEMO_CHOICE,
        ONESTOP_CHOICE,
        ONESTOP_REGIME_CHOICES,
        POTEC_CHOICE,
        meco_release_for_choice,
    )

    if source in (DEMO_CHOICE, ONESTOP_CHOICE, *ONESTOP_REGIME_CHOICES.values()):
        return "onestop"
    if source == POTEC_CHOICE:
        return "potec"
    if release := meco_release_for_choice(source):
        return f"meco_{release}"
    return None


#: The ``format`` values ``cite`` takes, in the order the app offers them.
FORMATS = ("bibtex", "apa", "ris", "csl-json", "credit")


def cite(format: str = "bibtex", corpus: str | None = None) -> str:
    """The software's citation in ``format``, followed by ``corpus``'s.

    ``format`` is one of `FORMATS`; ``corpus`` a key of `CORPORA` (``onestop``,
    ``potec``, ``meco_l1_wave1`` …) or ``None``. APA comes as plain text here, without the Markdown
    italics the app draws.
    """
    if format not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}; got {format!r}")
    data = None
    if corpus is not None:
        if corpus not in CORPORA:
            raise ValueError(
                f"corpus must be one of {', '.join(CORPORA)}; got {corpus!r}"
            )
        data = CORPORA[corpus]
    if format == "csl-json":
        import json

        records = json.loads(software_csl_json())
        if data is not None:
            records.append(data.csl())
        return json.dumps(records, indent=2, ensure_ascii=False)
    software = {
        "bibtex": software_bibtex,
        "apa": lambda: _plain(software_apa()),
        "ris": software_ris,
        "credit": software_credit,
    }[format]()
    if data is None:
        return software
    other = {
        "bibtex": data.bibtex,
        "apa": lambda: _plain(data.apa()),
        "ris": data.ris,
        "credit": data.credit,
    }[format]()
    return f"{software} {other}" if format == "credit" else f"{software}\n\n{other}"


def file_metadata() -> dict[str, str]:
    """The text every exported file carries about where it came from.

    ``Software`` names the tool and its release, ``Source`` the DOI to cite it
    by, and ``Comment`` the full reference — so a figure found later on its own
    still says how to cite it (``exiftool``, an image viewer's *Info*, a PDF's
    *Document properties*).
    """
    return {
        "Software": f"{CITATION['title']} {package_release()}",
        "Source": f"https://doi.org/{CITATION['doi']}",
        "Comment": f"Made with {CITATION['title']}. Please cite: "
        f"{_plain(software_apa())}",
    }
