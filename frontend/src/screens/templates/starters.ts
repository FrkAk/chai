// The example templates a new workspace starts from: copies of
// examples/cv.tex and examples/letter.tex (tests/templates.test.mjs keeps
// them equal). Small enough to ship with the screen.
import type { NewTemplate } from "../../query/templates";

/** What a program that writes with the look goes by. */
const GUIDANCE =
  "Take every statement from the checked facts of my profile, and choose them for the job ad.";

export const EXAMPLE_CV: NewTemplate = {
  name: "Example CV",
  kind: "cv",
  is_default: false,
  guidance: GUIDANCE,
  rules: { max_pages: 1, engine: "tectonic" },
  tex: `\\documentclass[10pt,a4paper]{article}
\\usepackage[margin=1.7cm]{geometry}
\\usepackage[T1]{fontenc}
\\usepackage{hyperref}
\\usepackage{iftex}
\\ifpdftex % pdfTeX only: searchable ligatures; Tectonic and XeTeX skip it
  \\input{glyphtounicode}
  \\pdfgentounicode=1
\\fi
\\pagestyle{empty}
\\setlength{\\parindent}{0pt}
\\begin{document}
{\\LARGE Alex Example}\\\\[3pt]
Your job \\hfill alex@example.test\\\\
\\href{https://example.test}{example.test}
\\section*{Profile}
Write here in two sentences who you are and what you are good at.
\\section*{Experience}
\\textbf{Your job --- Where you work} \\hfill 2021--present
\\begin{itemize}
  \\item Write what you do there, one thing on each line.
  \\item Say what came of it, with a number if you have one.
\\end{itemize}
\\section*{Education}
\\textbf{What you learned --- Where you learned it} \\hfill 2018--2021
\\section*{Skills}
Write here what you can do and which languages you speak.
\\end{document}
`,
};

export const EXAMPLE_LETTER: NewTemplate = {
  name: "Example letter",
  kind: "letter",
  is_default: false,
  guidance: GUIDANCE,
  rules: { max_pages: 1, engine: "tectonic" },
  tex: `\\documentclass[11pt,a4paper]{article}
\\usepackage[margin=2.2cm]{geometry}
\\usepackage[T1]{fontenc}
\\usepackage{iftex}
\\ifpdftex % pdfTeX only: searchable ligatures; Tectonic and XeTeX skip it
  \\input{glyphtounicode}
  \\pdfgentounicode=1
\\fi
\\pagestyle{empty}
\\setlength{\\parindent}{0pt}
\\setlength{\\parskip}{0.8em}
\\begin{document}
{\\large Alex Example}\\\\
alex@example.test
\\bigskip
Dear Hiring Team,

Write here why you want this job, with one example from your work.

Thank you for your consideration.

Alex Example
\\end{document}
`,
};
