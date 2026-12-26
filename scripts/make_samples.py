"""Creates the sample manuscripts. All results in them are synthetic."""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[1] / "samples"


def vector_pdf(path, curves, w=240, h=150):
    """A small line chart as real vector PDF."""
    ops = ["0.6 w 30 25 m 30 %d l S 30 25 m %d 25 l S" % (h - 10, w - 10)]
    cols = ["0.12 0.33 0.65", "0.80 0.30 0.13", "0.15 0.50 0.25"]
    for k, f in enumerate(curves):
        pts = [(30 + i * (w - 45) / 60, 25 + f(i / 60) * (h - 45)) for i in range(61)]
        ops.append(f"{cols[k % 3]} RG 1.4 w " + " ".join(f"{x:.2f} {y:.2f} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(pts)) + " S")
    ops.append("BT /F1 8 Tf 0 g 110 8 Td (Iteration) Tj ET")
    body = "\n".join(ops).encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {w} {h}]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>".encode(),
            b"<</Length %d>>stream\n" % len(body) + body + b"\nendstream", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, off = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        off.append(len(out))
        out += b"%d 0 obj" % i + o + b"endobj\n"
    x = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in off)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x)


def raster(path, w, h, seed, dpi=300):
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    for y in range(0, h, 8):
        for x in range(0, w, 8):
            v = 0.5 + 0.5 * math.sin((x * (seed + 2) / w + y * seed / h) * 6.0) * math.cos(y * 5 / h)
            d.rectangle([x, y, x + 8, y + 8], fill=(int(40 + 180 * v), int(70 + 120 * v), int(160 - 90 * v)))
    d.rectangle([0, 0, w - 1, h - 1], outline="black", width=4)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, dpi=(dpi, dpi))


BIB = r"""@article{shannon1948,
  author  = {Shannon, Claude E.},
  title   = {A Mathematical Theory of Communication},
  journal = {Bell System Technical Journal},
  year    = {1948}, volume = {27}, number = {3}, pages = {379--423},
  doi     = {10.1002/j.1538-7305.1948.tb01338.x}
}
@article{kalman1960,
  author  = {Kalman, Rudolf E.},
  title   = {A New Approach to Linear Filtering and Prediction Problems},
  journal = {Journal of Basic Engineering},
  year    = {1960}, volume = {82}, number = {1}, pages = {35--45},
  doi     = {10.1115/1.3662552}
}
@article{dijkstra1959,
  author  = {Dijkstra, Edsger W.},
  title   = {A Note on Two Problems in Connexion with Graphs},
  journal = {Numerische Mathematik},
  year    = {1959}, volume = {1}, pages = {269--271},
  doi     = {10.1007/BF01386390}
}
@article{metropolis1953,
  author  = {Metropolis, Nicholas and Rosenbluth, Arianna W. and Rosenbluth, Marshall N. and Teller, Augusta H. and Teller, Edward},
  title   = {Equation of State Calculations by Fast Computing Machines},
  journal = {The Journal of Chemical Physics},
  year    = {1953}, volume = {21}, number = {6}, pages = {1087--1092},
  doi     = {10.1063/1.1699114}
}
@article{cooley1965,
  author  = {Cooley, James W. and Tukey, John W.},
  title   = {An Algorithm for the Machine Calculation of Complex {Fourier} Series},
  journal = {Mathematics of Computation},
  year    = {1965}, volume = {19}, number = {90}, pages = {297--301},
  doi     = {10.1090/S0025-5718-1965-0178586-1}
}
@article{hochreiter1997,
  author  = {Hochreiter, Sepp and Schmidhuber, J{\"u}rgen},
  title   = {Long Short-Term Memory},
  journal = {Neural Computation},
  year    = {1997}, volume = {9}, number = {8}, pages = {1735--1780},
  doi     = {10.1162/neco.1997.9.8.1735}
}
@article{lecun2015,
  author  = {LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  title   = {Deep Learning},
  journal = {Nature},
  year    = {2015}, volume = {521}, pages = {436--444},
  doi     = {10.1038/nature14539}
}
@book{lamport1994,
  author    = {Lamport, Leslie},
  title     = {{\LaTeX}: A Document Preparation System},
  publisher = {Addison-Wesley},
  edition   = {2nd},
  year      = {1994}
}
@article{rivest1978,
  author  = {Rivest, Ronald L. and Shamir, Adi and Adleman, Leonard},
  title   = {A Method for Obtaining Digital Signatures and Public-Key Cryptosystems},
  journal = {Communications of the ACM},
  year    = {1978}, volume = {21}, number = {2}, pages = {120--126},
  doi     = {10.1145/359340.359342}
}
"""

