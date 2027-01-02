import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, onDevice, type Schema } from "../../api/client";
import { useAnswer } from "./useAnswer";
import { Button, CloseButton, TextButton } from "../../ui/Button";
import { dropDraft, keepDraft, readDraft } from "../../ui/drafts";
import { Field, Textarea } from "../../ui/Field";
import { useOffline } from "../../ui/Frame";
import { formatNumber, inert } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Sheet } from "../../ui/Sheet";
import { Trouble, Waiting } from "../../ui/Trouble";
import { refusal } from "../applications/words";
import { usesWords, PROGRAMS, type Provider } from "./programs";
import { AllowHarness } from "./AllowHarness";
import { Startup } from "./Startup";
import { conversation } from "./talk";
import { NoHarness, useHarness } from "./useHarness";
import "./chat.css";

type Message = Schema<"ChatMessage"> | Schema<"ProfileMessage">;
type Preview = Schema<"ChatPreview"> | Schema<"ProfilePreview">;
export type ChatAction = "preview" | "send" | "stop" | "clear";

/** Only paragraphs, lists and bold. All other punctuation stays on paper. */
export function words(text: string) {
  const blocks: { tag: "p" | "ol" | "ul"; lines: string[]; start?: number }[] =
    [];
  for (const line of inert(text).split("\n")) {
    const prefix = /^\s*([-*]|\d+[.)])\s+/.exec(line);
    const tag = !prefix ? "p" : prefix[1].length === 1 ? "ul" : "ol";
    if (!line.trim()) continue;
    const start = tag === "ol" ? parseInt(prefix![1], 10) : undefined;
    const last = blocks.at(-1);
    if (
      tag === "p" ||
      last?.tag !== tag ||
      (start !== undefined && start !== last.start! + last.lines.length)
    )
      blocks.push({ tag, lines: [], start });
    blocks.at(-1)!.lines.push(line.slice(prefix?.[0].length));
  }
  return blocks.map(({ tag: Tag, lines, start }, i) => (
    <Tag key={i} start={start}>
      {lines.map((line, j) => {
        const parts = line
          .split(/(\*\*[^*]+\*\*)/)
          .map((part, k) =>
            k % 2 ? <strong key={k}>{part.slice(2, -2)}</strong> : part,
          );
        return Tag === "p" ? parts : <li key={j}>{parts}</li>;
      })}
    </Tag>
  ));
}

/** The person’s own message without interpreting formatting. A new talk of the harness begins at it. */
export function MyWords({
  first,
  children,
}: {
  first: boolean;
  children: ReactNode;
}) {
  return (
    <>
      {first && (
        <p className="ch-soft">
          New talk. The harness does not know the messages above.
        </p>
      )}
      <div className="chat-me stack s">{children}</div>
    </>
  );
}

/** Where the talk lies, unless a device reads this, and why a later message shows so little. */
export const Kept = ({ shown }: { shown?: Preview }) => (
  <>
    {!onDevice && (
      <p>
        The harness keeps this talk on this computer, so that it can go on. Chai
        deletes it there when you delete the talk.
      </p>
    )}
    {shown?.continues && (
      <p>The harness already has the rest. This is what is new.</p>
    )}
  </>
);

/** Say the same thing on the page and in the final announcement. */
export function interruption(m: Message) {
  const message =
    m.state === "stopped" && !m.message
      ? "Stopped. This can also happen when chai restarts."
      : m.message;
  if (!message) return null;
  const [first, ...rest] = message.split(/(?<=\.) /);
  return (
    <p>
      <strong>{first}</strong> {rest.join(" ")}
    </p>
  );
}

