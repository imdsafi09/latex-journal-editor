"""Writes the front matter in the form a template expects, one function per dialect."""

from __future__ import annotations

import re

from ..latex.parser import to_plain
from .manuscript import Affiliation, Author, Manuscript
from .template import TemplateProfile

COUNTRIES = set("""afghanistan albania algeria argentina armenia australia austria azerbaijan bahrain bangladesh belarus belgium bolivia bosnia brazil brunei bulgaria cambodia cameroon canada
chile china colombia croatia cuba cyprus czechia denmark ecuador egypt estonia ethiopia finland france georgia germany ghana greece hungary iceland india indonesia iran iraq ireland israel
italy japan jordan kazakhstan kenya korea kuwait latvia lebanon libya lithuania luxembourg macau malaysia malta mexico moldova mongolia montenegro morocco mozambique myanmar nepal netherlands
nigeria norway oman pakistan palestine panama paraguay peru philippines poland portugal qatar romania russia rwanda senegal serbia singapore slovakia slovenia somalia spain sudan sweden
switzerland syria taiwan tanzania thailand tunisia turkey türkiye uganda ukraine uruguay uzbekistan venezuela vietnam yemen zambia zimbabwe usa uk uae""".split()) | {
    "united states", "united states of america", "u.s.a.", "united kingdom", "u.k.", "the netherlands", "new zealand", "south africa", "south korea", "republic of korea", "north macedonia",
    "saudi arabia", "united arab emirates", "czech republic", "hong kong", "sri lanka", "costa rica", "p.r. china", "pr china", "people's republic of china", "p. r. china", "viet nam", "russian federation"}
_DEPT = re.compile(r"\b(department|dept|school|faculty|institut\w*|division|laborator\w+|lab|centre|center|college|chair|group|section|unit|fachbereich|facultad|escuela)\b", re.I)
_ORG = re.compile(r"\b(universit\w*|institute of technology|academy|polytechnic\w*|college|corporation|corp|company|inc|ltd|gmbh|hospital|foundation|council|agency|ministry|eth|mit|cnrs)\b", re.I)


def split_address(a: Affiliation) -> tuple[dict[str, str], bool]:
    """Fields of an affiliation given as one line. Returns (fields, certain).

    Only assigns the author's own comma-separated parts; joined again they give the same text.
    """
    if a.fields:
        return dict(a.fields), True
    from .manuscript import split_top

    parts = [p.strip() for p in split_top(a.text, ",") if p.strip()]
    f: dict[str, str] = {}
    if len(parts) < 2:
        return {"organization": a.text}, False
    plain = lambda s: " ".join(to_plain(s).split())
    if plain(parts[-1]).lower().rstrip(".") in COUNTRIES or plain(parts[-1]).lower() in COUNTRIES:
        f["country"] = parts.pop()
    if parts and (m := re.fullmatch(r"((?:[A-Z]{1,3}[-~ ])?\d{4,6}(?:[-~ ]\d{3,4})?)[~ ]+([^\d].*)", parts[-1])):
        f["postcode"], f["city"] = m[1], m[2]
        parts.pop()
    elif parts and len(parts) > 1 and (m := re.fullmatch(r"([^\d]+?)[~ ]+(\d{5,6}(?:-\d{4})?)", parts[-1])):
        f["postcode"] = m[2]
        if re.fullmatch(r"[A-Z]{2}", m[1]) and len(parts) > 2:  # "Boston, MA 02139"
            f["state"] = m[1]
            parts.pop()
            f["city"] = parts.pop()
        else:
            f["city"] = m[1]
            parts.pop()
    elif len(parts) > 1 and "country" in f and not _DEPT.search(plain(parts[-1])) and not _ORG.search(plain(parts[-1])) and not re.search(r"\d", parts[-1]):
        f["city"] = parts.pop()
    org = next((i for i, p in enumerate(parts) if _ORG.search(plain(p))), None)
    if org is not None:
        if org > 0:
            f["department"] = ", ".join(parts[:org])
        f["organization"] = parts[org]
        if parts[org + 1 :]:
            f["address"] = ", ".join(parts[org + 1 :])
    else:
        f["organization"] = ", ".join(parts)
    return f, "country" in f and org is not None


