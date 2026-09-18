\documentclass[aspectratio=169]{beamer}

\usepackage{graphicx}
\usepackage{amsmath}
\usepackage{xcolor}
\usepackage{booktabs}

\usetheme{default}
\setbeamertemplate{navigation symbols}{}
\setbeamertemplate{footline}{}
\setbeamertemplate{headline}{}

\definecolor{coinbaseblue}{RGB}{0,72,145}
\setbeamercolor{frametitle}{fg=coinbaseblue}
\setbeamerfont{frametitle}{size=\Large,series=\bfseries}

\newcommand{\figslide}[3]{
\begin{frame}{#1}
    \centering
    \includegraphics[width=0.96\linewidth,height=0.76\textheight,keepaspectratio]{#2}

    \vspace{0.25cm}
    {\large \textbf{#3}}
\end{frame}
}

\begin{document}

% 1
\figslide
{1. Stress Refill Needs a Control}
{controls_stress.png}
{Stressed books appear to refill faster partly because stressed states naturally mean-revert; fixed-depth recovery remains worse under stress.}

% 2
\figslide
{2. Liquidation Capacity Is Much Lower Under Stress}
{t3_capacity_A.png}
{Within a 5 bps band, stressed states support a much smaller 90\%-absorbable follow-up sell size than normal states.}

% 3
\figslide
{3. Stress Creates More Quote Churn}
{t4_decomposition_A.png}
{Stress shows both higher additions and higher cancellations; activity rises, but net usable bid liquidity initially falls much more.}

% 4
\figslide
{4. Refilled Liquidity Is Less Durable}
{t5_new_liquidity_A.png}
{Newly posted stressed bid liquidity cancels faster and is less likely to remain resting after 500--1000 ms.}

% 5
\figslide
{5. Spread Recovers Faster Than True Capacity}
{t6_spread_recovery_A.png}
{Spreads normalize quickly after large trades, but this does not imply that durable depth or liquidation capacity has recovered.}

% 6
\begin{frame}{Implications TCA Simulator}


\vspace{0.35cm}

\begin{itemize}
    \item Static visible depth can look reasonable, while effective 5 bps liquidation capacity is much lower.
    \item Market makers appear to reprice aggressively and additions and cancellations both rise under stress.
    \item Fast spread recovery should not be treated as full liquidity recovery.
    \item Simulator: Calibrate regime-specific add, cancel, execution, and order-lifetime dynamics.
    \item TCA policy: condition slice size and waiting time on current liquidity state
\end{itemize}

\end{frame}

\end{document}