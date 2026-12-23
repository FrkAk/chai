// Files: which ones a drop takes, their size and PDFs. Free of React so it
// can be tested.

export interface FileRule {
  /** The kinds it takes, as file endings: [".pdf"]. */
  kinds: string[];
  /** The largest file, in MB. */
  limit: number;
}

const MB = 1024 * 1024;

/** Why a file is refused and what helps, or null if it can be added. */
export function refusal(
  file: { name: string; size: number },
  { kinds, limit }: FileRule,
) {
  const words = kinds.map((kind) => kind.slice(1).toUpperCase()).join(" or ");
  if (!kinds.some((kind) => file.name.toLowerCase().endsWith(kind)))
    return {
      what: `${file.name} is not a ${words}.`,
      help: `Choose a ${words}.`,
    };
  if (!file.size)
    return { what: `${file.name} is empty.`, help: "Choose another file." };
  if (file.size > limit * MB)
    return {
      what: `${file.name} is too big: ${Math.ceil(file.size / MB)} MB.`,
      help: `The limit is ${limit} MB.`,
    };
  return null;
}

/** "1.2 MB", or "340 kB" for a small file. */
export const fileSize = (bytes: number) =>
  bytes >= MB
    ? `${(bytes / MB).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} kB`;

export const isPdf = (file: { name: string; media_type: string }) =>
  file.media_type === "application/pdf" || /\.pdf$/i.test(file.name);

/** Whether this browser shows a PDF in the page. Many phones open it on its own. */
export const showsPdf = () => navigator.pdfViewerEnabled !== false;
