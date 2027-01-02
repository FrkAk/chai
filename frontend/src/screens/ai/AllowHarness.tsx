import { useEffect, useRef } from "react";
import { api, ApiError, call, onDevice, type Schema } from "../../api/client";
import { afterRefusal, programsKey, useCheckAi } from "../../query/ai";
import { useApiMutation } from "../../query/mutation";
import { queryClient } from "../../query/query";
import { Button, TextButton } from "../../ui/Button";
import { refusal } from "../applications/words";
import { PROGRAMS, reported, type Provider } from "./programs";
import { startsWith } from "./Startup";

/** Give or take back the yes for one harness. The answer says how each stands now. */
export function useAllowHarness() {
  return useApiMutation({
    touches: ["matching", "profiles"],
    mutationFn: (body: Schema<"HarnessPermission">) =>
      call(api.PATCH("/api/v1/ai", { body })),
    onSuccess: async (programs) => {
      await queryClient.cancelQueries({ queryKey: programsKey });
      queryClient.setQueryData(programsKey, programs);
    },
    onError: (error) =>
      error instanceof ApiError ? afterRefusal(error.code) : undefined,
  });
}

/** What else goes or starts with this harness. */
export function Also({
  id,
  program,
}: {
  id: Provider;
  program: Schema<"AIProgram">;
}) {
  if (id === "codex")
    return <p>Codex also sends your own AGENTS.md, if you have one.</p>;
  if (id !== "antigravity") return null;
  const names = startsWith(program);
  return (
    <>
      <p>
        Google may use it to improve its products, and people there may read it.
      </p>
      <p className="any">
        Antigravity also starts your own hooks, tool servers and plugins
        {names && `: ${names}`}.
        {!program.startup && " Chai could not see which."}
      </p>
    </>
  );
}

/** The one question for a harness and its account. Without this yes nothing goes to it. */
export function AllowHarness({
  id,
  program,
  focus = false,
  onAllowed,
  onNotNow,
}: {
  id: Provider;
  program: Schema<"AIProgram">;
  /** Somebody pressed something that needs the yes, so reading goes on here. */
  focus?: boolean;
  onAllowed?: () => void;
  onNotNow: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const allow = useAllowHarness();
  const look = useCheckAi();
  const { name, company } = PROGRAMS[id];
  const { permission, account_unanswered: unanswered } = program;
  const account = reported(program.account);
  const who = <bdi>{account}</bdi>;
  /** The yes is for somebody else than who is signed in now. */
  const moved = permission && !permission.current && account;
  /** The answer can take this question off the page, so its promise goes on, not a callback. */
  async function allowIt() {
    try {
      await allow.mutateAsync({
        provider: id,
        allowed: true,
        account: program.account,
        login_version: program.login_version ?? null,
      });
    } catch {
      return;
    }
    onAllowed?.();
  }
  /** A device reads whether the yes was given at the computer, and goes on with the same press. */
  async function lookAgain() {
    const found = await look.mutateAsync(false).catch(() => undefined);
    if (onDevice && found?.[id].permission?.current) onAllowed?.();
  }
  useEffect(() => {
    if (focus) heading.current?.focus();
  }, [focus]);
  return (
    <section className="stack s" aria-labelledby="allow-harness">
      <h2 className="ch-sign" id="allow-harness" ref={heading} tabIndex={-1}>
        {unanswered ? (
          "Chai could not check your sign-in"
        ) : !moved ? (
          `May chai use ${name}?`
        ) : permission.account === program.account ? (
          <>
            {name} is now signed in to another workspace, as {who}
          </>
        ) : (
          <>
            {name} is now signed in as {who}
          </>
        )}
      </h2>
      {unanswered ? null : onDevice ? (
        <p>
          Do the same once on the computer chai runs on and allow{" "}
          {moved ? "this account" : name} there, then look again.
        </p>
      ) : moved ? (
        <p>May chai use this account?</p>
      ) : (
        <>
          <p>
            Chai sends what each task needs: ads, your checked facts, your
            wishes and what you write. It goes to {company}
            {account ? <>, as {who}</> : `, with the account in ${name}`}.
          </p>
          <p>
            Chai leaves out hidden facts, and your name and contacts where it
            finds them.
          </p>
          <Also id={id} program={program} />
        </>
      )}
      {allow.error && <p role="alert">{refusal(allow.error)}</p>}
      <div className="foot ch-acts">
        <TextButton onClick={onNotNow}>Not now</TextButton>
        {unanswered || onDevice ? (
          <Button
            main
            busy={look.isPending && "Looking"}
            onClick={() => void lookAgain()}
          >
            Look again
          </Button>
        ) : (
          <Button
            main
            busy={allow.isPending && "Saving"}
            onClick={(e) => {
              if (e.detail < 2) void allowIt();
            }}
          >
            {moved ? "Use this account" : `Use ${name}`}
          </Button>
        )}
      </div>
    </section>
  );
}
