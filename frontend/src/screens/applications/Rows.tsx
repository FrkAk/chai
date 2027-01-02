import type { MouseEvent } from "react";
import { navigate } from "../../shell/router";
import { hostOf } from "../../ui/host";
import { Lamp, Mark } from "../../ui/Marks";
import { Menu, type MenuItem } from "../../ui/Menu";
import { Tick, type Picked } from "../../ui/Pick";
import { Table } from "../../ui/Table";
import { jobOf, type ApplicationRow } from "./data";
import { canAnswer, canNoReply, groupOf, GROUPS } from "./list";
import type { SlipName } from "./Asking";
import { useTouch } from "./touch";
import {
  languageOf,
  lineHref,
  nameOf,
  nextInFull,
  PRIORITIES,
  standOf,
  statusWords,
} from "./words";

/** What a row can do besides opening. */
export interface RowActions {
  open: (slip: SlipName) => void;
  noReply: () => void;
  askedAgain: () => void;
  reopen: () => void;
}

/** The menu of a row: what is likely at its stage first, deleting last. */
function menu(
  app: ApplicationRow,
  { open, noReply, askedAgain, reopen }: RowActions,
  pick: () => void,
): MenuItem[] {
  const { url } = jobOf(app);
  const closed = app.stage === "closed";
  const site = hostOf(url);
  return [
    ...(closed ? [{ label: "Open it again", run: reopen }] : []),
    ...(canAnswer(app)
      ? [
          {
            label: closed ? "They answered after all" : "They answered",
            run: () => open("answer"),
          },
        ]
      : []),
    ...(app.stage === "applied"
      ? [{ label: "I asked again today", run: askedAgain }]
      : []),
    ...(canNoReply(app) ? [{ label: "Close as no reply", run: noReply }] : []),
    ...(site ? [{ label: `Open the ad on ${site}`, href: url }] : []),
    ...(app.stage === "shortlisted"
      ? [
          { label: "Stamp “Applied”", run: () => open("sent") },
          { label: "Deadline and priority", run: () => open("plan") },
          { label: "Which papers they want", run: () => open("papers") },
        ]
      : closed
        ? []
        : [{ label: "Deadline and priority", run: () => open("plan") }]),
    { label: "Fix the status", run: () => open("status") },
    ...(closed ? [] : [{ label: "Close it", run: () => open("end") }]),
    { label: "Pick several", run: pick },
    {
      label: "Delete for good",
      hint: "With its papers, notes and history. The job stays.",
      last: true,
      atComputer: true,
      run: () => open("delete"),
    },
  ];
}

/** The status of an application: a lamp, a stamp, or plain words. */
function Status({ app }: { app: ApplicationRow }) {
  const stage = standOf(app);
  if (stage === "ready") return <Lamp />;
  if (stage === "shortlisted" || stage === "closed") return statusWords(app);
  return <Mark is={stage} />;
}

/** One application: what and where, its status, what comes next. */
function Row({
  app,
  group,
  order,
  picked,
  actions,
}: {
  app: ApplicationRow;
  group?: string;
  /** All rows as they are shown. */
  order: readonly string[];
  picked: Picked;
  actions: RowActions;
}) {
  const { job, priority } = app;
  const name = nameOf(app);
  const pick = () => picked.toggle(app.id);
  const touch = useTouch(
    canNoReply(app)
      ? {
          right: "They answered",
          left: "No reply",
          run: (side) =>
            side === "right" ? actions.open("answer") : actions.noReply(),
        }
      : null,
    pick,
  );
  /** A press beside the link opens it too, or picks the row. */
  function onClick(event: MouseEvent<HTMLElement>) {
    if ((event.target as Element).closest("a, button, label, [popover]"))
      return;
    if (event.shiftKey) picked.extend(order, app.id);
    else if (picked.ids.size || event.ctrlKey || event.metaKey) pick();
    else if (getSelection()?.isCollapsed ?? true) navigate(lineHref(app));
  }
  const place = [job.company, job.location].filter(Boolean).join(", ");
  const selected = picked.ids.has(app.id);
  const priorityWord = priority && PRIORITIES[priority - 1];
  const repeated =
    group && (standOf(app) === "ready" || group === statusWords(app));
  return (
    <tr
      data-id={app.id}
      className={selected ? "sel" : undefined}
      onClick={onClick}
      {...touch}
    >
      <th scope="row">
        {picked.ids.size > 0 && (
          <Tick id={app.id} name={name} order={order} picked={picked} />
        )}
        <a href={lineHref(app)} lang={languageOf(app)}>
          {String(job.title || "A job without a title")}
        </a>
        <br />
        <span className="where">
          {[place, app.salary && `You ask for ${app.salary}`]
            .filter(Boolean)
            .join(". ")}
        </span>
      </th>
      <td className={repeated ? "list-detail" : undefined}>
        <Status app={app} />
      </td>
      <td>{nextInFull(app)}</td>
      <td
        className={
          !selected && priority && priority > 2 ? "list-detail" : undefined
        }
      >
        {priority === 1 ? (
          <span className="ch-first">{priorityWord}</span>
        ) : (
          priorityWord
        )}
        {priorityWord && <span className="only-phone"> priority</span>}
      </td>
      <td className="act">
        <Menu name={`More for ${name}`} items={menu(app, actions, pick)}>
          More
        </Menu>
      </td>
    </tr>
  );
}

const COLUMNS = [
  { label: "Application", width: "41%" },
  { label: "Status", width: "15%" },
  { label: "Next", width: "26%" },
  { label: "Priority", width: "9%" },
  { label: "", width: "9%" },
];

/** The rows, in their groups when `grouped`. */
export function Rows({
  rows,
  grouped,
  picked,
  actions,
}: {
  rows: ApplicationRow[];
  grouped: boolean;
  picked: Picked;
  actions: (app: ApplicationRow) => RowActions;
}) {
  const order = rows.map(({ id }) => id);
  const groups = new Set(rows.map(groupOf));
  // One group needs no name of its own: the tab above says it.
  const named = grouped && groups.size > 1;
  return (
    <Table label="Applications" columns={COLUMNS}>
      {rows.map((app, index) => {
        const group = groupOf(app);
        const first = named && (!index || groupOf(rows[index - 1]) !== group);
        return [
          first && (
            <tr key={GROUPS[group]} className="grp">
              <th scope="colgroup" colSpan={COLUMNS.length}>
                {GROUPS[group]}
              </th>
            </tr>
          ),
          <Row
            key={app.id}
            app={app}
            group={named ? GROUPS[group] : undefined}
            order={order}
            picked={picked}
            actions={actions(app)}
          />,
        ];
      })}
    </Table>
  );
}
