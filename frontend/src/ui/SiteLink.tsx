import type { ComponentProps } from "react";
import { hostOf } from "./host";

/** A link to another site in a new tab. An address without a clear host gets none. */
export const SiteLink = ({
  url,
  children,
  ...rest
}: Omit<ComponentProps<"a">, "href"> & { url?: string | null }) =>
  !!url &&
  !!hostOf(url) && (
    <a
      className="ch-link"
      {...rest}
      href={url}
      target="_blank"
      rel="noreferrer noopener"
    >
      {children}
    </a>
  );

/** Name each site before the press. The other address may redirect. */
export const AdLink = ({
  job,
  ...rest
}: Omit<ComponentProps<typeof SiteLink>, "url" | "children" | "className"> & {
  job: { url: string; employer_url: string };
}) => (
  <>
    <SiteLink {...rest} url={job.url} className="ch-link any">
      Open the ad on {hostOf(job.url)}
    </SiteLink>
    <SiteLink
      url={job.employer_url}
      className="ch-link any"
      onClick={rest.onClick}
    >
      See this job on {hostOf(job.employer_url ?? "")}
    </SiteLink>
  </>
);
