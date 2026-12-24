// What the test of a sitemap found, or why it found nothing.
import type { Schema } from "../../api/client";
import { Code } from "../../ui/Paper";

type Result = Schema<"SitemapPreviewResult">;
const headings: Record<Result["status"], string> = {
  ok: "These jobs were found",
  partial: "Only some jobs could be read",
  empty: "No job page has this path",
  denied: "The site’s robots.txt forbids these pages",
  missing: "These pages have no job, or several at once",
  unsupported: "Chai cannot read this sitemap or its pages",
  unavailable: "The job pages did not answer",
  provider_paused: "Tests of sitemaps are turned off",
  provider_interval: "Chai asked a moment ago and has to wait",
  provider_cooldown: "The site asked chai to wait",
  blocked_site: "The site’s terms forbid automatic reading",
  provider_redirect: "Chai has its own way to read this site",
  private_url: "This address is not public",
  robots_invalid: "Chai could not read the site’s robots.txt",
  robots_pacing: "The site asks for longer waits than chai can keep",
  robots_unavailable: "The site’s robots.txt did not answer",
  sitemap_denied: "The site’s robots.txt forbids this sitemap",
  sitemap_unsupported: "Chai reads only a plain XML sitemap",
  sitemap_unavailable: "The sitemap did not answer",
};
/** What to do about it, where the heading does not say it. */
const advice: Partial<Record<Result["status"], string>> = {
  empty: "Check the path of the jobs.",
  unavailable: "Try again later.",
  provider_paused: "You turn them on in Settings, Job sites and version.",
  provider_interval:
    "How long is in Settings, Job sites and version. Try again in a moment.",
  provider_redirect: "Go back and choose Follow one company.",
  robots_unavailable: "Try again later.",
  sitemap_unsupported: "Take its direct address, not a packed file or a list.",
  sitemap_unavailable: "Check the address.",
};

const counts = [
  ["eligible", "with this path"],
  ["attempted", "opened"],
  ["unchecked", "not opened"],
  ["denied", "forbidden by robots.txt"],
  ["filtered", "with another path"],
  ["rejected", "with an address chai cannot use"],
  ["missing", "without one clear job"],
  ["unavailable", "without an answer"],
  ["unsupported", "chai cannot read"],
] as const;

/** A stop may still leave useful jobs. Round retry times up to a whole second. */
export default function Results({ result }: { result: Result }) {
  const { items, status, retry_at } = result;
  const summary = counts
    .filter(([key]) => result[key])
    .map(([key, label]) => `${result[key]} ${label}`)
    .join(", ");
  return (
    <div className="stack">
      <h3 className="ch-lead">{headings[status]}</h3>
      {(advice[status] || retry_at) && (
        <p>
          {advice[status]}{" "}
          {retry_at &&
            `Test again after ${new Date(Date.parse(retry_at) + 1000).toLocaleString()}.`}
        </p>
      )}
      {summary && <p>Pages: {summary}.</p>}
      {items.length > 0 && (
        <>
          <p>Copy an address and paste it into Add a job.</p>
          <div className="ch-rows" role="list">
            {items.map(
              ({ url, title, company, location, description_complete }) => (
                <div key={url} role="listitem" className="found">
                  <strong>{title}</strong>
                  <br />
                  {[company, location].filter(Boolean).join(", ")}
                  {!description_complete && ". Its text was cut short"}
                  <Code>{url}</Code>
                </div>
              ),
            )}
          </div>
        </>
      )}
    </div>
  );
}
