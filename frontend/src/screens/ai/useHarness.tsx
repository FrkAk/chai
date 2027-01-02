// The harness for one task. It was chosen once, so no page lists them again just to send.
import { useState, type ReactNode } from "react";
import { ApiError, type Schema } from "../../api/client";
import { useAi, useCheckAi } from "../../query/ai";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { Button, TextButton } from "../../ui/Button";
import { inert } from "../../ui/format";
import { AllowHarness, Also } from "./AllowHarness";
import { firstAi } from "./firstAi";
import { Get } from "./Get";
import {
  chooseAi,
  notReady,
  PROGRAMS,
  PROVIDERS,
  reported,
  type Provider,
} from "./programs";

/**
 * The one picked here, else the one that did it `before`, else the one of the first steps or of
 * the job checks, else one with a yes, else one that is signed in.
 */
export function useHarness(enabled = true, before?: Provider) {
  const ai = useAi(enabled);
  const check = useCheckAi();
  const checks = useMatching();
  const [picked, pick] = useState<Provider>();
  const initial = firstAi()?.provider;
  const first = PROVIDERS.find((one) => one === initial);
  const choice = chooseAi(ai.data, first ?? checks.data?.harness ?? null);
  const provider =
    picked ??
    before ??
    choice.chosen ??
    PROVIDERS.find((id) => ai.data?.[id].permission?.current) ??
    PROVIDERS.find((id) => ai.data?.[id].state === "signed_in") ??
    PROVIDERS.find((id) => ai.data?.[id].state !== "not_installed") ??
    PROVIDERS[0];
  const program = ai.data?.[provider];
  return {
    ai,
    check,
    pick,
    provider,
    program,
    /** Nobody knows yet which one it is. */
    choosing: !picked && !before && (!checks.data || !ai.data),
    /** Why it cannot be asked now. */
    missing: program && notReady(program, provider),
    others: PROVIDERS.filter(
      (id) => id !== provider && ai.data?.[id].state !== "not_installed",
    ),
    elsewhere: choice.elsewhere,
  };
}
type Harness = ReturnType<typeof useHarness>;

/** The others that could do it. Each press asks one of them instead. */
export const AskAnother = ({
  harness: { others, pick },
}: {
  harness: Harness;
}) =>
  others.map((other) => (
    <TextButton key={other} onClick={() => pick(other)}>
      Ask {PROGRAMS[other].name}
    </TextButton>
  ));

/** Why no harness can be asked, and what helps. */
export function NoHarness({
  harness,
  others = true,
}: {
  harness: Harness;
  /** Whether to offer another one here. */
  others?: boolean;
}) {
  const { missing, check } = harness;
  return (
    <>
      {harness.elsewhere ? (
        <div className="ch-acts">
          {PROVIDERS.map((id) => (
            <Get key={id} id={id} />
          ))}
        </div>
      ) : (
        <p>
          {missing
            ? missing.what + " " + missing.help
            : "Chai could not look for a harness."}
        </p>
      )}
      <div className="ch-acts">
        <Button
          busy={check.isPending && "Looking"}
          onClick={({ currentTarget }) => {
            // The button goes with what was missing: reading goes on at the top.
            const around = currentTarget.closest("dialog, main");
            onceGone(currentTarget, () => {
              const top = around?.querySelector<HTMLElement>(".in .ch-sign");
              if (top) top.tabIndex = -1;
              top?.focus();
            });
            check.mutate(false);
          }}
        >
          Look again
        </Button>
        {others && <AskAnother harness={harness} />}
      </div>
    </>
  );
}

/** What See what goes opens: who gets the text, another harness, and the text itself. */
export function WhatGoes({
  harness,
  text,
  children,
}: {
  harness: Harness;
  /** Left out where the page shows the text in its own way. */
  text?: string;
  children?: ReactNode;
}) {
  const { provider, program } = harness;
  const account = reported(program?.account ?? null);
  return (
    <>
      <p>
        It goes to {PROGRAMS[provider].company}
        {account && (
          <>
            , as <bdi>{account}</bdi>
          </>
        )}
        . Chai leaves out hidden facts, and your name and contacts where it
        finds them.
      </p>
      {provider === "codex" && program && (
        <Also id={provider} program={program} />
      )}
      {children}
      {harness.others.length > 0 && (
        <div className="ch-acts">
          <AskAnother harness={harness} />
        </div>
      )}
      {text !== undefined && (
        <div
          className="sent"
          tabIndex={0}
          role="group"
          aria-label="The text chai sends"
        >
          {inert(text)}
        </div>
      )}
    </>
  );
}

/**
 * One press runs `start`. Without a yes for this account the one question comes, and its yes goes
 * on with the same press.
 */
export function usePress(
  { provider, program, check }: Harness,
  start: (program: Schema<"AIProgram">) => Promise<unknown>,
  onNotNow: () => void,
) {
  const [asking, ask] = useState<Provider>();
  /** A refusal can mean that the yes or the account is not what this page read. */
  async function go(now: Schema<"AIProgram">) {
    try {
      await start(now);
    } catch (error) {
      const code = error instanceof ApiError && error.code;
      if (code !== "permission" && code !== "account_changed") return;
      const fresh = await check.mutateAsync(false).catch(() => undefined);
      if (fresh && !fresh[provider].permission?.current) ask(provider);
    }
  }
  return {
    press() {
      if (program?.permission?.current) void go(program);
      else ask(provider);
    },
    question: asking === provider &&
      program?.state === "signed_in" &&
      !program.permission?.current && (
        <AllowHarness
          id={provider}
          program={program}
          focus
          onAllowed={() => {
            ask(undefined);
            void go(program);
          }}
          onNotNow={() => {
            ask(undefined);
            onNotNow();
          }}
        />
      ),
  };
}
