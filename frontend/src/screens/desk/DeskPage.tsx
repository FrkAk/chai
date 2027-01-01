import { useLayoutEffect, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useRoute } from "../../shell/router";
import { focusPage, onceGone } from "../../shell/Main";
import { Panel, Tabs } from "../../ui/Tabs";
import type { Application } from "../applications/data";
import { nameOf } from "../applications/words";
import { AskChai } from "./talk";
import { useTalk } from "../ai/talk";
import { KIND_LABEL, type Current, type Kind } from "./papers";
import { PaperSheet, sheet } from "./sheets";

const JobAd = sheet("Job ad", () => import("./Posting"));
const Notes = sheet("Notes", () => import("./Past"));
const Chat = sheet("Chai", () => import("./Chat"));
type Side = "chat" | "look" | "posting" | Kind | "notes";
type Tab = Side | "step";

/** An unopened sheet costs nothing. Keep its controls and PDF when it is put aside. */
function Visited({
  active,
  children,
}: {
  active: boolean;
  children: ReactNode;
}) {
  const [seen, mark] = useState(active);
  if (!seen && active) mark(true);
  if (!active && !seen) return null;
  return (
    <div className="desk-visited" hidden={!active}>
      {children}
    </div>
  );
}

/** The active tab can move to another row or to the other side of the desk. */
function focusTab() {
  document
    .querySelector<HTMLElement>(".desk-tabs [aria-selected=true]")
    ?.focus();
}

/** Another window can replace the focused paper or remove its tab. */
function returnToTab({
  target,
  currentTarget,
}: React.FocusEvent<HTMLDivElement>) {
  if (currentTarget.contains(target))
    onceGone(target, () => {
      if (currentTarget.isConnected) focusTab();
    });
}

/** The chosen sheet and, on a phone, whether the work is in front of it. */
export function usePlaces(first: Side, visible = true) {
  const [phone, setPhone] = useState(
    () => document.querySelector(".ch-app")!.clientWidth < 700,
  );
  const [side, setSide] = useState<Side>(first);
  const { query } = useRoute();
  const [onStep, setOnStep] = useState(
    (first !== "notes" && first !== "look") || query.get("tab") !== first,
  );
  // Use the same width as the app container. Move the focus if its tab moves.
  useLayoutEffect(() => {
    if (!visible) return;
    const observer = new ResizeObserver(([entry]) => {
      const narrow = entry.contentRect.width < 700;
      if (narrow === phone) return;
      const focused = document.activeElement;
      const tab = focused?.closest(".desk-tabs");
      flushSync(() => setPhone(narrow));
      if (document.activeElement !== document.body) return;
      if (tab) focusTab();
      else if (focused?.id) document.getElementById(focused.id)?.focus();
    });
    observer.observe(document.querySelector(".ch-app")!);
    return () => observer.disconnect();
  }, [phone, visible]);
  /** Choose a sheet without disturbing the work. */
  function choose(id: Tab) {
    setOnStep(id === "step");
    if (id !== "step") setSide(id);
  }

  /** Another way to the same tab, such as the button below a long paper. */
  function jump(id: Tab) {
    flushSync(() => choose(id));
    focusTab();
  }

  return { phone, side, onStep, setOnStep, setSide, choose, jump, visible };
}

