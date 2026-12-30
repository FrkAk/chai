import { useEffect, useRef, useState } from "react";
import { ApiError, type Schema } from "../../api/client";
import { useRoute } from "../../shell/router";
import { Button } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { Startup } from "../ai/Startup";
import { PreviewText, useLookup } from "../ai/CompanySearch";
import { DETAILS, PROGRAMS, reported, type Provider } from "../ai/programs";
import { AiList } from "../ai/WhichAi";
import { Held, LookAgain, ProgramProblem } from "./AiParts";
import { useShownLogin, type Chosen } from "./useYourAi";

/** Company searches have their own permission, independent of job checks. */
export default function Companies({ ai }: { ai: Chosen }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [picked, pick] = useState<Provider>();
  // A link leads here from a job. The program of the job checks, or the only one
  // that is ready, is chosen then, so that Allow is in sight.
  const linked = useRoute().query.has("companies");
  const asked =
    picked ?? ((linked && ai.ready && !ai.elsewhere && ai.chosen) || undefined);
  const { data, maySearch, checkLogin, write, trouble } = useLookup({
    provider: asked,
  });
  // Before this part is whole, the page is too short to bring it up. Where the
  // person put the focus meanwhile, it stays.
  const arrived = linked && !!(data || trouble);
  useEffect(() => {
    if (!arrived || !document.activeElement?.matches("body, #content")) return;
    heading.current!.scrollIntoView({ block: "start" });
    heading.current!.focus({ preventScroll: true });
  }, [arrived]);
  const { provider, granted, digest, notice, code } = data ?? {};
  const changed = code === "account_changed" ? provider : undefined;
  const { reading, refresh, refreshed } = ai;
  const [requested, setRequested] = useState<Provider | null>();
  // The child saw a different login. A poll can still have the previous one in memory.
  useEffect(() => {
    if (changed === requested || (changed && reading)) return;
    setRequested(changed);
    if (changed) refresh(false);
  }, [changed, reading, refresh, requested]);
  const checking = changed && (requested !== changed || reading);
  const program =
    provider && !checking && (!changed || refreshed) && !ai.programs.isError
      ? ai.programs.data?.[provider]
      : undefined;
  const signedIn = program?.state === "signed_in";
  const account =
    (maySearch ? data?.allowed_account : program?.account) || null;
  const unnamed =
    signedIn && !program.account && !account && code !== "login_check_failed";
  const login = useShownLogin(maySearch ? null : provider, program);
  const allow: Schema<"LookupChange"> | null =
    !maySearch &&
    !login.moved &&
    provider &&
    signedIn &&
    (unnamed || reported(account)) &&
    data?.available &&
    !trouble &&
    code !== "notice_unavailable"
      ? {
          action: "allow",
          digest: data.digest,
          provider,
          account,
          login_version: program.login_version ?? null,
          notice,
        }
      : null;
  /** Keep focus here when the pressed button disappears. */
  function done() {
    login.reset();
    pick(undefined);
    heading.current?.focus();
  }

  return (
    <section className="stack any" aria-labelledby="companies">
      <h2 className="ch-sign" ref={heading} tabIndex={-1} id="companies">
        Company searches
      </h2>
      <p>
        For jobs marked “Fits”, chai can search the web automatically for up to
        10 companies in 24 hours.
      </p>
      {(data || picked) && !granted && (
        <Fold title="Choose a harness" open={linked}>
          <AiList
            label="Company searches"
            programs={ai.programs.data}
            status={false}
            value={login.moved ? null : (asked ?? null)}
            onPick={(id) => {
              login.reset();
              if (id !== "none") pick(id);
            }}
          />
          {!provider && <LookAgain ai={ai} />}
        </Fold>
      )}
      {login.moved && (
        <p role="status">
          {provider === "antigravity"
            ? DETAILS.antigravity.changed.what
            : "The sign-in changed."}{" "}
          {granted ? (
            <Button onClick={login.reset}>
              {provider === "antigravity"
                ? "Review permission"
                : "Use this sign-in"}
            </Button>
          ) : (
            "Choose a harness again."
          )}
        </p>
      )}
      {trouble}
      {data && (
        <>
          <p>
            {data.remaining} of 10 left.{" "}
            {data.remaining > 0 &&
              !data.companies &&
              !data.running &&
              "No companies are due."}
          </p>
          {maySearch && !trouble && <p>Company searches are on.</p>}
          {granted && !maySearch && (
            <p>
              Company searches are suspended.
              {allow &&
                " Check the details and allow them again, or stop them."}
            </p>
          )}
          {checking ? (
            <p role="status">Checking the sign-in.</p>
          ) : provider && program && program.state !== "signed_in" ? (
            <ProgramProblem ai={ai} id={provider} state={program.state} />
          ) : (
            provider && (
              <>
                {unnamed ? (
                  <p>
                    {PROGRAMS[provider].name} does not show its account.{" "}
                    {program.login_version
                      ? "This permission covers only this workspace."
                      : "This permission covers any account signed in to it."}{" "}
                    If it shows an account later, chai asks again.
                  </p>
                ) : account && reported(account) ? (
                  <p>
                    {maySearch ? "Allowed for" : "Signed in as"}{" "}
                    <bdi>{reported(account)}</bdi>.
                  </p>
                ) : (
                  <p>
                    Chai couldn’t confirm the account. Check the sign-in again.
                  </p>
                )}
                {(unnamed || account) && (
                  <p>
                    If this account comes from your employer, they may see the
                    searches.
                  </p>
                )}
                {(!account || checkLogin || ai.programs.isError) && (
                  <LookAgain ai={ai} />
                )}
              </>
            )
          )}
          <PreviewText data={data} program={program} />
          {allow && provider && <Startup id={provider} program={program} />}
          <Held className="ch-acts">
            {granted && digest && (
              <Button
                key={digest}
                busy={write.isPending && "Saving"}
                onClick={() =>
                  write.mutate({ action: "stop", digest }, { onSuccess: done })
                }
              >
                Stop company searches
              </Button>
            )}
            {allow && (
              <Button
                key={JSON.stringify(allow)}
                busy={write.isPending && "Saving"}
                disabled={ai.reading}
                onClick={() =>
                  write.mutate(allow, {
                    onSuccess: () => {
                      done();
                      if (provider === "antigravity") refresh(false);
                    },
                    onError: (error) => {
                      if (
                        error instanceof ApiError &&
                        error.code === "account_changed"
                      )
                        refresh(false);
                    },
                  })
                }
              >
                Allow company searches
              </Button>
            )}
          </Held>
        </>
      )}
    </section>
  );
}
