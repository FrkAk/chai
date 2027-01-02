import { useState } from "react";
import { ApiError, onDevice, type Schema } from "../../api/client";
import { isConflict } from "../../query/mutation";
import { invalidate, POLL_MS } from "../../query/query";
import { useCheckUpdates, useUpdates } from "../../query/updates";
import { useWorkspaceInfo } from "../../query/workspace";
import { OldData } from "../../shell/OldData";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Switch } from "../../ui/Choice";
import { THERE } from "../../ui/computer";
import { Input } from "../../ui/Field";
import { dayOf, plural } from "../../ui/format";
import { useOffline } from "../../ui/Frame";
import { useLocalDay } from "../../ui/useLocalDay";
import { useSlip } from "../../ui/Slip";
import { Table } from "../../ui/Table";
import { Trouble, Waiting } from "../../ui/Trouble";
import { ReleaseNotes, Update, releaseWords } from "../street/Update";
import { Terms } from "../sources/Terms";
import { sitesInUse } from "../sources/model";
import { useSiteTerms, useSources } from "../sources/queries";
import { AtLogin } from "./AtLogin";
import { useProviders, useUpdateProvider } from "./gate";
import { gateOf, HELP_LINKS, moment, spacing } from "./model";
import { Row } from "./Row";

const COLUMNS = [
  { label: "Job site", width: "46%" },
  { label: "Now", width: "20%" },
  { label: "Seconds between visits", width: "20%" },
  { label: "Today", width: "14%" },
];

/** What the rules of a site mean for the person who uses chai there. */
const RISKS: Record<string, string> = {
  linkedin: "Its rules forbid automatic reading, and it may block it.",
  indeed:
    "Its rules do not allow programs to read it without permission, and it may block it.",
};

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
  const paused =
    ["arbeitsagentur", "eleman", "kariyer"].includes(id) && !policy.enabled;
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
        {id === "career_ops" && (
          <div className="rules">
            Once a day. Turn it off in{" "}
            <a href={href("reviewed")}>Reviewed sources</a>.
          </div>
        )}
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
        {id === "career_ops" ? (
          `${plural(stored, "second")} (fixed)`
        ) : (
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
        )}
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
      (["arbeitsagentur", "eleman", "kariyer"].includes(id) && !policy.enabled),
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

/** Settings keeps the offer and its progress after leaving Street. */
function Available({ data }: { data: Schema<"UpdateStatus"> }) {
  const phase = data.installation;
  if (phase && phase !== "ready" && phase !== "failed") {
    const steps = {
      preparing: "Preparing the update…",
      backup: "Saving your backup…",
      restarting: "Restarting chai…",
    };
    return <strong aria-hidden="true">{steps[phase]}</strong>;
  }
  return (
    <>
      <span>{releaseWords(data)}</span>
      <span className="ch-acts">
        <Update data={data} />
      </span>
      {phase === "ready" && (
        <span>
          Chai gets the new version from GitHub, npm and PyPI, saves a backup
          and restarts.
        </span>
      )}
    </>
  );
}

/** The last good answer and the owner's daily and one-time choices. */
function Updates() {
  const offline = useOffline();
  const today = useLocalDay();
  const read = useUpdates();
  const write = useCheckUpdates();
  const { data } = read;
  if (!data)
    return read.isError ? (
      <Trouble
        title="Could not read the update settings"
        onRetry={() => void read.refetch()}
      />
    ) : (
      <Waiting>Reading update settings</Waiting>
    );
  const error = write.error;
  const message = isConflict(error)
    ? "This setting changed elsewhere. Check the switch and try again."
    : error instanceof ApiError && error.status === 429
      ? "GitHub asked chai to wait. Try again later."
      : error
        ? "Chai did not answer. Check the setting and try again."
        : write.variables === "look" &&
            write.data?.failed &&
            write.data.checked_at === data.checked_at
          ? "Could not check GitHub. Try again later."
          : null;
  return (
    <>
      <Row
        title={<span id="daily-updates">Check for updates daily</span>}
        control={
          <Switch
            labelledBy="daily-updates"
            on={data.daily}
            disabled={offline}
            busy={write.isPending}
            onChange={(daily) =>
              write.mutate({ daily, expected_version: data.version })
            }
          />
        }
      >
        GitHub sees your IP address but gets no job search data.
      </Row>
      <Row
        wrap
        control={
          <Button
            busy={write.isPending && write.variables === "look" && "Looking"}
            disabled={
              offline || (write.isPending && write.variables !== "look")
            }
            onClick={() => write.mutate("look")}
          >
            Look now
          </Button>
        }
      >
        <div role="status" className={data.available ? "stack s" : undefined}>
          {data.available ? (
            <Available data={data} />
          ) : (
            data.current &&
            data.checked_at &&
            dayOf(data.checked_at).getTime() === today &&
            !offline &&
            !read.isError &&
            !read.failureCount &&
            !message && <strong>You have the latest version. </strong>
          )}
          {data.checked_at
            ? `Last checked ${moment(data.checked_at, true)}.`
            : "No answer yet."}
          {message && <p>{message}</p>}
        </div>
      </Row>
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
          {info && !info.demo && (
            <Row
              control={
                <span className="ch-acts">
                  {info.version} <ReleaseNotes version={info.version} />
                </span>
              }
            >
              Version
            </Row>
          )}
          <Row control={info?.schema_version}>Database</Row>
          <Row control={address.replace(/^https?:\/\//, "")}>Address</Row>
          {!onDevice && (
            <>
              <AtLogin />
              <Row title="Stop and start">
                You can close your laptop at any time: chai goes on when you
                open it again. To stop chai, type <code>uv run chai stop</code>{" "}
                in its folder{THERE}. To start it again, type{" "}
                <code>uv run chai</code>.
              </Row>
            </>
          )}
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
        {info && !info.demo && !onDevice && (
          <div className="ch-rows">
            <Updates />
          </div>
        )}
      </section>
    </>
  );
}
