"""Math symbols: LaTeX command, character, category and the package they need."""

from __future__ import annotations


def _p(s: str) -> dict[str, str]:
    t = s.split()
    return dict(zip(t[::2], t[1::2], strict=True))


CATEGORIES: dict[str, dict[str, str]] = {
    "Greek": _p(r"""\alpha α \beta β \gamma γ \delta δ \epsilon ϵ \varepsilon ε \zeta ζ \eta η \theta θ \vartheta ϑ \iota ι \kappa κ
        \lambda λ \mu μ \nu ν \xi ξ \pi π \varpi ϖ \rho ρ \varrho ϱ \sigma σ \varsigma ς \tau τ \upsilon υ \phi ϕ \varphi φ \chi χ
        \psi ψ \omega ω \Gamma Γ \Delta Δ \Theta Θ \Lambda Λ \Xi Ξ \Pi Π \Sigma Σ \Upsilon Υ \Phi Φ \Psi Ψ \Omega Ω"""),
    "Operators": _p(r"""\pm ± \mp ∓ \times × \div ÷ \cdot ⋅ \ast ∗ \star ⋆ \circ ∘ \bullet ∙ \oplus ⊕ \ominus ⊖ \otimes ⊗ \oslash ⊘ \odot ⊙
        \cap ∩ \cup ∪ \uplus ⊎ \sqcap ⊓ \sqcup ⊔ \vee ∨ \wedge ∧ \setminus ∖ \wr ≀ \diamond ⋄ \dagger † \ddagger ‡ \amalg ⨿
        \ltimes ⋉ \rtimes ⋊ \boxplus ⊞ \boxtimes ⊠"""),
    "Relations": _p(r"""\leq ≤ \geq ≥ \neq ≠ \approx ≈ \equiv ≡ \sim ∼ \simeq ≃ \cong ≅ \propto ∝ \ll ≪ \gg ≫ \prec ≺ \succ ≻ \preceq ⪯
        \succeq ⪰ \subset ⊂ \supset ⊃ \subseteq ⊆ \supseteq ⊇ \sqsubseteq ⊑ \sqsupseteq ⊒ \in ∈ \ni ∋ \notin ∉ \mid ∣ \parallel ∥
        \perp ⟂ \models ⊨ \vdash ⊢ \dashv ⊣ \asymp ≍ \doteq ≐ \bowtie ⋈ \leqslant ⩽ \geqslant ⩾ \lesssim ≲ \gtrsim ≳ \nmid ∤
        \triangleq ≜ \subsetneq ⊊ \supsetneq ⊋"""),
    "Arrows": _p(r"""\leftarrow ← \rightarrow → \to → \gets ← \uparrow ↑ \downarrow ↓ \leftrightarrow ↔ \updownarrow ↕ \Leftarrow ⇐
        \Rightarrow ⇒ \Leftrightarrow ⇔ \Uparrow ⇑ \Downarrow ⇓ \iff ⟺ \implies ⟹ \mapsto ↦ \longmapsto ⟼ \longrightarrow ⟶ \longleftarrow ⟵
        \hookrightarrow ↪ \hookleftarrow ↩ \rightharpoonup ⇀ \leftharpoonup ↼ \rightleftharpoons ⇌ \nearrow ↗ \searrow ↘ \swarrow ↙
        \nwarrow ↖ \rightrightarrows ⇉ \twoheadrightarrow ↠ \rightsquigarrow ⇝ \curvearrowright ↷"""),
    "Large operators": _p(r"""\sum ∑ \prod ∏ \coprod ∐ \int ∫ \iint ∬ \iiint ∭ \oint ∮ \bigcap ⋂ \bigcup ⋃ \bigvee ⋁ \bigwedge ⋀ \bigoplus ⨁
        \bigotimes ⨂ \bigodot ⨀ \biguplus ⨄ \bigsqcup ⨆"""),
    "Logic and sets": _p(r"""\forall ∀ \exists ∃ \nexists ∄ \neg ¬ \land ∧ \lor ∨ \top ⊤ \bot ⊥ \emptyset ∅ \varnothing ∅ \therefore ∴ \because ∵
        \complement ∁ \aleph ℵ"""),
    "Other": _p(r"""\infty ∞ \partial ∂ \nabla ∇ \hbar ℏ \ell ℓ \Re ℜ \Im ℑ \wp ℘ \angle ∠ \triangle △ \square □ \prime ′ \ldots … \cdots ⋯
        \vdots ⋮ \ddots ⋱ \dots … \degree ° \checkmark ✓ \imath ı \jmath ȷ \surd √ \flat ♭ \sharp ♯ \natural ♮ \clubsuit ♣ \heartsuit ♡
        \langle ⟨ \rangle ⟩ \lfloor ⌊ \rfloor ⌋ \lceil ⌈ \rceil ⌉ \lVert ‖ \rVert ‖ \lvert | \rvert | \| ‖ \{ { \} } \colon : \lbrace { \rbrace }"""),
}
CHAR: dict[str, str] = {k: v for c in CATEGORIES.values() for k, v in c.items()}
CHAR.update({r"\le": "≤", r"\ge": "≥", r"\ne": "≠", r"\owns": "∋", r"\lnot": "¬", r"\dag": "†", r"\ddag": "‡", r"\vert": "|", r"\Vert": "‖", r"\%": "%",
             r"\_": "_", r"\&": "&", r"\#": "#", r"\$": "$", r"\lbrack": "[", r"\rbrack": "]", r"\backslash": "\\", r"\dotsc": "…", r"\dotsb": "⋯"})
