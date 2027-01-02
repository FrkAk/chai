import { useRef, type ReactNode } from "react";
import { THERE } from "../../ui/computer";
import { Button } from "../../ui/Button";
import { Code } from "../../ui/Paper";
import { Get } from "../ai/Get";
import { problemOf, PROGRAMS, type Provider } from "../ai/programs";
import { needsSignIn } from "./ai";
import type { Chosen } from "./useYourAi";

/**
 * Around the buttons that start and stop. A button that is replaced while it
 * is held down does nothing, and neither does the second click of two. Enter
 * normally clicks as it goes down; here it waits, like Space, until the same
 * button is let go.
 */
export function Held({
  children,
  ...rest
}: {
  children: ReactNode;
  className?: string;
}) {
  const enter = useRef<EventTarget>(null);
  return (
    <div
      {...rest}
      onClickCapture={(event) => {
        if (event.detail > 1) event.stopPropagation();
      }}
      onKeyDown={(event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        if (!event.repeat) enter.current = event.target;
      }}
      onBlur={() => (enter.current = null)}
      onKeyUp={(event) => {
        if (event.key === "Enter" && event.target === enter.current)
          (event.target as HTMLElement).click();
      }}
    >
      {children}
    </div>
  );
}

/** Something that a person can put right, with the way to do it. */
export function Problem({
  title,
  text,
  signIn,
  children,
}: {
  title?: string;
  text?: string;
  /** Whose line to sign in helps. */
  signIn?: Provider;
  children?: ReactNode;
}) {
  return (
    <div className="stack s state">
      {title && <strong>{title}</strong>}
      {text && (
        <p>
          {text}
          {signIn &&
            ` To sign in, open a terminal${THERE} and paste this line:`}
        </p>
      )}
      {signIn && <Code>{PROGRAMS[signIn].signIn}</Code>}
      {children && <div className="ch-acts">{children}</div>}
    </div>
  );
}

export function LookAgain({ ai }: { ai: Chosen }) {
  return (
    <Button busy={ai.looking && "Looking"} onClick={ai.look}>
      Look again
    </Button>
  );
}

/** Give the sign-in or installation step for this program wherever it is chosen. */
export function ProgramProblem({
  ai,
  id,
  state,
}: {
  ai: Chosen;
  id: Provider;
  state: Parameters<typeof problemOf>[1];
}) {
  return (
    <Problem
      {...problemOf(id, state)}
      signIn={needsSignIn(state) ? id : undefined}
    >
      <LookAgain ai={ai} />
      {state === "not_installed" && <Get id={id} />}
    </Problem>
  );
}
