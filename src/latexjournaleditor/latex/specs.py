"""What arguments the common commands take.

Spec letters: ``s`` optional star, ``o`` optional ``[...]``, ``m`` mandatory,
``u`` mandatory but raw (URLs, file names: ``%`` is not a comment),
``d`` a definition body (``\\begin`` in it is not an environment).
Commands that are not listed keep their arguments as sibling groups, so an
unknown command is never misread.
"""

from __future__ import annotations


def _t(spec: str, names: str) -> dict[str, str]:
    return dict.fromkeys(names.split(), spec)


MACROS: dict[str, str] = {
    **_t("som", "part chapter section subsection subsubsection paragraph subparagraph caption captionof"),
    **_t("m", """textbf textit emph underline uline sout st hl textsc texttt textrm textsf textup textsl textmd textnormal
        textsuperscript textsubscript mbox label ref eqref pageref autoref nameref vref thanks author date address
        email ead institute affil inst orcidID orcidlink orcidicon orcid ORCID keywords title journal shorttitle shortauthors received revised accepted
        mathbf mathrm mathit mathsf mathtt mathcal mathbb mathfrak mathscr boldsymbol bm operatorname text intertext tag
        hat bar vec dot ddot tilde widehat widetilde overline underbrace overbrace overrightarrow
        input include includeonly subfile bibliographystyle bibliography graphicspath usetikzlibrary pgfplotsset tikzset
        lstset sisetup hypersetup captionsetup geometry pagestyle thispagestyle markright centerline
        ce si num ang IEEEauthorblockN IEEEauthorblockA IEEEmembership IEEEauthorrefmark IEEEcompsocitemizethanks
        IEEEspecialpapernotice IEEEtitleabstractindextext IEEEpubid nocite citestyle setcitestyle abstract ack acknowledgments
        MakeUppercase uppercase lowercase MakeLowercase boxed phantom hphantom vphantom ensuremath
        fnm sur spfx sfx orgdiv orgname orgaddress street city postcode state country institution
        bmhead credit cormark fnmark nonumnote marginpar index gls Gls glspl Glspl acrshort acrlong acrfull
        Title Author AuthorNames address corres firstnote abstracttext keyword
        numberwithin theoremstyle hspace vspace linespread selectlanguage subcaption"""),
    **_t("mm", "frac dfrac tfrac cfrac binom dbinom tbinom overset underset stackrel setlength addtolength "
               "setcounter addtocounter SI markboth IEEEPARstart DTLsetseparator"),
    **_t("om", "sqrt footnotetext footnote usepackage RequirePackage documentclass LoadClass bibitem "
               "todo subfloat cortext fntext nonumnote tnotetext tnoteref corref fnref addbibresource "
               "bio"),
    **_t("soom", """cite citep citet citealp citealt citeauthor citeyear citeyearpar Citet Citep Citealt Citealp parencite textcite
        autocite footcite fullcite smartcite supercite Parencite Textcite Autocite citeonline citenum"""),
    **_t("sm", "cref Cref vspace hspace operatorname tag"),
    **_t("mmm", "multicolumn addcontentsline ifthenelse"),
    **_t("u", "url path nolinkurl"),
    **_t("um", "href"),
    **_t("sou", "includegraphics includesvg"),
    **_t("ou", "lstinputlisting"),
    **_t("omm", "textcolor qty parbox"),
    **_t("mmm", "definecolor resizebox"),
    **_t("smmm", "resizebox"),
    **_t("mm", "colorbox foreignlanguage scalebox newglossaryentry"),
    **_t("ommm", "newacronym"),
    **_t("som", "affiliation affil author"),
    **_t("o", "item"),
    **_t("mmd", "NewDocumentCommand RenewDocumentCommand ProvideDocumentCommand DeclareDocumentCommand"),
    **_t("mmdd", "NewDocumentEnvironment RenewDocumentEnvironment"),
    **_t("smomo", "newtheorem"),
    **_t("mo", "newcounter"),
}
MACROS.update(
    {
        "newcommand": "smood", "renewcommand": "smood", "providecommand": "smood", "DeclareRobustCommand": "smood",
        "newenvironment": "smoodd", "renewenvironment": "smoodd", "DeclareMathOperator": "smd",
        "usepackage": "omo", "RequirePackage": "omo", "documentclass": "omo", "LoadClass": "omo",
        "AtBeginDocument": "d", "AtEndDocument": "d", "gdef": "D", "def": "D", "edef": "D", "xdef": "D",
        "linebreak": "o", "pagebreak": "o", "newtheorem": "smomo", "spnewtheorem": "smomm", "footnotemark": "o",
        "titleformat": "smommmm", "titlespacing": "smmmm", "SI": "omom", "si": "om", "num": "om", "cite": "soom",
    }
)

