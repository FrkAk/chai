import type { Schema } from "../../api/client";
import { TextButton } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { inert } from "../../ui/format";
import { hostOf } from "../../ui/host";
import { GoesAndStays } from "../../ui/Sheet";
import { SiteLink } from "../../ui/SiteLink";
import { Startup } from "../ai/Startup";
import { DETAILS, PROGRAMS, usesWords, type Provider } from "../ai/programs";

/** Only reported pages get links. The answer itself is always plain text. */
export function Sources({ message }: { message: Schema<"ChatMessage"> }) {
  const { search_state } = message;
  const sources = message.sources?.filter(hostOf);
  return (
    <>
      {search_state === "empty" && <p>Nothing found in this search.</p>}
      {search_state === "busy" && <p>Web search was busy. No new results.</p>}
      {search_state === "failed" && <p>The search failed. No new results.</p>}
      {!!sources?.length && (
        <div className="ch-soft sources">
          <span>Sources</span>
          {sources.map((url, i) => (
            <span key={url}>
              <SiteLink url={url}>
                <span>
                  {i + 1} <bdi>{hostOf(url)?.replace(/^www\./, "")}</bdi>
                </span>
              </SiteLink>
            </span>
          ))}
        </div>
      )}
    </>
  );
}

/** A globe in the field. The line across it means the search is off. */
export function Search({
  on,
  change,
  busy,
}: {
  on: boolean;
  change: () => void;
  busy: boolean;
}) {
  return (
    <button
      type="button"
      className="chat-search"
      aria-pressed={on}
      aria-label="Search the web"
      title="Search the web"
      aria-disabled={busy}
      onClick={busy ? undefined : change}
    >
      <svg
        aria-hidden="true"
        width="24"
        height="24"
        viewBox="0 0 12 12"
        shapeRendering="crispEdges"
      >
        <path
          fill="currentColor"
          fillRule="evenodd"
          d="M4 0h4v1h2v1h1v2h1v4h-1v2h-1v1H8v1H4v-1H2v-1H1V8H0V4h1V2h1V1h2ZM4 2H3v1H2v1H1v1h2V3h1ZM5 1h2v2h1v2H4V3h1ZM8 2h1v1h1v1h1v1H9V3H8ZM1 7h2v2h1v1H3V9H2V8H1ZM4 7h4v2H7v2H5V9H4ZM9 7h2v1h-1v1H9v1H8V9h1Z"
        />
        {!on && <path d="M0 0l12 12" stroke="currentColor" strokeWidth="2" />}
      </svg>
    </button>
  );
}

/** What the person agrees to, including the second request for a draft. */
export function Disclosure({
  shown,
  program,
  provider,
  change,
  busy,
}: {
  program?: Schema<"AIProgram">;
  shown: Schema<"ChatPreview"> & { target?: unknown };
  change?: () => void;
  busy: boolean;
  provider: Provider;
}) {
  const { account, sent, second_look, ad_cut, left_out } = shown;
  const { company, name } = PROGRAMS[provider];
  const signedIn =
    !account || typeof account === "string"
      ? account
      : [account.email, account.workspace].filter(Boolean).join(", ");
  return (
    <>
      <h2 className="ch-sign">
        {shown.code || !account
          ? "What goes to " + company
          : "May chai send this to " + company + "?"}
      </h2>
      <p>
        {name} uses {usesWords(provider, shown, program)}.{" "}
        {signedIn ? (
          <>
            Signed in as{" "}
            <strong>
              <bdi>{inert(signedIn)}</bdi>
            </strong>
            . If this account comes from your employer, they may see the talk.
          </>
        ) : (
          "Chai could not read the account."
        )}
      </p>
      {!shown.code && account && (!shown.allowed || !!shown.target) && (
        <Startup id={provider} program={program} />
      )}
      {shown.code && (
        <p role="alert">
          {shown.code === "busy"
            ? "Chai is busy. Read again in a moment."
            : shown.code === "signed_out"
              ? "Sign in and read again."
              : "This preview is only for reading."}
        </p>
      )}
      {shown.search_text && (
        <>
          <div className="ch-row wrap">
            <strong>Search is {shown.search ? "on" : "off"}.</strong>
            {change && (
              <TextButton disabled={busy} onClick={change}>
                Turn search {shown.search ? "off" : "on"}
              </TextButton>
            )}
          </div>
          <p>
            For missing facts about the employer, {name} can use{" "}
            {usesWords(
              provider,
              {
                model: shown.search_model,
                effort: shown.search_effort,
              },
              program,
            )}{" "}
            to search with the company, job title, attached question and this
            message. Chai removes known contacts. Search words can reach other
            sites. {DETAILS[provider].chatSearch}
          </p>
          {shown.search && !shown.allowed && !shown.code && shown.account && (
            <p>Allow and send covers this talk and web searches in it.</p>
          )}
          {shown.notice && <p>{shown.notice}</p>}
          <Fold title="Show the search text" key={shown.search_text}>
            <div className="desk-words">{inert(shown.search_text)}</div>
          </Fold>
        </>
      )}
      <GoesAndStays
        to={company}
        goes={
          shown.target
            ? [
                "Company and job title",
                "Your draft, questions, messages and checked facts",
              ]
            : [
                "Job ad and form questions",
                "Checked facts, including employers",
                "Your Writing rules, except those for CVs",
                "This talk and any web findings",
              ]
        }
        stays={["Hidden facts", "Notes and salary settings"]}
      />
      <Fold title="Show the text chai sends" key={shown.digest}>
        <div className="desk-words">
          {inert(sent)}
          {second_look && "\n\n" + inert(second_look)}
        </div>
      </Fold>
      <p>
        Check for private details before sending. Chai asks again if the
        account, ad, questions, facts or Writing rules change.
      </p>
      {shown.as_sent && (
        <p className="desk-words">
          Your message as it goes: {inert(shown.as_sent)}
        </p>
      )}
      {second_look && !shown.target && (
        <p>Chai may send the last complete draft for a second read.</p>
      )}
      {ad_cut && <p>The end of the ad stays here.</p>}
      {!!left_out && <p>Earlier messages left out: {left_out}.</p>}
    </>
  );
}
