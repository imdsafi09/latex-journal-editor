# Conversion report

IEEEtran to elsarticle, LaTeX Journal Editor 0.1.0

- Build: 5 pages, 0 errors
- Content check: all text accounted for
- Original: unchanged
- To review: 2

## To review

- The template supports highlights (Elsevier asks for 3 to 5 points of at most 85 characters). The manuscript has none.
- The PDF says "Appendix Appendix", because the new class adds this word to references itself. Delete it from the text before \ref.

## Planned changes

- Class: IEEEtran becomes elsarticle
- Class: 2 columns become 1
- Front matter: Title: Adaptive Step Selection for Noisy Gradient Estimation: A Synthetic Benchmark Study
- Front matter: 3 authors, 2 affiliations, written in the Elsevier elsarticle format
- Front matter: Abstract moves to \begin{abstract}
- Front matter: 4 keywords
- Packages: cite: citations are set up for the new style
- Packages: graphicx: already loaded by the class
- Packages: 12 packages are kept
- Packages: 8 author macros and theorem definitions are kept
- Citations: Bibliography style IEEEtran becomes elsarticle-num (numbers)
- Body: Full-width figures and tables become normal ones
- Back matter: The appendix uses \appendix
- Back matter: Acknowledgment is moved to its place in the new template
- Back matter: The funding note from the title page becomes a Funding section
- Back matter: 2 author biographies are saved to extras/author-biographies.tex, because the template has none
- Front matter: Left out: running head (belongs to the previous journal)
- Front matter: Left out: submission dates (belongs to the previous journal)
- Front matter: Left out: membership grades of the authors (the new template has no place for them)

## Changes to commands

- Package IEEEtrantools added, because the text needs it and the new class does not load it
- Large first letter (\IEEEPARstart) written as plain text (1 time)
- Environment IEEEproof changed to proof (1 time)
- figure* changed to figure (single column) (1 time)
- table* changed to table (single column) (1 time)

## Saved separately

- extras/author-biographies.tex

## Left out of the new paper (full text)

- Running head: Journal of Sample Manuscripts,~Vol.~1, No.~1, January~2026 | Sample \MakeLowercase{\textit{et al.}}: Adaptive Step Selection
- Submission dates: Manuscript received January 5, 2026; revised March 9, 2026
- Membership grade: Alex Sample, Member, IEEE
- Membership grade: Chlo\'e Exemple, Senior Member, IEEE

## Content check

| Item | Before | After | Result |
|---|---|---|---|
| Words | 434 | 381 | accounted for |
| Text of each section, word for word | 9 | 9 | same |
| Numbers in text and tables | 73 | 69 | accounted for |
| Title and author names | 4 | 4 | same |
| Equations | 24 | 24 | same |
| Citations | 8 | 8 | same |
| Labels | 18 | 18 | same |
| Cross-references | 17 | 17 | same |
| Images (file contents) | 3 | 3 | same |
| Table cells | 2 | 2 | same |
| Code and drawings | 0 | 0 | same |
| Author macros | 6 | 6 | same |
| Bibliography entries | 9 | 9 | same |
| Captions and footnotes | 8 | 8 | same |

- Words: 23 moved to the extras folder. 40 come from the old title page, whose wording changes with the class: A, Sample, Member, Member, IEEE, IEEE, and, and, e, e, Exemple, Senior, Manuscript, received, January, revised, March, the, the, B, are, with, with, mail, mail, alex, sample, example, example, example, edu, edu, bo, muester, C, is, chloe, exemple, org, Acknowledgment
- Numbers in text and tables: 4 come from the old title page, whose wording changes with the class: 5, 2026, 2026, 9

## What the template asks for

| Fact | Value | Read from |
|---|---|---|
| Document class | elsarticle | elsarticle-template-num.tex:22 |
| Class options | preprint, 12pt | elsarticle-template-num.tex:22 |
| Author format | Elsevier elsarticle | elsarticle.cls |
| Front matter | frontmatter environment | elsarticle-template-num.tex:56 |
| Abstract | \begin{abstract} | elsarticle-template-num.tex:112 |
| Keywords | \begin{keyword}, separated by \sep | elsarticle-template-num.tex:129 |
| Highlights | supported and shown in the sample | elsarticle-template-num.tex:123 |
| Graphical abstract | supported and shown in the sample | elsarticle-template-num.tex:118 |
| Appendix | \appendix | elsarticle-template-num.tex:244 |
| Order after the text | acknowledgments and declarations, appendix, references, biographies | inferred |
| Journal name field | \journal{Nuclear Physics B} | elsarticle-template-num.tex:52 |
| Packages in the sample | amssymb, amsmath | template |
| Bibliography | elsarticle-num, numbered | class |
| Columns | 1 | measured with LaTeX |
