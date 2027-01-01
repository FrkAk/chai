// A finished paper as it is seen: the page of its PDF, its text, or what
// software reads in the PDF. All of it is the paper's own words: plain text.
import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { PickOne } from "../../ui/Choice";
import { CopyButton } from "../../ui/Paper";
import { Over } from "../../ui/Over";
import { Trouble } from "../../ui/Trouble";
import { cx } from "../../ui/cx";
import { showsPdf } from "../../ui/files";
import { inert } from "../../ui/format";
import type { RevisionDetail } from "../applications/data";
import { Download } from "./Download";
import { KIND_LABEL, later, pdfOf, type Kind, type StoredFile } from "./papers";

/** A page of a PDF, with the shape of the page. Another page needs a new one. */
function Page({
  file,
  name,
  page,
}: {
  file: StoredFile;
  name: string;
  /** A picture only: its viewer would take the focus and the keys of the desk. */
  page?: number;
}) {
  const [drawn, setDrawn] = useState(false);
  if (!showsPdf())
    return (
      <>
        <Trouble short="This PDF cannot be shown here.">
          <br />
          Download it to look at it.
        </Trouble>
        <Download file={file} of={name} />
      </>
    );
  // Leave a possible error or password dialog to “Show it large”.
  if (page && !file.pdf_pages) return "Chai could not read this PDF.";
  return (
    <div className="ch-paper desk-file">
      <div className="desk-page">
        <object
          className={cx(
            !drawn && "desk-opening",
            !!page && page > 1 && page === file.pdf_pages && "desk-last",
          )}
          // Chrome's viewer is dark for a moment after it says it has loaded.
          onLoad={() => setTimeout(() => setDrawn(true), 300)}
          data={`${file.url}#toolbar=0&navpanes=0&view=FitH${page ? `&page=${page}` : ""}`}
          type="application/pdf"
          aria-label={`${name} PDF`}
          inert={!!page}
        />
      </div>
    </div>
  );
}

/**
 * The page of a PDF, and the way to a size at which it can be read: the button
 * below it, or a press anywhere on the page.
 */
export function SmallPage({ file, name }: { file: StoredFile; name: string }) {
  const [large, setLarge] = useState(false);
  const [page, setPage] = useState(1);
  // iOS can show a still of the first page even when it reports a PDF viewer.
  const ios =
    /iPhone|iPad|iPod/.test(navigator.platform) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const pages = ios ? 0 : (file.pdf_pages ?? 0);
  const other = page === 1 ? 2 : 1;
  const label = `Show it large: ${name}`;
  return (
    <>
      <div className="stack s desk-small">
        <Page key={page} file={file} name={name} page={page} />
        {showsPdf() && (
          <div className="ch-acts">
            {pages > 1 && (
              <>
                <span role="status" aria-atomic="true">
                  Page {page} of {pages}
                </span>
                {pages === 2 ? (
                  <TextButton onClick={() => setPage(other)}>
                    Show page {other}
                  </TextButton>
                ) : (
                  <>
                    <TextButton
                      aria-disabled={page === 1}
                      onClick={() => setPage(Math.max(1, page - 1))}
                    >
                      Page before
                    </TextButton>
                    <TextButton
                      aria-disabled={page === pages}
                      onClick={() => setPage(Math.min(pages, page + 1))}
                    >
                      Next page
                    </TextButton>
                  </>
                )}
              </>
            )}
            {!ios && (
              <Button
                className="desk-large no-phone"
                aria-label={label}
                onClick={() => setLarge(true)}
              >
                Show it large
              </Button>
            )}
            <a
              className={cx("ch-btn desk-large", !ios && "only-phone")}
              aria-label={label}
              href={file.url}
              target="_blank"
              rel="noreferrer"
            >
              Show it large
            </a>
          </div>
        )}
      </div>
      {large && (
        <Over title={name} size="wide" onClose={() => setLarge(false)}>
          <Page file={file} name={`${name}, large`} />
        </Over>
      )}
    </>
  );
}

/** The text read from the paper or its source. */
function Words({
  text,
  name,
  cut,
}: {
  text: string;
  name: string;
  cut?: boolean;
}) {
  return (
    <div className="ch-paper desk-text" role="group" aria-label={name}>
      {cut && (
        <p>
          <strong>Only the first part is shown.</strong>
        </p>
      )}
      {text ? inert(text) : "There is no text in this version."}
    </div>
  );
}

export type View = "pdf" | "text" | "software";

/** One version of a paper, seen as the person picks it. */
export function Shown({
  sent,
  paper,
  kind,
  view,
  onView,
}: {
  paper: RevisionDetail;
  sent?: string | null;
  kind: Kind;
  /** What is seen, where the desk says so. */
  view?: View;
  onView?: (view: View) => void;
}) {
  const [own, setOwn] = useState<View | null>(null);
  const pdf = pdfOf(paper);
  const name = KIND_LABEL[kind];
  const options = [
    pdf && { value: "pdf", label: "PDF" },
    paper.text && { value: "text", label: "Text" },
    paper.pdf_text && { value: "software", label: "As software reads it" },
  ].filter(Boolean) as { value: View; label: string }[];
  // A browser without a viewer starts with what it can show.
  const first = options.find(({ value }) => value !== "pdf" || showsPdf());
  const picked = view ?? own ?? first?.value;
  const shown = options.find(({ value }) => value === picked) ?? options[0];
  return (
    <>
      {(options.length > 1 || paper.copy_text) && (
        <div className="ch-row wrap">
          {options.length > 1 && (
            <PickOne
              label={`Show the ${name} as`}
              options={options}
              value={shown.value}
              onChange={onView ?? setOwn}
            />
          )}
          {paper.copy_text && (
            <CopyButton key={paper.id} text={paper.copy_text}>
              Copy as text
            </CopyButton>
          )}
        </div>
      )}
      {shown?.value === "pdf" ? (
        <SmallPage
          key={pdf!.id}
          file={pdf!}
          name={`${name}, version ${paper.revision_number}${later(paper, sent)}`}
        />
      ) : (
        <Words
          name={`${shown?.label ?? "Text"}: ${name}`}
          text={
            (shown?.value === "software" ? paper.pdf_text!.text : paper.text) ??
            ""
          }
          cut={shown?.value === "software" && paper.pdf_text!.cut}
        />
      )}
    </>
  );
}