IEEE_MAIN = r"""%% Sample manuscript for LaTeX Journal Editor. The study, authors and numbers are synthetic.
\documentclass[journal]{IEEEtran}

\usepackage{cite}
\usepackage{amsmath,amssymb,amsfonts,amsthm}
\usepackage{graphicx}
\usepackage[caption=false,font=footnotesize]{subfig}
\usepackage{booktabs}
\usepackage{multirow}
\usepackage{algorithm}
\usepackage{algpseudocode}
\usepackage{siunitx}
\usepackage{xcolor}
\usepackage{hyperref}
\graphicspath{{figures/}}

% author macros
\newcommand{\vect}[1]{\boldsymbol{#1}}
\newcommand{\Real}{\mathbb{R}}
\DeclareMathOperator*{\argmin}{arg\,min}
\def\ie{\emph{i.e.}}
\newcommand{\be}{\begin{equation}}
\newcommand{\ee}{\end{equation}}
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}[theorem]{Lemma}

\begin{document}

\title{Adaptive Step Selection for Noisy Gradient Estimation: A Synthetic Benchmark Study}

\author{Alex~Sample,~\IEEEmembership{Member,~IEEE,}
        Bo~M\"uster,
        and~Chlo\'e~Exemple,~\IEEEmembership{Senior~Member,~IEEE}%
\thanks{Manuscript received January 5, 2026; revised March 9, 2026.
This work was supported by the Example Science Fund under Grant ESF-2026-001. \emph{(Corresponding author: Alex Sample.)}}%
\thanks{A. Sample and B. M\"uster are with the Department of Electrical Engineering, Example University, 12345 Sampleton, Germany (e-mail: alex.sample@example.edu; bo.muester@example.edu).}%
\thanks{C. Exemple is with the Institute of Applied Mathematics, Universit\'e Exemple, 75000 Paris, France (e-mail: chloe.exemple@example.org).}}

\markboth{Journal of Sample Manuscripts,~Vol.~1, No.~1, January~2026}%
{Sample \MakeLowercase{\textit{et al.}}: Adaptive Step Selection}

\maketitle

\begin{abstract}
We study step selection for gradient estimates that are corrupted by noise with variance $\sigma^2$. The proposed rule lowers the median error by 18.4\% on a synthetic benchmark of 240 problems, while it needs only $\mathcal{O}(n\log n)$ operations. All data in this sample manuscript are synthetic.
\end{abstract}

\begin{IEEEkeywords}
Gradient estimation, step selection, noise, synthetic benchmark.
\end{IEEEkeywords}

\section{Introduction}
\label{sec:intro}
\IEEEPARstart{N}{oisy} gradients appear in filtering~\cite{kalman1960}, communication~\cite{shannon1948} and learning~\cite{lecun2015,hochreiter1997}. A step that is too large amplifies noise, \ie{} the estimate diverges; a step that is too small wastes evaluations~\cite{metropolis1953}. Section~\ref{sec:method} describes the method and Section~\ref{sec:results} the results.

The contributions of this paper are:
\begin{itemize}
  \item a step rule that depends on two measurable quantities only;
  \item a proof of convergence (Theorem~\ref{thm:main});
  \item a benchmark with 240 synthetic problems, see Table~\ref{tab:main}.
\end{itemize}

\input{sections/method}
\input{sections/results}

\section{Conclusion}
The rule in~\eqref{eq:rule} is simple and robust. Future work will consider correlated noise with $\rho > 0.5$.

\appendices
\section{Proof of Theorem~\ref{thm:main}}
\label{app:proof}
Insert~\eqref{eq:rule} into~\eqref{eq:model} and take expectations:
\begin{equation}
  \mathbb{E}\left[\lVert \vect{x}_{k+1}-\vect{x}^\star\rVert^2\right] \le \left(1-\frac{\mu}{2L}\right)\mathbb{E}\left[\lVert \vect{x}_{k}-\vect{x}^\star\rVert^2\right].
  \label{eq:proof}
\end{equation}
Repeated use of~\eqref{eq:proof} gives the claim.

\section{Benchmark Parameters}
All problems use $n \in \{16, 64, 256\}$ and seeds 1--80.

\section*{Acknowledgment}
The authors thank the Example Computing Center for 1200 core hours.

\bibliographystyle{IEEEtran}
\bibliography{references}

\begin{IEEEbiographynophoto}{Alex Sample}
is a fictional author who studies noisy sample data at Example University.
\end{IEEEbiographynophoto}
\begin{IEEEbiographynophoto}{Bo M\"uster}
is a fictional author of test documents.
\end{IEEEbiographynophoto}

\end{document}
"""