/** Bind the provider, pending answer and unsent draft to just this conversation. */
export function useChat<M extends Message>(
  messages: M[],
  id?: string,
  sent = false,
  question?: string,
) {
  const last = messages.at(-1);
  const stream = useAnswer(id, messages);

  /** A reply can stop before the program confirms receipt. */
  function delivery(index: number) {
    const person = messages[index];
    const state = messages[index + 1]?.state;
    if (person?.by === "person" && (state === "failed" || state === "stopped"))
      return person.delivered;
  }

  const delivered = delivery(messages.length - 2);
  const retry =
    delivered === false ||
    (delivered &&
      last?.state === "failed" &&
      (!question || ("question_id" in last && question === last.question_id)))
      ? messages.at(-2)
      : undefined;

  /** The visible receipt also belongs in the single announcement of the reply. */
  function receipt(index: number) {
    const confirmed = delivery(index - 1);
    if (confirmed === false) return "Not sent.";
    if (confirmed === null)
      return "Chai does not know whether your message arrived.";
  }

  const harness = useHarness(!sent, last?.provider);
  const { check, pick, provider } = harness;
  const [more, setMore] = useState(false);
  const key = conversation(id).draft;
  const [typed, setText] = useState(() => readDraft(key, ""));
  const text = typed ?? retry?.text ?? "";
  /** What was pressed waits for the yes to this harness. */
  const [asking, ask] = useState<{ provider: Provider; again: () => void }>();
  /** Whether chai may send now. Without a yes the question comes, and the words stay. */
  async function mayGo(shown: Preview, again: () => void) {
    if (shown.code || !shown.account)
      throw new ApiError(
        {
          code: shown.code ?? undefined,
          message:
            shown.message ?? "Chai could not check your sign-in. Try again.",
        },
        409,
      );
    if (!shown.allowed) {
      // The question names the account of this preview, not one read earlier.
      await check.mutateAsync(false);
      pick(provider);
      setMore(false);
      ask({ provider, again });
    }
    return shown.allowed;
  }
  const limit = id === undefined ? 20_000 : 2_000;
  const length = [...text].length;
  const tooLong = length > limit;
  const input = useRef<HTMLTextAreaElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const bottom = useRef(true);
  /** Leave the composer ready for the next turn after a successful send. */
  function submitted() {
    setText(null);
    dropDraft(key);
    input.current?.focus();
  }
  return {
    profile: id === undefined,
    messages,
    sent,
    stream,
    delivered,
    retry,
    receipt,
    ...harness,
    asking: asking?.provider === provider ? asking : undefined,
    ask,
    mayGo,
    more,
    setMore,
    typed,
    setText,
    text,
    tooLong,
    length,
    limit,
    input,
    box,
    bottom,
    submitted,
    /** An empty field suppresses the failed message until the sheet is reopened. */
    type(next: string) {
      setText(next);
      if (next) keepDraft(key, next);
      else dropDraft(key);
    },
  };
}

/** Who gets the text, with which model and as which account. */
export function ChatAccount({
  shown,
  program,
  provider,
}: {
  shown: Preview;
  program?: Schema<"AIProgram">;
  provider: Provider;
}) {
  const { account } = shown;
  const { company, name } = PROGRAMS[provider];
  const signedIn =
    !account || typeof account === "string"
      ? account
      : [account.email, account.workspace].filter(Boolean).join(", ");
  return (
    <>
      <h2 className="ch-sign">What goes to {company}</h2>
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
      {!shown.code && account && <Startup id={provider} program={program} />}
      {shown.message && <p role="alert">{shown.message}</p>}
    </>
  );
}