MACROS.update(_t("om", "ead address title shorttitle"))
MACROS.update(_t("o", "cormark fnmark tmark"))

# ``\multirow[vpos]{rows}[bigstruts]{width}[vmove]{text}``
MACROS["multirow"] = "omomom"

# Environments whose content is not LaTeX.
VERBATIM = {
    "verbatim", "verbatim*", "Verbatim", "Verbatim*", "BVerbatim", "LVerbatim", "lstlisting", "minted", "comment",
    "filecontents", "filecontents*", "tcblisting", "CCSXML",
}

MATH_ENVS = {
    "equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*", "flalign", "flalign*",
    "alignat", "alignat*", "eqnarray", "eqnarray*", "displaymath", "math", "dmath", "dmath*", "IEEEeqnarray",
    "IEEEeqnarray*", "xalignat", "xalignat*",
}
# Math environments that only occur inside another one.
INNER_MATH = {
    "aligned", "alignedat", "gathered", "split", "cases", "dcases", "rcases", "matrix", "pmatrix", "bmatrix", "Bmatrix",
    "vmatrix", "Vmatrix", "smallmatrix", "array", "subarray", "psmallmatrix", "bsmallmatrix", "IEEEeqnarraybox",
}

ENVS: dict[str, str] = {
    "figure": "o", "figure*": "o", "table": "o", "table*": "o", "tabular": "om", "tabular*": "mom", "tabularx": "mom",
    "tabulary": "mom", "longtable": "om", "tabu": "m", "array": "om", "minipage": "ooom", "subfigure": "om",
    "subtable": "om", "algorithm": "o", "algorithm*": "o", "algorithmic": "o", "itemize": "o", "enumerate": "o",
    "description": "o", "alignat": "m", "alignat*": "m", "alignedat": "om", "aligned": "o", "tikzpicture": "o",
    "axis": "o", "thebibliography": "m", "IEEEbiography": "om", "IEEEbiographynophoto": "m", "IEEEkeywords": "",
    "adjustbox": "m", "multicols": "m", "wrapfigure": "omom", "wraptable": "omom", "theorem": "o", "lemma": "o",
    "proof": "o", "IEEEproof": "o", "definition": "o", "corollary": "o", "proposition": "o", "remark": "o",
    "IEEEeqnarray": "om", "IEEEeqnarray*": "om", "lstlisting": "o", "minted": "om", "threeparttable": "o",
    "tablenotes": "o", "keyword": "", "sidewaystable": "o", "sidewaysfigure": "o", "filecontents": "om",
    "filecontents*": "om", "tcolorbox": "o", "tblr": "om",
}

# Arguments of these switch math back to text.
TEXT_ARGS = {
    "text", "textrm", "textbf", "textit", "textsf", "texttt", "textnormal", "mbox", "hbox", "intertext", "shortintertext",
    "footnote", "caption", "parbox", "emph", "textsc", "label", "tag", "textup",
}

# Packages that a class cannot work with. Checked with TeX Live 2026.
CONFLICTS = {"oup-authoring-template": {"subcaption", "tabularx"}, "revtex4-2": {"tabularx"}, "revtex4-1": {"tabularx"}}

CITE = {
    "cite", "citep", "citet", "citealp", "citealt", "citeauthor", "citeyear", "citeyearpar", "Citet", "Citep", "Citealt",
    "Citealp", "parencite", "textcite", "autocite", "footcite", "fullcite", "smartcite", "supercite", "Parencite",
    "Textcite", "Autocite", "nocite", "citenum",
}
REF = {"ref", "eqref", "pageref", "autoref", "nameref", "vref", "cref", "Cref"}
SECTIONS = {"part": 0, "chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4, "paragraph": 5, "subparagraph": 6}
