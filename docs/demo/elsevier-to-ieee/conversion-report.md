# Conversion report

elsarticle to IEEEtran, LaTeX Journal Editor 0.1.0

- Build: 2 pages, 0 errors
- Content check: all text accounted for
- Original: unchanged
- To review: 1

## To review

- Fill in the journal name and volume in \markboth if the journal wants a running head

## Planned changes

- Class: elsarticle becomes IEEEtran
- Class: 1 column becomes 2
- Front matter: Title: Heat loss in layered walls: a synthetic data study
- Front matter: 3 authors, 2 affiliations, written in the IEEE journal format
- Front matter: Abstract moves to \begin{abstract}
- Front matter: 4 keywords
- Packages: subcaption: left out, because it overrides the captions of the journal
- Packages: lineno: left out, because the new class sets the line numbers
- Packages: 7 packages are kept
- Packages: 2 author macros and theorem definitions are kept
- Citations: Bibliography style elsarticle-harv becomes IEEEtran (numbers)
- Body: Figures and tables too wide for one column span both columns
- Back matter: The appendix uses \appendices
- Back matter: CRediT authorship contribution statement is moved to its place in the new template
- Back matter: Declaration of competing interest is moved to its place in the new template
- Back matter: Data availability is moved to its place in the new template
- Back matter: Acknowledgements is moved to its place in the new template
- Front matter: The new template has no highlights: saved in the extras folder
- Front matter: The new template has no graphical abstract: saved in the extras folder
- Front matter: Left out: journal name (belongs to the previous journal)

## Changes to commands

- Package subcaption left out, because it overrides the captions of the journal
- Package lineno left out, because the new class sets the line numbers
- Package subfig added, because the text needs it and the new class does not load it
- Width relative to \textwidth changed to \columnwidth inside a one-column float (1 time)
- figure changed to figure* (too wide for one column) (1 time)
- table changed to table* (too wide for one column) (1 time)
- subfigure changed to \subfloat (subcaption overrides the captions of the journal) (2 times)

## Repairs during the build

- A table in main.tex (line 101) was 33 pt too wide for one column. It now spans both columns.

## Notes

- The text uses \citet or \citeauthor, which print author names. natbib is loaded with numbered citations so that the wording stays the same.

## Saved separately

- extras/highlights.tex
- extras/graphical-abstract.tex

## Left out of the new paper (full text)

- Journal name: Applied Thermal Sample Letters

## Content check

| Item | Before | After | Result |
|---|---|---|---|
| Words | 321 | 347 | accounted for |
| Text of each section, word for word | 11 | 11 | same |
| Numbers in text and tables | 30 | 30 | accounted for |
| Title and author names | 4 | 4 | same |
| Equations | 14 | 14 | same |
| Citations | 6 | 6 | same |
| Labels | 13 | 13 | same |
| Cross-references | 7 | 7 | same |
| Images (file contents) | 4 | 3 | accounted for |
| Table cells | 2 | 2 | same |
| Code and drawings | 0 | 0 | same |
| Author macros | 2 | 2 | same |
| Bibliography entries | 9 | 9 | same |
| Captions and footnotes | 7 | 7 | same |

- Words: 13 moved to the extras folder. 9 come from the old title page, whose wording changes with the class: organization, organization, addressline, city, city, postcode, country, country, Acknowledgements
- Numbers in text and tables: 2 moved to the extras folder
- Images (file contents): 1 moved to the extras folder

## What the template asks for

| Fact | Value | Read from |
|---|---|---|
| Document class | IEEEtran | bare_jrnl.tex:53 |
| Class options | journal | bare_jrnl.tex:53 |
| Author format | IEEE journal | IEEEtran.cls |
| Abstract | \begin{abstract} | bare_jrnl.tex:435 |
| Keywords | \begin{IEEEkeywords}, separated by , | bare_jrnl.tex:440 |
| Title block | \maketitle before the abstract | bare_jrnl.tex:431 |
| Running head | \markboth | bare_jrnl.tex:403 |
| Appendix | \appendices | bare_jrnl.tex:617 |
| Acknowledgment | \section*{Acknowledgment} | bare_jrnl.tex:628 |
| Author biographies | \begin{IEEEbiography} | bare_jrnl.tex:683 |
| Author biographies | \begin{IEEEbiographynophoto} | bare_jrnl.tex:688 |
| Author biographies | \begin{IEEEbiographynophoto} | bare_jrnl.tex:696 |
| Order after the text | appendix, acknowledgments and declarations, references, biographies | inferred |
| Bibliography | IEEEtran, numbered | class |
| Columns | 2 | measured with LaTeX |