METHOD = r"""\section{Method}
\label{sec:method}
\subsection{Model}
Let $f:\Real^n\to\Real$ be $L$-smooth and $\mu$-strongly convex. We observe
\be\label{eq:model}
  \vect{g}_k = \nabla f(\vect{x}_k) + \vect{\eta}_k, \qquad \vect{\eta}_k \sim \mathcal{N}(\vect{0}, \sigma^2 \vect{I}).
\ee
The step is chosen as
\begin{equation}
  \alpha_k = \argmin_{\alpha \ge 0} \; \frac{L\alpha^2}{2}\left(\lVert\vect{g}_k\rVert^2 + n\sigma^2\right) - \alpha \lVert\vect{g}_k\rVert^2 .
  \label{eq:rule}
\end{equation}

\begin{theorem}\label{thm:main}
If $\alpha_k$ follows~\eqref{eq:rule}, then $\vect{x}_k$ converges linearly to a ball of radius $\sigma\sqrt{n/\mu L}$.
\end{theorem}
\begin{IEEEproof}
See Appendix~\ref{app:proof}.
\end{IEEEproof}

\subsection{Moments}
The first two moments satisfy
\begin{IEEEeqnarray}{rCl}
  \mathbb{E}[\vect{g}_k] & = & \nabla f(\vect{x}_k), \label{eq:m1}\\
  \operatorname{Var}[\vect{g}_k] & = & \sigma^2 \vect{I}. \label{eq:m2}
\end{IEEEeqnarray}
In matrix form,
\begin{align}
  \vect{A} &= \begin{bmatrix} 1 & 0.25 \\ 0.25 & 2 \end{bmatrix}, &
  \det \vect{A} &= 1.9375, \nonumber\\
  \int_0^1 e^{-t^2}\,dt &\approx 0.7468. \label{eq:int}
\end{align}

\begin{algorithm}[t]
\caption{Adaptive step selection}
\label{alg:step}
\begin{algorithmic}[1]
\Require initial point $\vect{x}_0$, noise level $\sigma$
\For{$k = 0, 1, \dots, K-1$}
  \State measure $\vect{g}_k$
  \State $\alpha_k \gets \lVert\vect{g}_k\rVert^2 / \bigl(L(\lVert\vect{g}_k\rVert^2+n\sigma^2)\bigr)$ \Comment{closed form of~\eqref{eq:rule}}
  \State $\vect{x}_{k+1} \gets \vect{x}_k - \alpha_k \vect{g}_k$
\EndFor
\end{algorithmic}
\end{algorithm}
Algorithm~\ref{alg:step} costs one gradient per step. The transform step uses the fast algorithm of~\cite{cooley1965}.
"""

RESULTS = r"""\section{Results}
\label{sec:results}
Fig.~\ref{fig:conv} shows convergence and Fig.~\ref{fig:maps} two error maps. The sampling rate was \SI{2.5}{\kilo\hertz}.

\begin{figure}[t]
  \centering
  \includegraphics[width=\columnwidth]{convergence}
  \caption{Median error over 240 problems. The proposed rule reaches $10^{-3}$ first.}
  \label{fig:conv}
\end{figure}

\begin{figure*}[t]
  \centering
  \subfloat[Fixed step]{\includegraphics[width=0.45\textwidth]{map_fixed.png}\label{fig:maps:a}}
  \hfil
  \subfloat[Adaptive step]{\includegraphics[width=0.45\textwidth]{map_adaptive.png}\label{fig:maps:b}}
  \caption{Error maps for (a) a fixed step and (b) the adaptive step.}
  \label{fig:maps}
\end{figure*}

\begin{table}[t]
  \caption{Median Error by Dimension (Synthetic Data)}
  \label{tab:main}
  \centering
  \begin{tabular}{@{}llrrr@{}}
    \toprule
    \multirow{2}{*}{Noise} & \multirow{2}{*}{Rule} & \multicolumn{3}{c}{Dimension $n$} \\
    \cmidrule(l){3-5}
     & & 16 & 64 & 256 \\
    \midrule
    \multirow{2}{*}{Low}  & Fixed    & 0.0412 & 0.0533 & 0.0718 \\
                          & Adaptive & \textbf{0.0339} & \textbf{0.0431} & \textbf{0.0586} \\
    \midrule
    \multirow{2}{*}{High} & Fixed    & 0.1290 & 0.1675 & 0.2204 \\
                          & Adaptive & \textbf{0.1052} & \textbf{0.1367} & \textbf{0.1798} \\
    \bottomrule
  \end{tabular}
\end{table}

\begin{table*}[t]
  \caption{Run Time in Milliseconds for Eight Solver Settings (Synthetic Data)}
  \label{tab:time}
  \centering
  \begin{tabular}{lrrrrrrrr}
    \toprule
    Rule & S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 \\
    \midrule
    Fixed    & 1.20 & 1.31 & 1.45 & 1.62 & 1.88 & 2.05 & 2.31 & 2.77 \\
    Adaptive & 1.22 & 1.34 & 1.49 & 1.66 & 1.93 & 2.11 & 2.38 & 2.86 \\
    Overhead & 1.7\% & 2.3\% & 2.8\% & 2.5\% & 2.7\% & 2.9\% & 3.0\% & 3.2\% \\
    \bottomrule
  \end{tabular}
\end{table*}

The gain in Table~\ref{tab:main} is 17.7\% to 19.1\%. Table~\ref{tab:time} shows an overhead below 3.5\%\footnote{Measured on synthetic workloads.}. Shortest paths were computed as in~\cite{dijkstra1959}, and keys as in~\cite{rivest1978}.
"""

