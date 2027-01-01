import { hostOf } from "../../ui/host";
import { SiteLink } from "../../ui/SiteLink";
import CompanyOffer from "../sources/CompanyOffer";
import { sourceName } from "../sources/labels";
import { addedBy, addedHere } from "./opened";
import { sourceLabel, type Job } from "./model";
import { factsOf } from "./stated";

/** Pay, days and place, by the site or a check, and where the job was found. */
export default function SiteFacts({ job }: { job: Job }) {
  const site = sourceLabel(job);
  // A feed has no site to name.
  const url = site === sourceName("rss") ? "" : (job.site_url ?? "");
  const found = hostOf(url) ? (
    <SiteLink url={url} className={undefined}>
      {site}
    </SiteLink>
  ) : (
    site
  );
  const from = addedHere(job)
    ? {
        label: "Found",
        value: addedBy(job.postings[0]) || "It was added here",
      }
    : { label: "Found on", value: found };
  return (
    <>
      <dl className="ch-said facts">
        {[...factsOf(job), from].map(({ label, value }) => (
          <div className="ch-row" key={label}>
            <dt>{label}</dt>
            <dd>
              <bdi>{value}</bdi>
            </dd>
          </div>
        ))}
      </dl>
      {job.postings.some((p) => p.source_kind === "career_ops") && (
        <CompanyOffer key={job.id} job={job.id} />
      )}
    </>
  );
}
