"""Known publishers: where the official template is, and general author rules.

``ctan``: the publisher's own class is on CTAN under a free licence, so it can be
downloaded. ``link``: only the publisher distributes it; the user downloads and
imports it. Rules are general guidance of the publisher; a journal can differ.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rule:
    key: str
    value: object
    text: str
    url: str


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    publisher: str
    cls: str
    url: str  # official page
    ctan: str = ""  # package name on CTAN
    skeleton: str = ""  # starter file shipped with the application
    sample: str = ""  # preferred sample inside the CTAN package
    licence: str = ""
    note: str = ""
    rules: tuple[Rule, ...] = field(default_factory=tuple)


_IEEE = "https://journals.ieeeauthorcenter.ieee.org/"
_ELS = "https://www.elsevier.com/researcher/author/policies-and-guidelines/artwork-and-media-instructions"
IEEE_RULES = (
    Rule("abstract_words", (150, 250), "IEEE asks for an abstract of 150 to 250 words", _IEEE),
    Rule("dpi", 300, "IEEE asks for at least 300 dpi for photographs and 600 dpi for line art", _IEEE),
    Rule("image_formats", ("pdf", "eps", "png", "tif", "tiff", "ps"), "IEEE prefers PDF, EPS, PS, PNG and TIFF graphics", _IEEE),
    Rule("table_caption", "above", "IEEE places table captions above the table", _IEEE),
    Rule("sections", ("abstract", "keywords"), "IEEE papers need an abstract and index terms", _IEEE),
)
ELS_RULES = (
    Rule("highlights", (3, 5, 85), "Many Elsevier journals ask for 3 to 5 highlights of at most 85 characters", "https://www.elsevier.com/researcher/author/tools-and-resources/highlights"),
    Rule("dpi", 300, "Elsevier asks for at least 300 dpi for photographs, 500 dpi for combinations and 1000 dpi for line art", _ELS),
    Rule("image_formats", ("pdf", "eps", "tif", "tiff", "jpg", "jpeg", "png"), "Elsevier accepts EPS, PDF, TIFF and JPEG artwork", _ELS),
    Rule("sections", ("abstract", "keywords"), "Elsevier journals need an abstract and keywords", _ELS),
    Rule("declarations", ("conflict",), "Elsevier asks for a declaration of competing interest", "https://www.elsevier.com/about/policies-and-standards/publishing-ethics"),
    Rule("declarations", ("credit", "data"), "Many Elsevier journals ask for CRediT author contributions and a data availability statement", "https://www.elsevier.com/researcher/author/policies-and-guidelines/credit-author-statement"),
)
SN_RULES = (
    Rule("declarations", ("conflict", "funding", "data"), "Springer Nature journals ask for declarations on funding, competing interests and data availability", "https://www.springernature.com/gp/authors"),
    Rule("dpi", 300, "Springer Nature asks for at least 300 dpi for halftones and 1200 dpi for line art", "https://www.springernature.com/gp/authors"),
)

CATALOG: list[Entry] = [
    Entry("ieee-trans", "IEEE Transactions and Journals", "IEEE", "IEEEtran", "https://template-selector.ieee.org/", "IEEEtran", "ieee-journal", "bare_jrnl.tex", "LPPL 1.3", rules=IEEE_RULES),
    Entry("ieee-conf", "IEEE Conference Proceedings", "IEEE", "IEEEtran", "https://www.ieee.org/conferences/publishing/templates.html", "IEEEtran", "ieee-conf", "bare_conf.tex", "LPPL 1.3", rules=IEEE_RULES[1:]),
    Entry("ieee-access", "IEEE Access", "IEEE", "ieeeaccess", "https://ieeeaccess.ieee.org/authors/preparing-your-article/", note="The ieeeaccess class and its fonts are only distributed by IEEE. Download the ZIP there and import it.", rules=IEEE_RULES),
    Entry("elsarticle-num", "Elsevier journals (elsarticle, numbered)", "Elsevier", "elsarticle", "https://www.elsevier.com/researcher/author/policies-and-guidelines/latex-instructions", "elsarticle", "elsarticle-num", "elsarticle-template-num.tex", "LPPL 1.3", rules=ELS_RULES),
    Entry("elsarticle-harv", "Elsevier journals (elsarticle, author and year)", "Elsevier", "elsarticle", "https://www.elsevier.com/researcher/author/policies-and-guidelines/latex-instructions", "elsarticle", "elsarticle-harv", "elsarticle-template-harv.tex", "LPPL 1.3", rules=ELS_RULES),
    Entry("cas-sc", "Elsevier CAS, single column", "Elsevier", "cas-sc", "https://www.elsevier.com/researcher/author/policies-and-guidelines/latex-instructions", "els-cas-templates", "cas-sc", "cas-sc-template.tex", "LPPL 1.2", rules=ELS_RULES),
    Entry("cas-dc", "Elsevier CAS, double column", "Elsevier", "cas-dc", "https://www.elsevier.com/researcher/author/policies-and-guidelines/latex-instructions", "els-cas-templates", "cas-dc", "cas-dc-template.tex", "LPPL 1.2", rules=ELS_RULES),
    Entry("sn-jnl", "Springer Nature journals", "Springer Nature", "sn-jnl", "https://www.springernature.com/gp/authors/campaigns/latex-author-support", note="The sn-jnl template is distributed by Springer Nature. Download the ZIP there and import it.", rules=SN_RULES),
    Entry("llncs", "Springer Lecture Notes in Computer Science", "Springer Nature", "llncs", "https://www.springer.com/gp/computer-science/lncs/conference-proceedings-guidelines", "llncs", "llncs", "samplepaper.tex", "CC BY 4.0",
          rules=(Rule("abstract_words", (150, 250), "LNCS asks for an abstract of 150 to 250 words", "https://www.springer.com/gp/computer-science/lncs/conference-proceedings-guidelines"),)),
    Entry("acmart", "ACM journals and conferences", "ACM", "acmart", "https://www.acm.org/publications/proceedings-template", "acmart", "acmart", "samples/acmsmall.tex", "LPPL 1.3"),
    Entry("wiley", "Wiley journals (WileyNJD)", "Wiley", "WileyNJDv5", "https://authors.wiley.com/author-resources/Journal-Authors/Prepare/latex-template.html", note="The Wiley template is distributed by Wiley. Download the ZIP there and import it."),
    Entry("tandf", "Taylor & Francis (interact)", "Taylor & Francis", "interact", "https://authorservices.taylorandfrancis.com/publishing-your-research/writing-your-paper/formatting-and-templates/", note="The interact class is distributed by Taylor & Francis. Download the ZIP there and import it."),
    Entry("mdpi", "MDPI journals", "MDPI", "mdpi", "https://www.mdpi.com/authors/latex", note="The MDPI class is distributed by MDPI. Download the ZIP there and import it.",
          rules=(Rule("abstract_words", (0, 200), "MDPI asks for an abstract of about 200 words at most", "https://www.mdpi.com/authors"), Rule("keywords", (3, 10), "MDPI asks for three to ten keywords", "https://www.mdpi.com/authors"),
                 Rule("declarations", ("credit", "funding", "data", "conflict"), "MDPI needs author contributions, funding, data availability and conflicts of interest", "https://www.mdpi.com/authors"))),
    Entry("aps", "APS journals (Physical Review)", "APS", "revtex4-2", "https://journals.aps.org/revtex", "revtex", "aps", "", "LPPL 1.3"),
    Entry("oup", "Oxford University Press journals", "Oxford University Press", "oup-authoring-template", "https://academic.oup.com/journals/pages/authors/preparing_your_manuscript", "oup-authoring-template", "oup", "oup-authoring-template.tex", "LPPL 1.3"),
    Entry("cup", "Cambridge University Press journals", "Cambridge University Press", "cup-journal", "https://www.cambridge.org/core/services/authors/tools-and-resources", note="Cambridge offers one template per journal. Download the one for your journal and import it."),
    Entry("arxiv", "arXiv preprint (article class)", "arXiv", "article", "https://info.arxiv.org/help/submit_tex.html", skeleton="arxiv", note="arXiv accepts any class. This is a plain article layout."),
]
BY_ID = {e.id: e for e in CATALOG}


def rules_for(cls: str) -> tuple[Rule, ...]:
    return next((e.rules for e in CATALOG if e.cls == cls and e.rules), ())