ELS_MAIN = r"""%% Sample manuscript for LaTeX Journal Editor. The study, authors and numbers are synthetic.
\documentclass[preprint,12pt,authoryear]{elsarticle}

\usepackage{amsmath,amssymb}
\usepackage{graphicx}
\usepackage{subcaption}
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage[ruled,vlined]{algorithm2e}
\usepackage{lineno}
\usepackage{hyperref}

\newcommand{\Tin}{T_{\mathrm{in}}}
\newcommand{\degC}{\ensuremath{^{\circ}\mathrm{C}}}

\journal{Applied Thermal Sample Letters}

\begin{document}

\begin{frontmatter}

\title{Heat loss in layered walls: a synthetic data study\tnoteref{t1}}
\tnotetext[t1]{All data in this sample manuscript are synthetic.}

\author[inst1]{Dana Beispiel\corref{cor1}}
\ead{dana.beispiel@example.edu}
\author[inst1,inst2]{Emil \L ukasz}
\ead{emil@example.org}
\author[inst2]{Fay O'Sample}

\cortext[cor1]{Corresponding author}

\affiliation[inst1]{organization={Department of Civil Engineering, Example University},
            addressline={1 Sample Street},
            city={Sampleton},
            postcode={12345},
            country={Germany}}
\affiliation[inst2]{organization={Example Institute for Buildings},
            city={Oslo},
            country={Norway}}

\begin{abstract}
A model for heat loss in layered walls is fitted to 96 synthetic test walls. The mean absolute error is 0.37~W/m$^2$, which is 22\% lower than that of the single-layer model.
\end{abstract}

\begin{graphicalabstract}
\includegraphics[width=0.8\textwidth]{figs/profile.pdf}
\end{graphicalabstract}

\begin{highlights}
\item A layered model is fitted to 96 synthetic walls.
\item The mean absolute error falls by 22\%.
\end{highlights}

\begin{keyword}
heat transfer \sep layered walls \sep synthetic data \sep building physics
\end{keyword}

\end{frontmatter}

\linenumbers

\section{Introduction}
\label{sec:intro}
Heat loss through walls has been modelled with filters \citep{kalman1960} and with sampling methods \citep[see][p.~1088]{metropolis1953}. \citet{shannon1948} gives the information limit that we use in Section~\ref{sec:model}. Learning methods \citep{lecun2015,hochreiter1997} need more data than is available here.

\section{Model}
\label{sec:model}
The flux through $m$ layers is
\begin{equation}
  q = \frac{\Tin - T_{\mathrm{out}}}{R_{\mathrm{si}} + \sum_{j=1}^{m} d_j/\lambda_j + R_{\mathrm{se}}},
  \label{eq:flux}
\end{equation}
with $R_{\mathrm{si}} = 0.13$ and $R_{\mathrm{se}} = 0.04$. The transient case follows
\begin{align}
  \rho c \frac{\partial T}{\partial t} &= \frac{\partial}{\partial x}\left(\lambda \frac{\partial T}{\partial x}\right), \label{eq:heat}\\
  T(0,t) &= \Tin, \quad T(L,t) = T_{\mathrm{out}}. \nonumber
\end{align}

\begin{algorithm}
\caption{Fit of the layered model}
\label{alg:fit}
\KwIn{measurements $q_i$, start values $\lambda_j$}
\While{change $> 10^{-6}$}{
  compute residuals from Eq.~(\ref{eq:flux})\;
  update $\lambda_j$\;
}
\end{algorithm}

\subsection{Discretisation}
\subsubsection{Grid}
The grid has 200 cells. The spectral step uses \citet{cooley1965}, and Algorithm~\ref{alg:fit} fits the parameters.

\section{Results}
\label{sec:results}

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.7\textwidth]{figs/profile.pdf}
  \caption{Temperature profiles for three walls.}
  \label{fig:profile}
\end{figure}

\begin{figure}[htbp]
  \centering
  \begin{subfigure}[b]{0.48\textwidth}
    \includegraphics[width=\textwidth]{figs/wall_a.png}
    \caption{Wall A}
    \label{fig:walls:a}
  \end{subfigure}
  \hfill
  \begin{subfigure}[b]{0.48\textwidth}
    \includegraphics[width=\textwidth]{figs/wall_b.png}
    \caption{Wall B}
    \label{fig:walls:b}
  \end{subfigure}
  \caption{Synthetic flux maps for two walls.}
  \label{fig:walls}
\end{figure}

\begin{table}[htbp]
  \centering
  \caption{Error by wall type (synthetic data).}
  \label{tab:err}
  \begin{tabular}{lrrrrr}
    \toprule
    Wall type & Walls & Single-layer MAE & Layered MAE & Max.\ error & Bias \\
    \midrule
    Brick      & 32 & 0.51 & 0.39 & 1.42 & $-0.03$ \\
    Timber     & 32 & 0.44 & 0.35 & 1.18 & 0.02 \\
    Concrete   & 32 & 0.47 & 0.37 & 1.29 & $-0.01$ \\
    \bottomrule
  \end{tabular}
\end{table}

\begin{table}[htbp]
  \centering
  \caption{Layer properties used in the study.}
  \label{tab:layers}
  \begin{tabularx}{\textwidth}{lXr}
    \toprule
    Layer & Description & $\lambda$ (W/mK) \\
    \midrule
    Plaster & Interior gypsum plaster, 12.5~mm & 0.25 \\
    Insulation & Mineral wool between studs, 160~mm & 0.035 \\
    \bottomrule
  \end{tabularx}
\end{table}

Table~\ref{tab:err} shows the largest gain for brick (23.5\%). Figs.~\ref{fig:profile} and~\ref{fig:walls} agree at 20\,\degC.

\section{Conclusions}
The layered model of Eq.~\eqref{eq:flux} is accurate enough for screening.

\section*{CRediT authorship contribution statement}
\textbf{Dana Beispiel:} Conceptualization, Writing -- original draft. \textbf{Emil \L ukasz:} Software, Validation. \textbf{Fay O'Sample:} Supervision.

\section*{Declaration of competing interest}
The authors declare that they have no known competing financial interests.

\section*{Data availability}
The synthetic data are included with this sample.

\section*{Acknowledgements}
This work was funded by the Example Building Council, grant EBC-77.

\appendix
\section{Grid study}
\label{app:grid}
Halving the grid changes $q$ by less than 0.2\%:
\begin{equation}
  \frac{|q_{200}-q_{400}|}{q_{400}} = 0.0017 .
\end{equation}

\bibliographystyle{elsarticle-harv}
\bibliography{refs}

\end{document}
"""

