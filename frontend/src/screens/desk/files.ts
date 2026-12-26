// Which files become a paper, and why another one does not. No React.
import { refusal } from "../../ui/files.ts";

const PDF = { kinds: [".pdf"], limit: 20 };
export const PDF_RULE = `One PDF, up to ${PDF.limit} MB`;
const TEX = /\.(tex|ltx)$/i;

/** The programs whose files people bring instead of a PDF, and their way out. */
const EXPORTS: [RegExp, string][] = [
  [/\.pages$/i, "In Pages, choose File, Export, PDF, then add that file."],
  [/\.docx?$/i, "In Word, choose File, Save as, PDF, then add that file."],
  [
    /\.odt$/i,
    "In LibreOffice, choose File, Export as PDF, then add that file.",
  ],
];

/** The PDF among the files that came, and its LaTeX source if it is there. */
export function sortFiles(files: File[]) {
  const source = files.find(({ name }) => TEX.test(name)) ?? null;
  const papers = files.filter((file) => file !== source);
  const no = (what: string, help: string) => ({
    pdf: null,
    source: null,
    no: { what, help },
  });
  if (papers.length > 1)
    return no("These are several papers.", "Add one at a time.");
  const [pdf] = papers;
  if (!pdf)
    return no(`${source!.name} has no PDF with it.`, "Choose both together.");
  const wrong = refusal(pdf, PDF);
  if (!wrong) return { pdf, source, no: null };
  const [, way] = EXPORTS.find(([kind]) => kind.test(pdf.name)) ?? [];
  if (way)
    return no(`${pdf.name} could not be added.`, `It is not a PDF. ${way}`);
  return no(
    wrong.what,
    wrong.what.includes("too big")
      ? `${wrong.help} Save it with smaller pictures.`
      : wrong.help,
  );
}
