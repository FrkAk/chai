import { Component, useEffect, useState, type ReactNode } from "react";
import { Button } from "../ui/Button";
import { AWAKE, isHere } from "../ui/computer";
import { LostPage } from "../ui/Trouble";
import { Main } from "./Main";

/** How often chai is asked whether it is back. */
const ASK_MS = 3000;

/** Whether chai answers at all. */
export const answers = () =>
  fetch("/health", { signal: AbortSignal.timeout(5000) }).then(
    (response) => response.ok,
    () => false,
  );

/** chai does not answer. It is asked again until it does. */
export function NotRunning({ onBack }: { onBack: () => void }) {
  const here = isHere();
  const [trying, setTrying] = useState(false);
  useEffect(() => {
    let timer = setTimeout(ask, ASK_MS);
    let gone = false;
    /** Ask once, and later again without an answer. */
    async function ask() {
      const back = await answers();
      if (gone) return;
      if (back) onBack();
      else timer = setTimeout(ask, ASK_MS);
    }
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [onBack]);
  return (
    <LostPage
      title={here ? "Chai is not running" : "Chai cannot be reached"}
      action={
        <Button
          main
          busy={trying && "Trying again"}
          onClick={async () => {
            setTrying(true);
            const back = await answers();
            setTrying(false);
            if (back) onBack();
          }}
        >
          Try again
        </Button>
      }
    >
      {here ? (
        <>
          Open a terminal in the folder of chai, type{" "}
          <strong>uv run chai</strong> and press Enter.
        </>
      ) : (
        AWAKE
      )}{" "}
      This page comes back by itself. Nothing is lost.
    </LostPage>
  );
}

/** The code of a page did not come: chai is gone, or it was updated. */
class NotLoaded extends Error {
  running: boolean;
  constructor(running: boolean, cause: unknown) {
    super("The code of this page did not load.", { cause });
    this.running = running;
  }
}

/** Load the code of a page, and find out why when that fails. */
export async function loaded<T>(load: () => Promise<T>) {
  try {
    return await load();
  } catch (cause) {
    throw new NotLoaded(await answers(), cause);
  }
}

const again = () => location.reload();

/** Shows why a page is not here, in its place, until another one is opened. */
export class Boundary extends Component<
  { page: string; children: ReactNode },
  { error?: unknown }
> {
  state: { error?: unknown } = {};
  static getDerivedStateFromError(error: unknown) {
    return { error };
  }
  componentDidCatch(error: unknown) {
    console.error(error);
  }
  componentDidUpdate(before: { page: string }) {
    if (before.page !== this.props.page && this.state.error)
      this.setState({ error: undefined });
  }
  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const updated = error instanceof NotLoaded;
    if (updated && !error.running)
      return (
        <Main>
          <NotRunning onBack={again} />
        </Main>
      );
    return (
      <Main>
        <LostPage
          title={
            updated
              ? "There is a new version of chai"
              : "This page could not be shown"
          }
          action={
            <Button main onClick={again}>
              Load again
            </Button>
          }
        >
          {updated
            ? "Load the page again to use it. What you typed is kept."
            : "Load it again. Your other pages still work."}
        </LostPage>
      </Main>
    );
  }
}