BIG_OPS = set(CATEGORIES["Large operators"])
INTEGRALS = {r"\int", r"\iint", r"\iiint", r"\oint"}
SPACES = {r"\,": 0.17, r"\:": 0.22, r"\;": 0.28, r"\!": -0.17, r"\ ": 0.3, r"\quad": 1.0, r"\qquad": 2.0, "~": 0.3, r"\>": 0.22, r"\enspace": 0.5}
FUNCTIONS = {"\\" + f for f in """sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp lim limsup liminf max min sup inf arg
    det dim ker hom deg gcd Pr""".split()}
LIMITS = {"\\" + f for f in "lim limsup liminf max min sup inf det gcd Pr argmax argmin".split()} | (BIG_OPS - INTEGRALS)
_AMS = r"""\ltimes \rtimes \boxplus \boxtimes \leqslant \geqslant \lesssim \gtrsim \nmid \triangleq \subsetneq \supsetneq \rightrightarrows
    \twoheadrightarrow \rightsquigarrow \curvearrowright \nexists \varnothing \therefore \because \complement \square \checkmark""".split()
_AMSMATH = r"\iint \iiint \dotsc \dotsb \lvert \rvert \lVert \rVert \dfrac \tfrac \text \operatorname \binom \boldsymbol \implies".split()
PACKAGE = {**dict.fromkeys(_AMS, "amssymb"), **dict.fromkeys(_AMSMATH, "amsmath"), r"\degree": "gensymb", r"\mathbb": "amssymb", r"\mathfrak": "amssymb", r"\bm": "bm",
           r"\mathscr": "mathrsfs"}
_REV: dict[str, str] = {}
for _k, _v in CHAR.items():
    _REV.setdefault(_v, _k)
FROM_CHAR = {k: v for k, v in _REV.items() if not k.isascii()}
FROM_CHAR.update({"−": "-", "·": r"\cdot", "⋅": r"\cdot", "∗": "*", "⁢": "", "⁡": "", "⁣": "", "⁤": "", "ⅆ": r"\mathrm{d}", "ⅇ": r"\mathrm{e}", "ⅈ": r"\mathrm{i}", "∅": r"\emptyset",
                  "→": r"\to", "∧": r"\wedge", "∨": r"\vee", "\u00a0": " ", "′": "'", "″": "''", "ℝ": r"\mathbb{R}", "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}", "ℚ": r"\mathbb{Q}",
                  "ℂ": r"\mathbb{C}", "†": r"\dagger", "‡": r"\ddagger", "←": r"\leftarrow", "…": r"\ldots", "≤": r"\leq", "≥": r"\geq", "≠": r"\neq", "¬": r"\neg", "¯": r"\bar", "ˆ": r"\hat"})
ACCENTS = {r"\hat": "^", r"\bar": "¯", r"\vec": "→", r"\dot": "˙", r"\ddot": "¨", r"\tilde": "~", r"\widehat": "^", r"\widetilde": "~", r"\overline": "‾",
           r"\underline": "_", r"\check": "ˇ", r"\breve": "˘", r"\acute": "´", r"\grave": "`", r"\mathring": "˚", r"\overrightarrow": "→"}
ALPHABETS = {r"\mathbf", r"\mathrm", r"\mathit", r"\mathsf", r"\mathtt", r"\mathcal", r"\mathbb", r"\mathfrak", r"\mathscr", r"\boldsymbol", r"\bm", r"\operatorname"}
TEXTS = {r"\text", r"\textrm", r"\textbf", r"\textit", r"\mbox", r"\textnormal", r"\textsf", r"\texttt"}