/** The building, the work, and the sheets alongside it. Keep visited sheets mounted. */
export function DeskPage({
  app,
  current,
  step,
  card,
  children,
  places,
  work,
  extra,
  omit,
  found,
}: {
  app: Application;
  current: Current;
  step: string;
  card: ReactNode;
  children: ReactNode;
  places: ReturnType<typeof usePlaces>;
  work?: React.Ref<HTMLDivElement>;
  /** A sheet of this step, in front of the job ad or in place of a paper. */
  extra?: { id: "look" | Kind; label: string; sheet: ReactNode };
  omit?: Kind;
  found?: boolean;
}) {
  const { phone, side, onStep, setOnStep, choose, visible } = places;
  const papers = current.tabs;
  const sheets: { id: Side; label: string }[] = [
    { id: "posting", label: "Job ad" },
  ];

  if (extra?.id === "look") sheets.unshift(extra);
  for (const kind of ["cv", "letter"] as const) {
    if (extra?.id === kind) sheets.push(extra);
    else if (kind !== omit && papers.includes(kind))
      sheets.push({ id: kind, label: KIND_LABEL[kind] });
  }
  sheets.push({ id: "notes", label: "Notes" });
  const sent = app.stage !== "shortlisted";
  const [question, ask] = useState<{ id?: string }>();
  const talk = useTalk(app.id, sent);
  if (!sent || talk.data?.messages.length)
    sheets.push({ id: "chat", label: "Chai" });
  const active = sheets.some((s) => s.id === side) ? side : "posting";
  const alone = phone && onStep;
  const beside = visible && !alone ? active : null;
  // A paper arriving between down and up would move Notes away from the pointer.
  const items: { id: Tab; label: string }[] = phone
    ? [{ id: "step", label: step }, ...sheets]
    : sheets;
  const [pressed, hold] = useState<typeof items | null>(null);
  const tabs = (
    <div
      className={extra?.id === "look" ? "desk-tabs with-count" : "desk-tabs"}
      onFocus={returnToTab}
      onPointerDown={() => hold(items)}
      onPointerCancel={() => hold(null)}
      onPointerLeave={(event) => {
        if (event.pointerType !== "touch") hold(null);
      }}
      onPointerUp={() => {
        // A tap still needs its click at the original position.
        requestAnimationFrame(() =>
          hold((row) => (row === pressed ? null : row)),
        );
      }}
    >
      <Tabs
        group="desk-prepare"
        label="On this desk"
        value={alone ? "step" : active}
        onChange={choose}
        items={pressed ?? items}
      />
    </div>
  );
  return (
    <>
      {visible && phone && tabs}
      <div className="ch-desk desk-places" hidden={!visible}>
        {visible && phone && !onStep && (
          <h1 className="unseen">{nameOf(app)}</h1>
        )}
        {visible && (
          <Panel
            group={alone ? "desk-prepare" : null}
            value="step"
            className="desk-work"
            hidden={phone && !onStep}
            onFocusCapture={(event) => {
              if (!event.currentTarget.contains(event.target)) return;
              // A poll can remove a card control or the action that had focus.
              onceGone(event.target, focusPage);
              setOnStep(true);
            }}
          >
            {card}
            <div
              className="desk-task"
              ref={work}
              tabIndex={-1}
              aria-label={step}
              role="group"
            >
              <AskChai
                value={(id) => {
                  ask({ id });
                  choose("chat");
                }}
              >
                {children}
              </AskChai>
            </div>
          </Panel>
        )}
        <div
          className="desk-beside stays"
          hidden={alone}
          onFocusCapture={() => setOnStep(false)}
        >
          {visible && !phone && tabs}
          <Panel
            className="desk-board"
            onFocus={returnToTab}
            group={alone || !visible ? null : "desk-prepare"}
            value={active}
          >
            <Visited active={beside === "posting"}>
              <JobAd app={app} found={found} />
            </Visited>
            {papers.map((kind) => (
              <Visited
                key={kind}
                active={beside === kind && extra?.id !== kind}
              >
                <PaperSheet
                  loadingTitle={KIND_LABEL[kind]}
                  app={app}
                  kind={kind}
                  current={current}
                />
              </Visited>
            ))}
            {extra && (
              <Visited active={beside === extra.id}>{extra.sheet}</Visited>
            )}
            <Visited active={beside === "notes"}>
              <Notes app={app} onReturn={() => choose("notes")} />
            </Visited>
            <Visited active={beside === "chat"}>
              <Chat
                key={app.id}
                app={app}
                question={question}
                forget={() => ask(undefined)}
                phone={phone}
                active={beside === "chat"}
                close={() => places.jump("step")}
              />
            </Visited>
          </Panel>
        </div>
      </div>
    </>
  );
}
