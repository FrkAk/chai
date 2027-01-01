import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { ApiError } from "../../api/client";
import { useTitle } from "../../shell/context";
import { part } from "../../shell/part";
import { Main, focusPage } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href, useRoute } from "../../shell/router";
import { isTyping } from "../../ui/keys";
import { LostPage, Trouble, Waiting } from "../../ui/Trouble";
import {
  jobOf,
  Moved,
  useApplication,
  useReadyQueue,
  useTimeline,
  type Application,
} from "../applications/data";
import { refusal, stageOf, STAGE_NAMES } from "../applications/words";
import { useApplications } from "../street/data";
import { canStamp, justPressed } from "./data";
import { AllSent } from "./AllSent";
import { rememberDesk } from "./last";
import "./desk.css";

/** A sheet alone on the desk. */
const alone = (inside: ReactNode) => (
  <div className="ch-sheet window">
    <div className="in">{inside}</div>
  </div>
);
const opening = alone(<Waiting>Opening the desk</Waiting>);

const Ready = part(() => import("./Ready"), opening);
const Prepare = part(() => import("./Prepare"), opening);
const Sent = part(() => import("./Sent"), opening);
const Closed = part(() => import("./Closed"), opening);
const CheckDesk = part(() => import("./CheckDesk"), opening);
// The ad is on every desk or beside it.
void import("./Posting").catch(() => {});

/** Which desk an application lies on: by its status, and what is looked at. */
function deskFor(app: Application, look: string | null) {
  const stage = stageOf(app);
  if (stage === "closed") return "closed";
  if (stage !== "ready" && stage !== "shortlisted") return "sent";
  if (look === "cv" || look === "letter") return look;
  const { cv_writing: writing } = app;
  // What waits for the person comes first, unless they put it off.
  if (look === "writing" || (!look && writing && writing !== "failed"))
    return "writing";
  return stage === "ready" ? "ready" : "unfinished";
}

/** Over adds dialogs directly to the app. A field in the work can also be in use. */
function watchEditing(changed: () => void) {
  const observer = new MutationObserver(changed);
  observer.observe(document.querySelector(".ch-app")!, { childList: true });
  document.addEventListener("focusin", changed);
  document.addEventListener("focusout", changed);
  return () => {
    observer.disconnect();
    document.removeEventListener("focusin", changed);
    document.removeEventListener("focusout", changed);
  };
}

/** Read the history as soon as these desks open, including on a phone. */
const WITH_HISTORY = ["sent", "closed"];

