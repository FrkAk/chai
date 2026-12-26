import { useState } from "react";
import type { Schema } from "../../api/client";
import { isConflict } from "../../query/mutation";
import { invalidate, POLL_MS } from "../../query/query";
import { useWorkspaceInfo } from "../../query/workspace";
import { OldData } from "../../shell/OldData";
import { TextButton } from "../../ui/Button";
import { Input } from "../../ui/Field";
import { plural } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { Table } from "../../ui/Table";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Terms } from "../sources/Details";
import { sitesInUse } from "../sources/model";
import { useSiteTerms, useSources } from "../sources/queries";
import { useProviders, useUpdateProvider } from "./gate";
import { gateOf, HELP_LINKS, RISKS, spacing } from "./model";
import { Row } from "./Row";

const COLUMNS = [
  { label: "Job site", width: "46%" },
  { label: "Now", width: "20%" },
  { label: "Seconds between visits", width: "20%" },
  { label: "Today", width: "14%" },
];

/** One job site: how it stands, and how long chai waits between two visits. */
function Site({
  provider,
  terms,
}: {
  provider: Schema<"Provider">;
  terms?: Schema<"SiteTerms">;
}) {
  const { id, name, policy, runtime, capability } = provider;
  const { say } = useSlip();
  const update = useUpdateProvider();
  const paused = id === "arbeitsagentur" && !policy.enabled;
  const stored = Number(policy.min_interval_seconds ?? 0);
  const [typed, setTyped] = useState<string | null>(null);
  const [wrong, setWrong] = useState(false);
  /** Leaving the field keeps what is typed, if it can be right. */
  function keep() {
    if (typed === null || update.isPending) return;
    const seconds = spacing(typed);
    setWrong(seconds === null);
    if (seconds === null) return;
    if (seconds === stored) return setTyped(null);
    save(seconds);
  }
  /** Resume the site or save its interval, with the version shown. */
  function save(seconds?: number) {
    update.mutate(
      {
        id,
        expected_version: provider.version,
        ...(seconds === undefined
          ? { enabled: true }
          : { min_interval_seconds: seconds }),
      },
      {
        onSuccess: () => {
          setTyped(null);
          if (seconds === undefined)
            return say({ text: `${name} is on again.` });
          say({
            text: (
              <>
                Chai waits {plural(seconds, "second")} between visits to{" "}
                <strong>{name}</strong>.
              </>
            ),
          });
        },
        onError: (error) => {
          setTyped(null);
          if (isConflict(error)) void invalidate(["providers"]);
          say({
            text: isConflict(error)
              ? `${name} was changed in another window. This is how it is now.`
              : error.message,
            stays: "refused",
          });
        },
      },
    );
  }
  return (
    <tr>
      <th scope="row">
        {name}
        {terms && (
          <>
            <br />
            <span className="rules">
              {RISKS[id] ?? terms.note}
              {terms.url && (
                <>
                  {" "}
                  <Terms site={{ name, url: terms.url }} />
                </>
              )}
            </span>
          </>
        )}
      </th>
      <td>
        {(paused && runtime.last_error) || gateOf(provider)}{" "}
        {paused && (
          <TextButton
            busy={
              update.isPending &&
              (update.variables.enabled ? "Resuming" : "Saving")
            }
            onClick={() => save()}
          >
            Resume
          </TextButton>
        )}
      </td>
      <td>
        <Input
          className="y"
          inputMode="decimal"
          aria-label={`Seconds for ${name}`}
          aria-invalid={wrong || undefined}
          aria-describedby={wrong ? `${id}-wrong` : undefined}
          value={typed ?? String(stored)}
          disabled={capability.supported === false}
          onChange={({ target }) => {
            setTyped(target.value);
            setWrong(false);
          }}
          onBlur={keep}
          onKeyDown={(event) => {
            if (event.key === "Enter") keep();
            if (event.key !== "Escape") return;
            setTyped(null);
            setWrong(false);
          }}
        />
        {wrong && (
          <strong role="alert" id={`${id}-wrong`}>
            {" "}
            A number from 0 to 3600.
          </strong>
        )}
      </td>
      <td>{plural(Number(runtime.requests_day ?? 0), "visit")}</td>
    </tr>
  );
}

/** The job sites that the sources use. */
function Visits() {
  const providers = useProviders(true, POLL_MS);
  const sources = useSources();
  const terms = useSiteTerms();
  const reads = [providers, sources];
  if (!providers.data || !sources.data)
    return reads.some((read) => read.isError) ? (
      <Trouble
        title="Could not load the job sites"
        onRetry={() => reads.forEach((read) => void read.refetch())}
        trying={reads.some((read) => read.isFetching)}
      >
        Chai did not answer. It goes on waiting between visits as before.
      </Trouble>
    ) : (
      <Waiting>Loading the job sites.</Waiting>
    );
  const used = sitesInUse(sources.data.items);
  const sites = providers.data.filter(
    ({ id, capability, policy }) =>
      capability.kind === "preview" ||
      used.has(id) ||
      (id === "arbeitsagentur" && !policy.enabled),
  );
  return (
    <>
      <OldData reads={reads} />
      {sites.length ? (
        <Table label="Job sites" columns={COLUMNS}>
          {sites.map((provider) => (
            <Site
              key={provider.id}
              provider={provider}
              terms={terms.find(({ site }) => site === provider.id)}
            />
          ))}
        </Table>
      ) : (
        <p>No job site yet. Each one you add as a source shows up here.</p>
      )}
    </>
  );
}

/** How politely chai visits each job site, and what this chai is. */
export default function Sites() {
  const info = useWorkspaceInfo().data;
  const address = info?.origin || location.origin;
  return (
    <>
      <section className="stack" aria-labelledby="guest">
        <h2 className="ch-sign" id="guest">
          Be a good guest
        </h2>
        <p>
          Chai visits each site one at a time and waits in between. Longer is
          slower and kinder.
        </p>
        <Visits />
      </section>
      <section className="stack" aria-labelledby="this">
        <h2 className="ch-sign" id="this">
          This chai
        </h2>
        <div className="ch-rows">
          <Row control={info?.version}>Version</Row>
          <Row control={info?.schema_version}>Database</Row>
          <Row control={address.replace(/^https?:\/\//, "")}>Address</Row>
          <Row title="Stop and start">
            You can close your laptop at any time: chai goes on when you open it
            again. To stop chai, type <code>uv run chai stop</code> in its
            folder. To start it again, type <code>uv run chai</code>.
          </Row>
        </div>
        <div className="ch-acts">
          {HELP_LINKS.map((link) => (
            <a
              key={link.label}
              className="ch-link"
              href={link.href}
              target="_blank"
              rel="noreferrer"
            >
              {link.label}
            </a>
          ))}
        </div>
      </section>
    </>
  );
}
