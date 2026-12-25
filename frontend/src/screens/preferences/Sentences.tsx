// Sentences in the person's own words, as the rows of a list: each is changed
// in its place. What is being typed is a draft in this browser.
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { api, call } from "../../api/client";
import type { Scope, SectionName, Statement } from "../../query/preferences";
import { onceGone } from "../../shell/Main";
import { Button, TextButton } from "../../ui/Button";
import { PickOne } from "../../ui/Choice";
import { Textarea } from "../../ui/Field";
import { Menu, type MenuItem } from "../../ui/Menu";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { forgetDraft, keepDraft, readDraft } from "../../ui/drafts";
import { ago, plural } from "../../ui/format";
import { reordered } from "../../ui/gestures";
import { useOrder } from "../../ui/useOrder";
import {
  SCOPES,
  SECTIONS,
  itemName,
  placeOf,
  removed,
  saved,
  sectionInfo,
} from "./model";
import { refusedBy, type Refused, type useStatements } from "./useStatements";

/** The sentence that is being typed. */
interface Typing {
  /** Where it stood and how it read, or -1 and null for a new one. */
  index: number;
  original: string | null;
  text: string;
  scope: Scope;
}
const NEW: Typing = { index: -1, original: null, text: "", scope: "all" };

/** The draft of a section, also of one whose sentence read otherwise. */
const readTyping = (key: string) => readDraft(key, NEW);

/** How many jobs are looked at again after what the person wants changed. */
async function jobsAgain(section: SectionName) {
  if (section !== "looking_for" && section !== "ruled_out") return null;
  const matching = await call(api.GET("/api/v1/matching")).catch(() => null);
  const jobs = matching?.enabled && matching.again.jobs;
  return jobs ? (
    <strong> {plural(jobs, "job")} will be checked again.</strong>
  ) : null;
}

/** A statement with the same scope in the current and earlier lists. */
function words(item: Statement) {
  return (
    <>
      {item.scope === "cv" && "CVs: "}
      {item.scope === "letter" && "Letters: "}
      {item.text}
    </>
  );
}