/** One application on one desk. What lies there follows its status. */
export default function ApplicationDesk() {
  const { params, query } = useRoute();
  const { id = "" } = params;
  const record = useApplication(id);
  const lastPress = useRef<{
    button: Element;
    x: number;
    y: number;
    at: number;
  } | null>(null);
  // A decision can put another button under the pointer. Count from the
  // change of stage or outcome, even when the decision took a while.
  useLayoutEffect(() => {
    const drawn = performance.now();
    /** Let keyboard presses through, and clicks meant for a different place. */
    function press(event: MouseEvent) {
      const before = lastPress.current;
      lastPress.current = null;
      if (!event.detail || !(event.target instanceof Element)) return;
      const button = event.target.closest("button");
      if (!button?.closest(".desk-work, .ch-over, .thumb")) return;
      const { clientX: x, clientY: y } = event;
      if (
        before &&
        before.button !== button &&
        drawn > before.at &&
        justPressed(drawn) &&
        Math.abs(before.x - x) < 5 &&
        Math.abs(before.y - y) < 5
      ) {
        lastPress.current = before;
        event.preventDefault();
        event.stopPropagation();
      } else lastPress.current = { button, x, y, at: performance.now() };
    }
    document.addEventListener("click", press, true);
    return () => document.removeEventListener("click", press, true);
  }, [record.data?.stage, record.data?.outcome]);
  const ready = useReadyQueue();
  const applications = useApplications();
  const [stamped, setStamped] = useState(false);
  const [last, setLast] = useState<Application | null>(null);
  const [previous, remember] = useState(record.data);
  const look = query.get("look");
  // The desk that was stamped stays until the next one is open.
  const latest =
    record.data && (stamped ? "ready" : deskFor(record.data, look));
  const [shown, show] = useState(latest);
  const history = !!shown && WITH_HISTORY.includes(shown);
  const editing = useSyncExternalStore(
    watchEditing,
    () =>
      !!document.querySelector(
        shown === "ready" || history ? "dialog[open] form" : "dialog[open]",
      ) || isTyping(document.activeElement),
  );
  // A change elsewhere must not unmount the note or answer being written.
  const leaving = history && editing && latest !== shown;
  const app = leaving ? previous : record.data;
  if (app !== previous) remember(app);
  useTitle(app && jobOf(app).title);
  useEffect(() => {
    if (app) rememberDesk(app.id);
  }, [app]);
  const next = leaving ? shown : latest;
  const [changed, setChanged] = useState(false);
  // Keep the failure or the person's edits in sight when the run ends.
  const stay =
    shown === "writing" &&
    !look &&
    (changed || app?.cv_writing === "failed") &&
    (next === "ready" || next === "unfinished");
  const hold =
    editing &&
    (shown === "unfinished" ||
      shown === "writing" ||
      (shown === "ready" && (!look || look === "papers")) ||
      (!history && !!document.querySelector("dialog[open] form.asks")));
  const desk = stay || hold ? shown : next;
  if (changed && desk !== "writing") setChanged(false);
  if (desk !== shown) show(desk);
  const preparing = desk === "writing" || desk === "unfinished";
  // A visit to the check of a paper must not unload the sheets beside it.
  const [visited, visit] = useState(false);
  if (preparing && !visited) visit(true);
  useEffect(() => {
    // With its papers here, the next desk opens in one step.
    if (preparing) void Ready.load().catch(() => {});
  }, [preparing]);
  const past = useTimeline(id, !!desk && WITH_HISTORY.includes(desk));

  // Another desk at the same address: what had the focus is gone.
  const gone = record.error instanceof ApiError && record.error.status === 404;
  const page = gone ? "gone" : desk;
  const before = useRef(page);
  useEffect(() => {
    if (
      before.current &&
      page !== before.current &&
      document.activeElement === document.body
    )
      focusPage();
    before.current = page;
  }, [page]);

  let inside: ReactNode;
  if (last)
    inside = (
      <AllSent
        last={last}
        onLeave={() => {
          setLast(null);
          setStamped(false);
        }}
      />
    );
  else if (gone)
    inside = (
      <LostPage
        title="This application no longer exists"
        action={
          <a className="ch-btn main" href={href("street")}>
            Go to Street
          </a>
        }
      >
        It was deleted. The ad may still be in Jobs.
      </LostPage>
    );
  else if (!app)
    inside = record.error
      ? alone(
          <Trouble
            page
            title="Chai could not open this application"
            onRetry={() => void record.refetch()}
            trying={record.isFetching}
          >
            {refusal(record.error)}
          </Trouble>,
        )
      : opening;
  else if (desk === "ready")
    inside = (
      <Ready
        app={app}
        stamping={stamped}
        refresh={async () =>
          (await record.refetch({ throwOnError: true })).data!
        }
        queue={ready.data?.items}
        onStamped={setStamped}
        onLast={setLast}
      />
    );
  else if (desk === "cv" || desk === "letter")
    inside = <CheckDesk key={desk} app={app} kind={desk} />;
  else if (preparing) inside = null;
  else if (desk === "sent") inside = <Sent app={app} />;
  else inside = <Closed app={app} />;
  const moved =
    record.data && (leaving || (desk === "ready" && !canStamp(record.data)))
      ? record.data
      : null;
  // One page for all of them: another one would lose the focus.
  return (
    <>
      {app && !gone && <OldData reads={[record, ready, applications, past]} />}
      <Main className={gone ? undefined : "ch-main desk"}>
        {app && !gone && visited && (
          <Prepare
            app={app}
            writing={desk === "writing"}
            editing={editing}
            edits={[changed, setChanged]}
            visible={preparing}
          />
        )}
        <Moved
          value={
            moved
              ? `This application changed somewhere else. Its status is now “${STAGE_NAMES[stageOf(moved)]}”.`
              : null
          }
        >
          {inside}
        </Moved>
      </Main>
    </>
  );
}