class Front:
    """Collects the text and the notes for the report."""

    def __init__(self, ms: Manuscript, pr: TemplateProfile):
        self.ms, self.pr = ms, pr
        self.notes: list[str] = []
        self.review: list[str] = []
        self.preamble: list[str] = []
        self.placed: set[str] = set()  # parts that found a place
        self.nums = {a.id: str(i) for i, a in enumerate(ms.affiliations, 1)}

    def write(self) -> str:
        fn = {
            "ieee-journal": self.ieee_journal, "ieee-conf": self.ieee_conf, "els": self.els, "cas": self.cas, "sn": self.sn, "llncs": self.llncs, "svjour": self.svjour,
            "acm": self.acm, "revtex": self.revtex, "mdpi": self.mdpi, "interact": self.interact, "keyed": self.keyed, "authblk": self.keyed, "plain": self.plain,
        }[self.pr.dialect]
        ms = self.ms
        cor = [a for a in ms.authors if a.corresponding]
        if ms.authors and not cor:
            self.review.append("No corresponding author is marked in the manuscript. Mark one if the journal asks for it.")
        elif cor and not cor[0].emails:
            self.review.append(f"No e-mail address was found for the corresponding author {cor[0].plain}")
        return fn()

    # -- shared pieces ------------------------------------------------------
    def abstract(self) -> str:
        ms, (kind, name) = self.ms, self.pr.abstract
        self.placed.add("abstract")
        if not ms.abstract:
            self.review.append("The manuscript has no abstract")
            return ""
        return f"\\begin{{{name}}}\n{ms.abstract}\n\\end{{{name}}}\n" if kind == "env" else f"\\{name}{{{ms.abstract}}}\n"

    def keywords(self) -> str:
        ms, (kind, name, sep) = self.ms, self.pr.keywords
        if not ms.keywords:
            if kind:
                self.review.append("The template has keywords, but the manuscript has none")
            return ""
        self.placed.add("keywords")
        body = sep.join(ms.keywords)
        if kind == "env":
            return f"\\begin{{{name}}}\n{body}\n\\end{{{name}}}\n"
        if kind == "cmd":
            return f"\\{name}{{{body}}}\n"
        self.notes.append("The template has no keyword command. The keywords follow the abstract as a paragraph.")
        return f"\\noindent\\textbf{{Keywords:}} {', '.join(ms.keywords)}\n"

    def highlights(self) -> str:
        ms, out = self.ms, ""
        if self.pr.graphical_abstract and ms.graphical_abstract:
            self.placed.add("graphical_abstract")
            out += f"\\begin{{graphicalabstract}}\n{ms.graphical_abstract}\n\\end{{graphicalabstract}}\n\n"
        if self.pr.highlights:
            if ms.highlights:
                self.placed.add("highlights")
                out += "\\begin{highlights}\n" + "".join(f"\\item {h}\n" for h in ms.highlights) + "\\end{highlights}\n\n"
            else:
                self.review.append("The template supports highlights (Elsevier asks for 3 to 5 points of at most 85 characters). The manuscript has none.")
        return out

    def title(self, note_cmd: str = "thanks") -> str:
        t = self.ms.title
        for n in self.ms.title_notes:
            t += f"\\{note_cmd}{{{n}}}"
        self.placed |= {"title", "title_notes"}
        return t

    def names(self, authors: list[Author]) -> str:
        n = [a.name for a in authors]
        return n[0] if len(n) == 1 else " and ".join(n) if len(n) == 2 else ", ".join(n[:-1]) + ", and " + n[-1]

    def short_name(self, a: Author) -> str:
        """"Bo M\\"uster" -> "B. M\\"uster"."""
        given, sur = a.split()
        ini = "~".join(p[0] + "." for p in re.split(r"[\s~-]+", " ".join(to_plain(given).split())) if p)
        return f"{ini}~{sur}" if ini else sur

    def org_macros(self, a: Affiliation) -> str:
        f, sure = split_address(a)
        if not sure and not a.fields:
            self.review.append(f"Check how this affiliation was split: {to_plain(a.text)}")
        out = []
        have = self.pr.info.commands
        if f.get("department"):
            out.append(f"\\orgdiv{{{f['department']}}}")
        out.append(f"\\orgname{{{f.get('organization', '')}}}")
        adr = [f"\\{m}{{{f[k]}}}" if m in have else f[k] for k, m in (("address", "street"), ("city", "city"), ("postcode", "postcode"), ("state", "state"), ("country", "country")) if f.get(k)]
        if adr:
            out.append(f"\\orgaddress{{{', '.join(adr)}}}")
        return ", ".join(out)

    def org_kv(self, a: Affiliation, indent: str = "            ") -> str:
        f, sure = split_address(a)
        if not sure and not a.fields:
            self.review.append(f"Check how this affiliation was split: {to_plain(a.text)}")
        org = ", ".join(x for x in (f.get("department"), f.get("organization")) if x)
        rows = [f"organization={{{org}}}"]
        rows += [f"{k}={{{f[s]}}}" for k, s in (("addressline", "address"), ("city", "city"), ("postcode", "postcode"), ("state", "state"), ("country", "country")) if f.get(s)]
        return (",\n" + indent).join(rows)

    def marks(self, a: Author) -> list[str]:
        return [self.nums[k] for k in a.affs if k in self.nums]

    def running(self) -> str:
        """"Smith et al." from the authors' own names."""
        au = self.ms.authors
        if not au:
            return ""
        s = [a.split()[1] for a in au]
        return s[0] if len(s) == 1 else f"{s[0]} and {s[1]}" if len(s) == 2 else f"{s[0]} et al."

    def head_order(self, title_block: str) -> str:
        """Abstract and keywords on the right side of \\maketitle."""
        mk = "\\maketitle\n" if self.pr.maketitle else ""
        ak = self.highlights() + self.abstract() + "\n" + self.keywords()
        return f"{title_block}\n{ak}\n{mk}" if self.pr.title_after_abstract else f"{title_block}\n{mk}\n{ak}"

    def orphans(self) -> list[Affiliation]:
        used = {k for a in self.ms.authors for k in a.affs}
        return [x for x in self.ms.affiliations if x.id not in used]

    # -- dialects ------------------------------------------------------------
    def ieee_journal(self) -> str:
        ms = self.ms
        rows = []
        for i, a in enumerate(ms.authors):
            last = i == len(ms.authors) - 1
            n = re.sub(r"(?<!\\)(?<!,)\s+", "~", a.name)
            n = re.sub(r"(\\[A-Za-z]+)~", r"\1 ", n)
            mem = f",~\\IEEEmembership{{{a.membership.rstrip(',')}{'' if last else ','}}}" if a.membership else ("" if last or len(ms.authors) == 2 else ",")
            rows.append(("and~" if last and len(ms.authors) > 1 else "") + n + mem)
        out = f"\\title{{{ms.title}}}\n\n\\author{{" + "\n        ".join(rows) + "%\n"
        first = " ".join(ms.funding)
        cor = [a for a in ms.authors if a.corresponding]
        if cor:
            first += (" " if first else "") + f"\\emph{{(Corresponding author{'s' if len(cor) > 1 else ''}: {self.names(cor)}.)}}"
        if first:
            out += f"\\thanks{{{first}}}%\n"
        self.placed |= {"title", "funding"}
        done: set[str] = set()
        for a in ms.authors:
            key = "|".join(a.affs)
            if not a.affs or key in done:
                continue
            done.add(key)
            same = [b for b in ms.authors if b.affs == a.affs]
            where = "; and also with ".join(self._aff_line(k) for k in a.affs)
            mails = [e for b in same for e in b.emails]
            who = [self.short_name(b) for b in same]
            who_s = who[0] if len(who) == 1 else " and ".join(who) if len(who) == 2 else ", ".join(who[:-1]) + ", and " + who[-1]
            out += f"\\thanks{{{who_s} {'is' if len(same) == 1 else 'are'} with {where}" + (f" (e-mail: {'; '.join(mails)})" if mails else "") + ".}%\n"
        for a in ms.authors:
            for n in a.notes:
                out += f"\\thanks{{{n}}}%\n"
            if a.orcid:
                self.notes.append(f"ORCID of {a.plain} ({a.orcid}) goes into the submission system, not into the IEEE source")
        for n in ms.title_notes:
            out += f"\\thanks{{{n}}}%\n"
        self.placed.add("title_notes")
        out += "}\n"
        if ms.authors:
            out += f"\n\\markboth{{}}%\n{{{self.running()}: {ms.short_title or ms.title}}}\n"
            self.review.append("Fill in the journal name and volume in \\markboth if the journal wants a running head")
        return self.head_order(out)

    def _aff_line(self, k: str) -> str:
        a = next(x for x in self.ms.affiliations if x.id == k)
        s = a.line()
        return ("the " if re.match(r"(Department|Institute|School|Faculty|Division|College|Center|Centre|Laboratory|Chair)\b", s) else "") + s

    def ieee_conf(self) -> str:
        ms = self.ms
        note = "".join(f"\\thanks{{{n}}}" for n in [*ms.funding, *ms.title_notes])
        self.placed |= {"title", "funding", "title_notes"}
        blocks = []
        for a in ms.authors:
            lines = []
            for k in a.affs:
                f, _ = split_address(next(x for x in ms.affiliations if x.id == k))
                l1 = ", ".join(x for x in (f.get("department"),) if x)
                l2 = f.get("organization", "")
                l3 = ", ".join(x for x in (f.get("address"), " ".join(y for y in (f.get("postcode"), f.get("city")) if y), f.get("state"), f.get("country")) if x)
                lines += [f"\\textit{{{l1}}}"] if l1 else []
                lines += [f"\\textit{{{l2}}}"] if l2 else []
                lines += [l3] if l3 else []
            lines += a.emails[:1]
            lines += [f"ORCID: {a.orcid}"] if a.orcid else []
            extra = "".join(f"\\thanks{{{n}}}" for n in a.notes)
            blocks.append(f"\\IEEEauthorblockN{{{a.name}{extra}}}\n\\IEEEauthorblockA{{" + " \\\\\n".join(lines) + "}")
        out = f"\\title{{{ms.title}{note}}}\n\n\\author{{" + "\n\\and\n".join(blocks) + "}\n"
        return self.head_order(out)

    def els(self) -> str:
        ms = self.ms
        tn = "".join(f"\\tnoteref{{t{i}}}" for i in range(1, len(ms.title_notes) + 1))
        out = "\\begin{frontmatter}\n\n" + f"\\title{{{ms.title}{tn}}}\n" + "".join(f"\\tnotetext[t{i}]{{{n}}}\n" for i, n in enumerate(ms.title_notes, 1)) + "\n"
        self.placed |= {"title", "title_notes"}
        notes = []
        for a in ms.authors:
            m = ",".join("aff" + x for x in self.marks(a))
            fn = ""
            for n in a.notes:
                if n not in notes:
                    notes.append(n)
                fn += f"\\fnref{{fn{notes.index(n) + 1}}}"
            out += f"\\author{f'[{m}]' if m else ''}{{{a.name}{'\\corref{cor1}' if a.corresponding else ''}{fn}}}\n"
            out += "".join(f"\\ead{{{e}}}\n" for e in a.emails) + (f"\\ead[url]{{{a.url}}}\n" if a.url else "")
            if a.orcid:
                self.notes.append(f"ORCID of {a.plain} ({a.orcid}) is entered in the submission system for this class")
        if any(a.corresponding for a in ms.authors):
            out += "\\cortext[cor1]{Corresponding author}\n"
        out += "".join(f"\\fntext[fn{i}]{{{n}}}\n" for i, n in enumerate(notes, 1)) + "\n"
        for x in ms.affiliations:
            out += f"\\affiliation[aff{self.nums[x.id]}]{{{self.org_kv(x)}}}\n"
        out += "\n" + self.abstract() + "\n" + self.highlights() + self.keywords() + "\n\\end{frontmatter}\n"
        return out

    def cas(self) -> str:
        ms = self.ms
        out = "\\let\\WriteBookmarks\\relax\n\\def\\floatpagepagefraction{1}\n\\def\\textpagefraction{.001}\n\n"
        out += f"\\shorttitle{{{ms.short_title or ms.title}}}\n\\shortauthors{{{self.running()}}}\n\n"
        tm = "".join(f"\\tnotemark[{i}]" for i in range(1, len(ms.title_notes) + 1))
        out += f"\\title[mode=title]{{{ms.title}}}\n" + (tm + "\n" if tm else "") + "".join(f"\\tnotetext[{i}]{{{n}}}\n" for i, n in enumerate(ms.title_notes, 1)) + "\n"
        self.placed |= {"title", "title_notes", "credit"}
        notes = []
        for a in ms.authors:
            m = ",".join(self.marks(a))
            out += f"\\author{f'[{m}]' if m else ''}{{{a.name}}}" + (f"[orcid={a.orcid}]" if a.orcid else "") + "\n"
            out += "\\cormark[1]\n" if a.corresponding else ""
            for n in a.notes:
                if n not in notes:
                    notes.append(n)
                out += f"\\fnmark[{notes.index(n) + 1}]\n"
            out += "".join(f"\\ead{{{e}}}\n" for e in a.emails) + (f"\\ead[url]{{{a.url}}}\n" if a.url else "") + (f"\\credit{{{a.credit}}}\n" if a.credit else "") + "\n"
        for x in ms.affiliations:
            out += f"\\affiliation[{self.nums[x.id]}]{{{self.org_kv(x)}}}\n"
        if any(a.corresponding for a in ms.authors):
            out += "\\cortext[1]{Corresponding author}\n"
        out += "".join(f"\\fntext[{i}]{{{n}}}\n" for i, n in enumerate(notes, 1)) + "\n"
        return out + self.abstract() + "\n" + self.highlights() + self.keywords() + "\n\\maketitle\n"

    def _sn_authors(self, star: bool = True) -> str:
        ms, out = self.ms, ""
        for a in ms.authors:
            g, s = a.split()
            m = ",".join(self.marks(a))
            out += f"\\author{'*' if a.corresponding and star else ''}{f'[{m}]' if m else ''}{{\\fnm{{{g}}} \\sur{{{s}}}}}" + "".join(f"\\email{{{e}}}" for e in a.emails) + "\n"
            for n in a.notes:
                out += f"\\equalcont{{{n}}}\n"
            if a.orcid:
                self.notes.append(f"ORCID of {a.plain} ({a.orcid}) is entered in the submission system for this class")
        cor = {k for a in ms.authors if a.corresponding for k in a.affs}
        for x in ms.affiliations:
            out += f"\\affil{'*' if x.id in cor else ''}[{self.nums[x.id]}]{{{self.org_macros(x)}}}\n"
        return out

    def sn(self) -> str:
        ms = self.ms
        self.placed |= {"title"}
        out = f"\\title{f'[{ms.short_title}]' if ms.short_title else ''}{{{ms.title}}}\n\n" + self._sn_authors()
        return self.head_order(out)

    def llncs(self) -> str:
        ms = self.ms
        out = f"\\title{{{self.title()}}}\n"
        out += f"\\titlerunning{{{ms.short_title}}}\n" if ms.short_title else ""
        rows = []
        for a in ms.authors:
            m = ",".join(self.marks(a))
            rows.append(a.name + (f"\\inst{{{m}}}" if m else "") + (f"\\orcidID{{{a.orcid}}}" if a.orcid else "") + "".join(f"\\thanks{{{n}}}" for n in a.notes))
        out += "\\author{" + " \\and\n".join(rows) + f"}}\n\\authorrunning{{{self.running()}}}\n"
        inst = []
        for x in ms.affiliations:
            mails = [e for a in ms.authors if x.id in a.affs[:1] for e in a.emails]
            inst.append(x.line() + (f"\\\\\n\\email{{{', '.join(mails)}}}" if mails else ""))
        out += "\\institute{" + " \\and\n".join(inst) + "}\n"
        pr = self.pr
        kw = ""
        if ms.keywords:
            self.placed.add("keywords")
            kw = "\\keywords{" + pr.keywords[2].join(ms.keywords) + "}\n"
        self.placed.add("abstract")
        return out + f"\n\\maketitle\n\n\\begin{{abstract}}\n{ms.abstract}\n{kw}\\end{{abstract}}\n"

    def svjour(self) -> str:
        ms = self.ms
        out = f"\\title{{{self.title()}}}\n\\author{{" + " \\and ".join(a.name for a in ms.authors) + "}\n\\institute{"
        rows = []
        for a in ms.authors:
            adr = "; ".join(x.line() for x in ms.affiliations if x.id in a.affs)
            rows.append(f"{self.short_name(a)} \\at {adr}" + (f" \\\\\n\\email{{{', '.join(a.emails)}}}" if a.emails else ""))
        return self.head_order(out + "\n\\and\n".join(rows) + "}\n\\date{Received: date / Accepted: date}\n")

    def acm(self) -> str:
        ms = self.ms
        out = f"\\title{f'[{ms.short_title}]' if ms.short_title else ''}{{{ms.title}}}\n" + "".join(f"\\titlenote{{{n}}}\n" for n in ms.title_notes) + "\n"
        self.placed |= {"title", "title_notes"}
        for a in ms.authors:
            out += f"\\author{{{a.name}}}\n" + "".join(f"\\authornote{{{n}}}\n" for n in a.notes)
            out += ("\\authornote{Corresponding author}\n" if a.corresponding else "") + "".join(f"\\email{{{e}}}\n" for e in a.emails) + (f"\\orcid{{{a.orcid}}}\n" if a.orcid else "")
            for k in a.affs:
                f, sure = split_address(next(x for x in ms.affiliations if x.id == k))
                if not (f.get("city") and f.get("country")):
                    self.review.append(f"ACM requires city and country in the affiliation of {a.plain}")
                rows = [("institution", ", ".join(x for x in (f.get("department"), f.get("organization")) if x)), ("streetaddress", f.get("address")), ("city", f.get("city")),
                        ("state", f.get("state")), ("postcode", f.get("postcode")), ("country", f.get("country"))]
                out += "\\affiliation{%\n" + "".join(f"  \\{k2}{{{v}}}\n" for k2, v in rows if v) + "}\n"
            out += "\n"
        if len(ms.authors) > 1:
            out += f"\\renewcommand{{\\shortauthors}}{{{self.running()}}}\n"
        self.review.append("Add the ACM classification (\\ccsdesc) and the rights information that ACM sends after acceptance")
        return out + "\n" + self.abstract() + "\n" + self.keywords() + "\n\\maketitle\n"

    def revtex(self) -> str:
        ms = self.ms
        out = f"\\title{{{ms.title}}}\n" + "".join(f"\\thanks{{{n}}}\n" for n in ms.title_notes)
        self.placed |= {"title", "title_notes"}
        for a in ms.authors:
            out += f"\\author{{{a.name}}}\n" + "".join(f"\\email{{{e}}}\n" for e in a.emails) + "".join(f"\\altaffiliation{{{n}}}\n" for n in a.notes)
            out += "".join(f"\\affiliation{{{x.line()}}}\n" for x in ms.affiliations if x.id in a.affs)
            if a.orcid:
                self.notes.append(f"ORCID of {a.plain} ({a.orcid}) is entered in the submission system")
        kw = ""
        if ms.keywords:
            self.placed.add("keywords")
            kw = f"\\keywords{{{', '.join(ms.keywords)}}}\n"
        return out + "\n" + self.abstract() + "\n" + kw + "\n\\maketitle\n"

    def mdpi(self) -> str:
        ms = self.ms
        self.placed |= {"title"}
        rows = []
        for a in ms.authors:
            m = ",".join(self.marks(a) + (["*"] if a.corresponding else []))
            rows.append(a.name + (f" $^{{{m}}}$" if m else ""))
            if a.orcid:
                self.notes.append(f"Add the ORCID of {a.plain} ({a.orcid}) with \\newcommand{{\\orcidauthorA}}")
        au = rows[0] if len(rows) == 1 else ", ".join(rows[:-1]) + " and " + rows[-1] if rows else ""
        names = ", ".join(a.name for a in ms.authors[:-1]) + (" and " if len(ms.authors) > 1 else "") + (ms.authors[-1].name if ms.authors else "")
        out = f"\\Title{{{ms.title}}}\n\\Author{{{au}}}\n\\AuthorNames{{{names}}}\n\\address{{%\n"
        for x in ms.affiliations:
            mails = [e for a in ms.authors if x.id in a.affs[:1] for e in a.emails]
            out += f"$^{{{self.nums[x.id]}}}$ \\quad {x.line()}" + (f"; {', '.join(mails)}" if mails else "") + "\\\\\n"
        cor = [e for a in ms.authors if a.corresponding for e in a.emails]
        out = out.rstrip("\\\n") + "}\n" + (f"\\corres{{Correspondence: {', '.join(cor)}}}\n" if cor else "")
        return out + f"\\abstract{{{ms.abstract}}}\n\\keyword{{{'; '.join(ms.keywords)}}}\n" + self._mark("abstract", "keywords")

    def _mark(self, *k: str) -> str:
        self.placed |= set(k)
        return ""

    def interact(self) -> str:
        ms = self.ms
        letters = {k: chr(96 + int(n)) if int(n) < 27 else n for k, n in self.nums.items()}
        rows = []
        for a in ms.authors:
            m = ",".join(letters[k] for k in a.affs if k in letters)
            c = f"\\thanks{{CONTACT {a.name}. Email: {', '.join(a.emails)}}}" if a.corresponding and a.emails else ""
            rows.append(a.name + (f"\\textsuperscript{{{m}}}" if m else "") + c)
        au = rows[0] if len(rows) == 1 else ", ".join(rows[:-1]) + " and " + rows[-1] if rows else ""
        aff = "; ".join(f"\\textsuperscript{{{letters[x.id]}}}{x.line()}" for x in ms.affiliations)
        out = f"\\title{{{self.title()}}}\n\n\\author{{\n\\name{{{au}}}\n\\affil{{{aff}}}\n}}\n"
        return self.head_order(out)

    def keyed(self) -> str:
        """\\author[1]{Name} with \\affil[1]{...}: authblk, OUP, Wiley and most unknown templates."""
        ms, pr = self.ms, self.pr
        c = pr.info.commands
        org = "orgname" in c and "orgdiv" in c
        short = ms.short_title or (to_plain(ms.title).replace("\\", "") if pr.cls == "oup-authoring-template" else "")  # that class fails without it
        out = "".join(x + "\n" for x in pr.publisher) + ("\n" if pr.publisher else "")
        if pr.publisher:
            self.review.append("The title block shows the journal data of the template (" + ", ".join("\\" + re.match(r"\\([A-Za-z]+)", x)[1] for x in pr.publisher) + "). The publisher fills this in, or you replace it.")
        out += f"\\title{f'[{short}]' if short and pr.dialect == 'keyed' else ''}{{{self.title()}}}\n\n"
        star = "$\\ast$" if "corresp" in c else "*"
        for a in ms.authors:
            m = self.marks(a) + ([star] if a.corresponding else [])
            out += f"\\author{f'[{','.join(m)}]' if m else ''}{{{a.name}" + "".join(f"\\thanks{{{n}}}" for n in a.notes) + "}\n"
            if a.orcid:
                self.notes.append(f"ORCID of {a.plain} ({a.orcid}) was not placed; add it if the template supports it")
        out += "\n"
        for x in ms.affiliations:
            out += f"\\{pr.aff_cmd}[{self.nums[x.id]}]{{{self.org_macros(x) if org else x.line()}}}\n"
        cor = [a for a in ms.authors if a.corresponding]
        mails = ", ".join(e for a in cor for e in a.emails)
        if cor and mails:
            if "corresp" in c:
                out += f"\\corresp[{star}]{{Corresponding author. \\href{{mailto:{cor[0].emails[0]}}}{{{mails}}}}}\n"
            elif "corres" in c:
                out += f"\\corres{{{cor[0].name}. \\email{{{mails}}}}}\n" if "email" in c else f"\\corres{{{cor[0].name}. {mails}}}\n"
            else:
                out += f"\\{pr.aff_cmd}[*]{{Corresponding author: {mails}}}\n"
        rest = [f"{a.plain}: {', '.join(a.emails)}" for a in ms.authors if a.emails and not a.corresponding]
        if rest:
            self.notes.append("E-mail addresses of the other authors were not placed: " + "; ".join(rest))
        return self.head_order(out)

    def plain(self) -> str:
        ms = self.ms
        rows = []
        for a in ms.authors:
            m = ",".join(self.marks(a) + (["*"] if a.corresponding else []))
            rows.append(a.name + (f"\\textsuperscript{{{m}}}" if m else "") + "".join(f"\\thanks{{{n}}}" for n in a.notes))
        lines = [", ".join(rows)] if rows else [""]
        lines += [f"\\small \\textsuperscript{{{self.nums[x.id]}}}{x.line()}" for x in ms.affiliations]
        cor = [e for a in ms.authors if a.corresponding for e in a.emails]
        if cor:
            lines.append(f"\\small \\textsuperscript{{*}}Corresponding author: \\texttt{{{', '.join(cor)}}}")
        rest = [f"{a.plain}: {', '.join(a.emails)}" for a in ms.authors if a.emails and not a.corresponding]
        if rest:
            self.notes.append("E-mail addresses of the other authors were not placed: " + "; ".join(rest))
        date = "\\date{}\n" if self.pr.maketitle else ""
        return self.head_order(f"\\title{{{self.title()}}}\n\n\\author{{" + " \\\\\n".join(lines) + "}\n" + date)