if __name__ == "__main__":
    a = ROOT / "ieee-journal"
    (a / "sections").mkdir(parents=True, exist_ok=True)
    (a / "main.tex").write_text(IEEE_MAIN, "utf-8", newline="\n")
    (a / "sections/method.tex").write_text(METHOD, "utf-8", newline="\n")
    (a / "sections/results.tex").write_text(RESULTS, "utf-8", newline="\n")
    (a / "references.bib").write_text(BIB, "utf-8", newline="\n")
    vector_pdf(a / "figures/convergence.pdf", [lambda t: math.exp(-3 * t), lambda t: math.exp(-1.6 * t)])
    raster(a / "figures/map_fixed.png", 1100, 700, 1)
    raster(a / "figures/map_adaptive.png", 1100, 700, 3)
    b = ROOT / "elsevier-article"
    b.mkdir(parents=True, exist_ok=True)
    (b / "manuscript.tex").write_text(ELS_MAIN, "utf-8", newline="\n")
    (b / "refs.bib").write_text(BIB, "utf-8", newline="\n")
    vector_pdf(b / "figs/profile.pdf", [lambda t: 1 - 0.8 * t, lambda t: 1 - 0.8 * t**2, lambda t: 1 - 0.8 * t**0.5])
    raster(b / "figs/wall_a.png", 1000, 700, 2)
    raster(b / "figs/wall_b.png", 1000, 700, 4)
    print("samples written to", ROOT)