/** Keep the same tab order, question and composer in both places. */
export function ChatSheet({
  state,
  talk,
  action,
  preview,
  back,
  goes,
  children,
  reminder,
  attached,
  search,
  retrying,
  wordless = false,
  phone,
  active,
  close,
  request,
}: {
  state: ReturnType<typeof useChat>;
  talk: {
    data?: { version: number };
    error: Error | null;
    refetch: () => Promise<unknown>;
  };
  action: {
    isPending: boolean;
    error: Error | null;
    mutate: (what: ChatAction) => void;
  };
  preview?: Preview;
  back: (stayOpen?: boolean) => void;
  /** What See what goes shows. */
  goes: ReactNode;
  children: ReactNode;
  reminder?: ReactNode;
  attached?: ReactNode;
  search?: ReactNode;
  retrying: boolean;
  /** A question chosen on the form can go without words. */
  wordless?: boolean;
  phone: boolean;
  active: boolean;
  close: () => void;
  request?: object;
}) {
  const {
    messages,
    sent,
    ai,
    provider,
    missing,
    others,
    choosing,
    more,
    text,
    tooLong,
    length,
    limit,
    input,
    box,
    bottom,
  } = state;
  const last = messages.at(-1);
  const writing = state.stream.answering?.id;
  const [clearing, clear] = useState<number>();
  const changed = state.profile && clearing !== talk.data?.version;
  const offline = useOffline() && state.profile;
  const unavailable = choosing || !!missing || tooLong || !ai.data || offline;
  /** The yes sends the words that stand in the field, so they stay as they are until then. */
  const waiting = !writing && !missing && state.asking;
  const asking = !more && waiting;

  const loaded = !!talk.data;
  const dialog = useRef<HTMLDialogElement>(null);
  const busy = action.isPending;
  const cannotSend = unavailable || (!text.trim() && !wordless);
  const touch = matchMedia("(pointer: coarse)").matches;
  useLayoutEffect(() => {
    const modal = dialog.current;
    if (!active || !modal) return;
    modal.showModal();
    return () => modal.close();
  }, [active, phone]);
  useLayoutEffect(() => {
    const list = box.current;
    if (!list || !active) return;
    if (!more && bottom.current) list.scrollTop = list.scrollHeight;
  }, [
    messages,
    active,
    more,
    phone,
    writing,
    text,
    box,
    bottom,
    reminder,
    asking,
  ]);

  useLayoutEffect(() => {
    if (!active || !loaded) return;
    if (!phone)
      box.current
        ?.closest(".desk-beside")
        ?.scrollIntoView({ block: "nearest" });
    if (request) input.current?.focus({ preventScroll: true });
  }, [active, loaded, request, phone, box, input]);

  useLayoutEffect(() => {
    if (more && active && box.current) {
      box.current.scrollTop = 0;
      box.current.focus({ preventScroll: true });
    }
  }, [more, preview, active, box]);

  /** A delivered turn stays in the talk. Trying again starts a new one. */
  function sendLabel() {
    if (writing) return "Stop";
    if (retrying) return "Send again";
    return state.retry && state.delivered && state.typed === null
      ? "Try again"
      : "Send";
  }
  const prompt = "Write to chai";
  const enterSends = !more && !writing && !busy && !asking && !cannotSend;
  const sheet = (
    <Sheet
      className={
        state.profile
          ? "chat any profile-talk"
          : sent
            ? "chat any chat-sent"
            : "chat any"
      }
      title={
        (missing && !last) || choosing
          ? "Chai"
          : `Chai, with ${PROGRAMS[provider].name}`
      }
      end={
        <span className="ch-acts">
          {loaded && (
            <TextButton
              disabled={busy || choosing}
              onClick={() => (more ? back() : action.mutate("preview"))}
            >
              {more ? "Back" : "See what goes"}
            </TextButton>
          )}
          {(phone || state.profile) && <CloseButton onClick={close} />}
        </span>
      }
    >
      {offline && (
        <p role="alert">
          You’re offline. Your draft stays here until you can connect to chai.
        </p>
      )}
      {!talk.data ? (
        talk.error ? (
          <Trouble
            title="Could not read the talk"
            onRetry={() => void talk.refetch()}
          />
        ) : (
          <Waiting>Reading the talk</Waiting>
        )
      ) : (
        <>
          <div
            className="stack talk"
            ref={box}
            tabIndex={0}
            role="region"
            aria-label="Messages"
            onScroll={({ currentTarget: el }) => {
              if (!more)
                bottom.current =
                  el.scrollHeight - el.scrollTop - el.clientHeight < 8;
            }}
          >
            {more && (
              <>
                {goes}
                {!sent && (
                  <div className="ch-acts">
                    {(!preview || preview.code) &&
                      !writing &&
                      !unavailable &&
                      (!state.profile || text.trim()) && (
                        <Button
                          disabled={busy}
                          onClick={() => action.mutate("preview")}
                        >
                          Read again
                        </Button>
                      )}
                    {others.map((other) => (
                      <TextButton
                        key={other}
                        disabled={busy || !!writing}
                        onClick={() => {
                          state.pick(other);
                          back(true);
                        }}
                      >
                        Ask {PROGRAMS[other].name}
                      </TextButton>
                    ))}
                    {!!messages.length && !writing && (
                      <TextButton
                        atComputer
                        disabled={busy}
                        onClick={() => clear(talk.data!.version)}
                      >
                        Delete the talk
                      </TextButton>
                    )}
                  </div>
                )}
                {clearing !== undefined && !sent && !writing && (
                  <Over
                    title="Delete the talk"
                    onClose={() => clear(undefined)}
                  >
                    <h2 className="ch-sign">Delete this talk?</h2>
                    {changed && (
                      <p role="alert">
                        This talk changed. Read it again before deleting it.
                      </p>
                    )}
                    <p>
                      {`Chai deletes it here and in the harness. Your ${state.profile ? "saved profile changes" : "kept answers"} stay.`}
                    </p>
                    <div className="foot">
                      <TextButton data-focus onClick={() => clear(undefined)}>
                        Keep it
                      </TextButton>
                      <Button
                        disabled={busy || changed}
                        onClick={() => {
                          clear(undefined);
                          action.mutate("clear");
                        }}
                      >
                        Delete the talk
                      </Button>
                    </div>
                  </Over>
                )}
              </>
            )}
            <div className="chat-history" hidden={more}>
              {children}
            </div>
            {asking && (
              <AllowHarness
                id={provider}
                program={ai.data![provider]}
                focus
                onAllowed={() => {
                  state.ask(undefined);
                  asking.again();
                }}
                onNotNow={() => {
                  state.ask(undefined);
                  input.current?.focus();
                }}
              />
            )}
            {!sent && !writing && (missing || ai.error) && (
              <NoHarness harness={state} others={!more} />
            )}
            {!sent && !more && reminder && (
              <p className="ch-soft chat-reminder">{reminder}</p>
            )}
          </div>
          <div className="unseen" role="status" aria-atomic="true">
            {last?.by === "chai" && last.state !== "writing" && (
              <>
                {"parts" in last
                  ? last.parts.map((p) => p.text).join(" ")
                  : last.text}{" "}
                {state.receipt(messages.length - 1)}
                {interruption(last)}
              </>
            )}
          </div>
          <div className="stack s chat-write">
            {action.error && (
              <p role="alert">
                {state.profile &&
                action.error instanceof ApiError &&
                action.error.currentVersion !== undefined
                  ? "This talk changed in another window. Read it again before you go on."
                  : refusal(action.error)}
              </p>
            )}
            {writing && state.stream.broken && (
              <Trouble
                title="The connection broke"
                onRetry={() => {
                  void talk.refetch();
                  state.stream.retryStream();
                }}
              >
                Read the talk again.
              </Trouble>
            )}
            {sent ? (
              <p>
                You can still read this talk. Chai writes nothing more in it.
              </p>
            ) : (
              <>
                {attached}
                <Field
                  label={prompt}
                  hint={
                    state.profile && length >= limit * 0.9
                      ? `${formatNumber(length)} of ${formatNumber(limit)} characters`
                      : !phone &&
                        !touch &&
                        "Enter sends. Shift+Enter starts a new line."
                  }
                  error={
                    tooLong &&
                    `Write at most ${formatNumber(limit)} characters.`
                  }
                >
                  <div className="chat-input">
                    <Textarea
                      ref={input}
                      rows={phone ? 1 : 2}
                      placeholder={phone ? prompt : undefined}
                      value={text}
                      onKeyDown={(e) => {
                        if (
                          e.key !== "Enter" ||
                          e.shiftKey ||
                          e.nativeEvent.isComposing ||
                          e.keyCode === 229 ||
                          touch
                        )
                          return;
                        e.preventDefault();
                        if (enterSends && !e.repeat) action.mutate("send");
                      }}
                      readOnly={busy || !!waiting}
                      onChange={(e) => {
                        const next = e.target.value;
                        if (more && !busy) back();
                        state.type(next);
                      }}
                    />
                    {search}
                  </div>
                </Field>
                <Button
                  main={!writing}
                  busy={busy && "Working"}
                  disabled={!writing && (cannotSend || !!asking)}
                  onClick={(e) => {
                    if (e.detail < 2) action.mutate(writing ? "stop" : "send");
                  }}
                >
                  {sendLabel()}
                </Button>
              </>
            )}
          </div>
        </>
      )}
    </Sheet>
  );
  return phone ? (
    <dialog
      className="chat-phone"
      aria-label="Chai"
      ref={dialog}
      onCancel={(e) => {
        if (e.target !== e.currentTarget) return;
        e.preventDefault();
        close();
      }}
    >
      {sheet}
    </dialog>
  ) : (
    sheet
  );
}
