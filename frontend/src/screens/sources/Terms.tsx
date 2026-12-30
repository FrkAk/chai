import type { useSiteTerms } from "./queries";

/** Where the terms of a site were read. */
export function Terms({
  site,
}: {
  site: { name: string; url?: string | null };
}) {
  return (
    <a
      className="ch-link"
      href={site.url!}
      target="_blank"
      rel="noreferrer"
      aria-label={`Their terms: ${site.name}`}
    >
      Their terms
    </a>
  );
}

/** Show the terms beside the source they apply to. */
export function TermsNotice({
  site,
}: {
  site: ReturnType<typeof useSiteTerms>[number];
}) {
  return (
    <p>
      <strong>Good to know:</strong> {site.note}{" "}
      {site.url && <Terms site={site} />}
    </p>
  );
}