export function Sentences({
  name,
  statements,
  children,
}: {
  name: SectionName;
  statements: ReturnType<typeof useStatements>;
  /** What stands before the sentences. */
  children?: ReactNode;
}) {
  const { title, note, examples } = sectionInfo(name);
  const { itemsOf, change, replace } = statements;
  const section = statements.savedSection(name);
  const before = section?.before;
  const [deciding, setDeciding] = useState(false);
  const items = itemsOf(name);
  const id = useId();
  const key = `sentence-${name}`;
  const toAdd = `Add a ${name === "working_with_me" ? "rule" : "sentence"}`;
  const { say } = useSlip();
  const [typing, setTyping] = useState(() => readTyping(key));
  // The same for what goes on after an answer.
  const latest = useRef(typing);
  const [keeping, setKeeping] = useState(false);
  const [refused, setRefused] = useState<Refused | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const focusAt = useRef<number | null>(null);
  const writing = name === "writing";

  // After a row opened, moved or went, the focus goes on beside it.
  useEffect(() => {
    if (focusAt.current === null || typing) return;
    const at = Math.min(focusAt.current, items.length - 1);
    focusAt.current = null;
    const change = list.current?.querySelectorAll<HTMLElement>("[data-change]");
    (change?.[at] ?? add.current)?.focus();
  });

  /** Take what is typed, or close the field without it. */
  const type = useCallback(
    (next: Typing | null) => {
      if (next?.text.trim()) keepDraft(key, next);
      else forgetDraft(key);
      latest.current = next;
      setTyping(next);
      setRefused(null);
    },
    [key],
  );

  /** Say that a change without a field of its own was not kept. */
  const sayRefused = ({ what, help }: Refused) =>
    say({ text: `${what} ${help}`, stays: "refused" });

  /** Keep either list. Undo must not replace a change that came in after the decision. */
  async function decide(event: MouseEvent, putBack: boolean) {
    if (!section || !before || deciding || event.detail > 1) return;
    const pressed = event.currentTarget;
    const panel = pressed.closest("section");
    const { items, version } = section;
    const decision = putBack ? "put_back" : "keep";
    const [chosen, other] = putBack
      ? [before.items, items]
      : [items, before.items];
    setDeciding(true);
    try {
      const savedVersion = await replace(name, version, chosen, decision);
      onceGone(pressed, () => panel?.querySelector("button")?.focus());
      const again = putBack && (await jobsAgain(name));
      say({
        text: putBack ? (
          <>Put the old list back.{again}</>
        ) : (
          "Kept the current list."
        ),
        actions: [
          {
            label: putBack ? "Undo" : "Put it back",
            undo: putBack,
            run: () =>
              void replace(name, savedVersion, other).catch((cause) =>
                sayRefused(refusedBy(cause)),
              ),
          },
        ],
      });
    } catch (cause) {
      sayRefused(refusedBy(cause));
    } finally {
      setDeciding(false);
    }
  }

  /** Close the field; the focus goes back to where it was opened. */
  function close(index: number) {
    focusAt.current = index < 0 ? items.length : index;
    type(null);
  }

  /**
   * Keep what is typed. After a new sentence the next one can follow. What is
   * typed before the answer comes stays in the field, whatever the answer is.
   */
  async function keep(sent: Typing) {
    const { index, original, text, scope } = sent;
    const before = items[index];
    const draft: Statement = { text: text.trim(), scope };
    if (keeping) return;
    if (
      !draft.text ||
      (original === draft.text &&
        (!writing || (before?.scope || "all") === scope))
    )
      return close(index);
    // The list shows it from now on: a changed one is found by its new words.
    if (original !== null) type({ ...sent, original: draft.text });
    setKeeping(true);
    const no = await change(name, (items) =>
      saved(items, draft, index, original),
    );
    setKeeping(false);
    const now = latest.current;
    if (no) {
      type({ ...(now ?? sent), original });
      return setRefused(no);
    }
    if (original === null) {
      if (!now) return;
      return type({
        ...NEW,
        scope,
        text: now.text.startsWith(text)
          ? now.text.slice(text.length).trimStart()
          : now.text,
      });
    }
    if (now?.text === text && now.scope === scope) close(index);
    const again = await jobsAgain(name);
    say({
      text: <>Changed.{again}</>,
      actions: before && [
        {
          label: "Undo",
          undo: true,
          run: () =>
            void change(name, (items) =>
              saved(items, before, index, draft.text),
            ).then((no) => no && sayRefused(no)),
        },
      ],
    });
  }

  /** Take one out, with a way back to its place. */
  async function takeOut(index: number) {
    const item = items[index];
    focusAt.current = index;
    type(null);
    const no = await change(name, (items) => removed(items, index, item.text));
    if (no) return sayRefused(no);
    const again = await jobsAgain(name);
    say({
      text: (
        <>
          Took out <strong>“{itemName(item.text, 32)}”</strong>.{again}
        </>
      ),
      actions: [
        {
          label: "Undo",
          undo: true,
          run: () =>
            void change(name, (items) => [
              ...items.slice(0, index),
              item,
              ...items.slice(index),
            ]).then((no) => no && sayRefused(no)),
        },
      ],
    });
  }

  /** Put one into another section. It is there before it goes here. */
  async function send(index: number, to: SectionName) {
    const item = items[index];
    focusAt.current = index;
    type(null);
    const no =
      (await change(to, (items) => [...items, { text: item.text }])) ??
      (await change(name, (items) => removed(items, index, item.text)));
    if (no) return sayRefused(no);
    say({
      text: (
        <>
          Moved it to <strong>{sectionInfo(to).title}</strong>.
        </>
      ),
    });
  }

  /** Put one in another place of the list. */
  function move(from: number, to: number) {
    const item = items[from];
    focusAt.current = to;
    void change(name, (items) => {
      const at = placeOf(items, from, item.text);
      return at < 0 ? items : reordered(items, at, to);
    }).then((no) => no && sayRefused(no));
  }
  const order = useOrder(list, items, move);

  /** The keys of a row, while its button has the focus. */
  function onRowKey(index: number, event: KeyboardEvent<HTMLElement>) {
    if (event.altKey) return order.onKeyDown(index, event);
    if (event.metaKey || event.ctrlKey) return;
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (step) {
      event.preventDefault();
      list.current
        ?.querySelectorAll<HTMLElement>("[data-change]")
        [index + step]?.focus();
    } else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      void takeOut(index);
    }
  }

  /** What else can be done with the sentence that is open. */
  const more = (index: number): MenuItem[] => [
    {
      label: "Move up",
      disabled: index === 0,
      run: () => {
        type(null);
        move(index, index - 1);
      },
    },
    {
      label: "Move down",
      disabled: index === items.length - 1,
      run: () => {
        type(null);
        move(index, index + 1);
      },
    },
    ...SECTIONS.filter((section) => section.name !== name).map((section) => ({
      label: `Move to ${section.title}`,
      run: () => void send(index, section.name),
    })),
    { label: "Take it out", last: true, run: () => void takeOut(index) },
  ];

  // The place of the open sentence; elsewhere it may have moved or gone.
  const at =
    typing?.original == null
      ? -1
      : placeOf(items, typing.index, typing.original);
  const editor = typing && (
    <Editor
      typing={typing}
      scoped={writing}
      example={items.length ? undefined : examples[0].text}
      more={at < 0 ? undefined : more(at)}
      refused={refused}
      keeping={keeping}
      onChange={type}
      onKeep={() => void keep(typing)}
      onCancel={() => close(at)}
    />
  );
  return (
    <section className="stack s" aria-labelledby={id}>
      <h2 className="ch-sign" id={id}>
        {title}
      </h2>
      <p>{note}</p>
      {children}
      {before && (
        <details key={section.version} className="tucked any">
          <summary>
            {before.by.replace(/^agent:/, "")} changed this list{" "}
            {ago(before.at)}. See the old list.
          </summary>
          <div className="stack s">
            <ul className="ch-rows pr-rows" aria-label="Earlier list">
              {before.items.map((item, index) => (
                <li className="ch-row" key={index}>
                  <span className="pr-text any">{words(item)}</span>
                </li>
              ))}
            </ul>
            <p>Putting it back removes what was added or changed since.</p>
            <div className="ch-acts">
              <Button
                disabled={deciding || keeping}
                onClick={(event) => void decide(event, true)}
              >
                Put it back
              </Button>
              <TextButton
                disabled={deciding || keeping}
                onClick={(event) => void decide(event, false)}
              >
                Keep current list
              </TextButton>
            </div>
            <strong>Current list</strong>
          </div>
        </details>
      )}
      {items.length > 0 ? (
        <ul className="ch-rows pr-rows" ref={list} aria-labelledby={id}>
          {order.shown.map((item, index) => (
            <li
              className={typing && index === at ? undefined : "ch-row"}
              key={`${item.text}#${order.shown.slice(0, index).filter((other) => other.text === item.text).length}`}
              data-dragged={order.dragged === index || undefined}
              onKeyDown={(event) => {
                if ((event.target as HTMLElement).dataset.change !== undefined)
                  onRowKey(index, event);
              }}
            >
              {typing && index === at ? (
                editor
              ) : (
                <>
                  <span
                    className="ch-grip"
                    aria-hidden="true"
                    onPointerDown={(event) => order.start(index, event)}
                  />
                  <span className="grow pr-text">{words(item)}</span>
                  <TextButton
                    data-change=""
                    disabled={keeping}
                    aria-label={`Change “${itemName(item.text)}”`}
                    aria-keyshortcuts="Delete Alt+ArrowUp Alt+ArrowDown"
                    onClick={() =>
                      type({
                        index,
                        original: item.text,
                        text: item.text,
                        scope: item.scope || "all",
                      })
                    }
                  >
                    Change
                  </TextButton>
                </>
              )}
            </li>
          ))}
        </ul>
      ) : (
        !typing && (
          <div>
            <p className="ch-soft">Nothing yet. For example:</p>
            <ul className="pr-examples">
              {examples.map(({ text }) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        )
      )}
      {typing && at < 0 ? (
        editor
      ) : (
        <div>
          <Button
            ref={add}
            aria-label={`${toAdd} to ${title}`}
            onClick={() => type(NEW)}
          >
            {toAdd}
          </Button>
        </div>
      )}
    </section>
  );
}

/** The field of a sentence. Enter keeps it, Escape leaves it as it was. */
function Editor({
  typing,
  scoped,
  example,
  more,
  refused,
  keeping,
  onChange,
  onKeep,
  onCancel,
}: {
  typing: Typing;
  /** Whether it can hold for CVs or for letters only. */
  scoped: boolean;
  example?: string;
  more?: MenuItem[];
  refused: Refused | null;
  keeping: boolean;
  onChange: (typing: Typing) => void;
  onKeep: () => void;
  onCancel: () => void;
}) {
  const adding = typing.original === null;
  return (
    <form
      className="stack pr-edit"
      aria-label={adding ? "A new sentence" : "Change a sentence"}
      onSubmit={(event) => {
        event.preventDefault();
        onKeep();
      }}
    >
      <Textarea
        autoFocus
        rows={2}
        maxLength={2000}
        aria-label="Sentence"
        placeholder={example}
        value={typing.text}
        onFocus={(event) => {
          const end = event.target.value.length;
          event.target.setSelectionRange(end, end);
        }}
        onChange={(event) => onChange({ ...typing, text: event.target.value })}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            onKeep();
          } else if (event.key === "Escape") {
            event.preventDefault();
            onCancel();
          }
        }}
      />
      {scoped && (
        <PickOne
          label="It holds for"
          options={SCOPES}
          value={typing.scope}
          onChange={(scope) => onChange({ ...typing, scope })}
        />
      )}
      {refused && <Trouble short={refused.what}>{refused.help}</Trouble>}
      <div className="ch-acts">
        <Button
          main
          type="submit"
          disabled={!typing.text.trim()}
          busy={keeping && "Keeping it"}
        >
          Keep it
        </Button>
        <TextButton onClick={onCancel}>
          {adding && !typing.text ? "Done" : "Cancel"}
        </TextButton>
        {more && <Menu name="More for this sentence" items={more} />}
      </div>
    </form>
  );
}
