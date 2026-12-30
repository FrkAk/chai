import { useLayoutEffect, useRef, useState } from "react";
import { api, ApiError, call, type Schema } from "../../api/client";
import { afterRefusal, useAi, useCheckAi } from "../../query/ai";
import { useApiMutation } from "../../query/mutation";
import { useMatching } from "../../query/shell";
import { useAnswer } from "./useAnswer";
import { Button, CloseButton, TextButton } from "../../ui/Button";
import { dropDraft, keepDraft, readDraft } from "../../ui/drafts";
import { Field, Textarea } from "../../ui/Field";
import { useSettled } from "../../ui/useSettled";
import { inert } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Sheet } from "../../ui/Sheet";
import { Trouble, Waiting } from "../../ui/Trouble";
import type { Application } from "../applications/data";
import { refusal } from "../applications/words";
import {
  DETAILS,
  PROGRAMS,
  notReady,
  chooseAi,
  PROVIDERS,
  type Provider,
} from "../ai/programs";
import { Get } from "../ai/Get";
import { firstAi } from "../ai/firstAi";
import { Disclosure, Search, Sources } from "./ChatWeb";
import { sheet as loadSheet } from "./sheets";
import { chat, useTalk } from "./talk";
import "./chat.css";

const Draft = loadSheet("Draft", () => import("./Draft"));

type Target = Pick<Schema<"ChatKeep">, "message_id" | "part">;
type Preview = Schema<"ChatPreview"> & {
  target?: Target;
  question?: string | null;
};

/** Only paragraphs, lists and bold. All other punctuation stays on paper. */
function words(text: string) {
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

/** Say the same thing on the page and in the final announcement. */
function interruption(m: Schema<"ChatMessage">) {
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

/** One application, including an answer still being written after a reload. */
export default function Chat({
  app,
  question: request,
  forget,
  phone,
  active,
  close,
}: {
  app: Application;
  question?: { id?: string };
  forget: () => void;
  phone: boolean;
  active: boolean;
  close: () => void;
}) {
  const { id } = app;
  const question = request?.id;
  const talk = useTalk(id);
  const [switched, announce] = useState(0);
  const changed = useSettled(switched, 2500) !== switched;
  const search = talk.data?.search ?? true;
  const { messages = [], read_only, version = 0 } = talk.data ?? {};
  const last = messages.at(-1);
  const { answering, broken, retryStream } = useAnswer(id, messages);
  const writing = answering?.id;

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
      (!question || question === last.question_id))
      ? messages.at(-2)
      : undefined;

  /** The visible receipt also belongs in the single announcement of the reply. */
  function receipt(index: number) {
    const confirmed = delivery(index - 1);
    if (confirmed === false) return "Not sent.";
    if (confirmed === null)
      return "Chai does not know whether your message arrived.";
  }

  const sent = read_only || app.stage !== "shortlisted";
  const full =
    messages.filter((m) => m.by === "person" && m.delivered).length >= 30;
  const ai = useAi(!sent);
  const check = useCheckAi();
  const [picked, pick] = useState<Provider>();
  const checks = useMatching();
  const initial = firstAi()?.provider;
  const first = PROVIDERS.find((one) => one === initial);
  const preferred = first ?? checks.data?.harness ?? null;
  const choice = chooseAi(ai.data, preferred);
  const provider =
    picked ??
    last?.provider ??
    choice.chosen ??
    PROVIDERS.find((id) => ai.data?.[id].state === "signed_in") ??
    PROVIDERS.find((id) => ai.data?.[id].state !== "not_installed") ??
    PROVIDERS[0];
  const choosing = !picked && !last && (!checks.data || !ai.data);
  const others = PROVIDERS.filter(
    (id) => id !== provider && ai.data?.[id].state !== "not_installed",
  );
  const missing = ai.data && notReady(ai.data[provider], provider);
  const [shownBefore, show] = useState<Preview>();
  const [more, setMore] = useState(false);
  const [clearing, clear] = useState(false);
  const key = "chat-" + id;
  const [typed, setText] = useState(() => readDraft(key, ""));
  const text = typed ?? retry?.text ?? "";
  const question_id =
    question ?? (typed === null ? retry?.question_id : undefined);
  const retry_id =
    delivered === false &&
    retry?.text === text &&
    retry.question_id === (question_id ?? null)
      ? retry.id
      : undefined;
  const [previous, remember] = useState(request);
  if (previous !== request) {
    remember(request);
    show(undefined);
    setMore(false);
  }
  const preview =
    shownBefore?.question === question_id ? shownBefore : undefined;
  const selected = app.questions.find((q) => q.id === question_id);
  const label = selected?.label ?? "Question removed";
  const target = preview?.target;
  const program = ai.data?.[provider];
  /** A preview can be newer than the cached list of hooks and servers. */
  const changedLogin = ({ account }: Preview) =>
    provider === "antigravity" &&
    !!account &&
    (typeof account === "string" ||
      !account.login_version ||
      account.login_version !== program?.login_version);
  const moved = preview && changedLogin(preview);
  const readOnly = preview && (!!preview.code || !preview.account || moved);

  const loaded = !!talk.data;
  const tooLong = [...text].length > 2000;
  const input = useRef<HTMLTextAreaElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const bottom = useRef(true);
  const path = { application_id: id };
  const action = useApiMutation({
    touches: [],
    mutationFn: async (
      what: "send" | "preview" | "stop" | "clear" | "switch" | Target,
    ) => {
      let expected_version = version;
      if (what === "switch") {
        const updated = await call(
          api.PATCH(chat, {
            params: { path },
            body: { expected_version, search: !search },
          }),
        );
        show(undefined);
        await talk.refetch();
        announce(updated.version);
        if (!more) return;
        expected_version = updated.version;
      }
      if (what === "stop") {
        box.current?.focus({ preventScroll: true });
        await call(
          api.POST(`${chat}/{message_id}/stop`, {
            params: {
              path: { ...path, message_id: writing! },
              query: { expected_version },
            },
          }),
        );
      } else if (what === "clear") {
        await call(
          api.DELETE(chat, { params: { path, query: { expected_version } } }),
        );
        pick(undefined);
        forget();
      } else {
        const again = typeof what === "object" ? what : target;
        const body = {
          expected_version,
          provider,
          text: again || tooLong ? "" : text,
          ...(again ?? { question_id, retry_id }),
        };
        const shown: Preview =
          what !== "switch" && preview && !readOnly
            ? preview
            : await call(
                api.POST(`${chat}/preview`, { params: { path }, body }),
              );
        const refresh = changedLogin(shown);
        if (refresh) await check.mutateAsync(false);
        if (
          refresh ||
          what !== "send" ||
          shown.code ||
          !shown.account ||
          (shown !== preview && (!shown.allowed || !!again || readOnly))
        ) {
          pick(provider);
          show({ ...shown, target: again, question: question_id });
          setMore(true);
          return;
        }
        const route = again ? `${chat}/recheck` : chat;
        await call(
          api.POST(route, {
            params: { path },
            body: {
              ...body,
              digest: shown.digest,
              account: shown.account,
              allow: shown === preview && !shown.allowed,
            },
          }),
        );
        if (!again) {
          setText(null);
          dropDraft(key);
          input.current?.focus();
        }
      }
      bottom.current = true;
      await talk.refetch();
      show(undefined);
      setMore(false);
    },
    onError: (error) => {
      if (error instanceof ApiError) void afterRefusal(error.code);
      void talk.refetch();
      show(undefined);
      setMore(true);
    },
  });
  const busy = action.isPending;
  const toggle = () => action.mutate("switch");
  const unavailable = choosing || !!missing || tooLong || !ai.data;
  const cannotSend = unavailable || (!text.trim() && !question_id);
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
  }, [messages, active, more, phone, writing, text, changed, search]);

  useLayoutEffect(() => {
    if (!active || !loaded) return;
    if (!phone)
      box.current
        ?.closest(".desk-beside")
        ?.scrollIntoView({ block: "nearest" });
    if (request) input.current?.focus({ preventScroll: true });
  }, [active, loaded, request, phone]);

  useLayoutEffect(() => {
    if (more && active && box.current) {
      box.current.scrollTop = 0;
      box.current.focus({ preventScroll: true });
    }
  }, [more, preview, active]);

  /** Return to the same words after reading the permission or switching programs. */
  function back() {
    setMore(false);
    clear(false);
    show(undefined);
    action.reset();
  }

  const recheck = !!target && !writing;
  /** A delivered turn stays in the talk. Trying again starts a new one. */
  function sendLabel() {
    if (writing) return "Stop";
    if (readOnly) return "Read again";
    if (preview && !preview.allowed)
      return recheck ? "Allow and check" : "Allow and send";
    if (recheck) return "Check again";
    if (retry_id) return "Send again";
    return retry && delivered && typed === null ? "Try again" : "Send";
  }
  const prompt = "Write to chai";
  const enterSends = !more && !writing && !busy && !cannotSend;
  const sheet = (
    <Sheet
      className={sent ? "chat any chat-sent" : "chat any"}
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
          {phone && <CloseButton onClick={close} />}
        </span>
      }
    >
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
                {action.error && (
                  <p role="alert">
                    {provider === "antigravity" &&
                    action.error instanceof ApiError &&
                    action.error.code === "account_changed"
                      ? DETAILS.antigravity.changed.what
                      : refusal(action.error)}
                  </p>
                )}
                {moved ? (
                  <p role="alert">
                    {DETAILS.antigravity.changed.what} Read again before you
                    allow it.
                  </p>
                ) : preview ? (
                  <>
                    {tooLong && !target && (
                      <p>Your message is too long and is left out here.</p>
                    )}
                    <Disclosure
                      shown={preview}
                      program={program}
                      provider={provider}
                      busy={busy}
                      change={sent || target ? undefined : toggle}
                    />
                  </>
                ) : (
                  <p>
                    {PROGRAMS[provider].company} gets the ad, your checked
                    facts, your Writing rules except those for CVs, the form
                    questions and this talk. Check the exact text before you
                    agree.
                  </p>
                )}
                {!sent && (
                  <div className="ch-acts">
                    {!preview && !writing && !full && !unavailable && (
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
                          pick(other);
                          show(undefined);
                          action.reset();
                        }}
                      >
                        Ask {PROGRAMS[other].name}
                      </TextButton>
                    ))}
                    {!!messages.length && !writing && (
                      <TextButton disabled={busy} onClick={() => clear(true)}>
                        Delete the talk
                      </TextButton>
                    )}
                  </div>
                )}
                {clearing && !sent && !writing && (
                  <Over title="Delete the talk" onClose={() => clear(false)}>
                    <h2 className="ch-sign">
                      Delete the talk and its permission?
                    </h2>
                    <p>Your kept answers stay.</p>
                    <div className="foot">
                      <TextButton data-focus onClick={() => clear(false)}>
                        Keep it
                      </TextButton>
                      <Button
                        disabled={busy}
                        onClick={() => {
                          clear(false);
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
              {!messages.length && (
                <>
                  <h2 className="ch-sign">Ask about this job</h2>
                  <p>Paste a question from their form, or just ask.</p>
                </>
              )}
              {messages.map((m, index) =>
                m.id === retry_id ? null : m.by === "person" ? (
                  <div className="chat-me desk-words stack s" key={m.id}>
                    {m.question_id && (
                      <strong className="chat-question">
                        {app.questions.find((q) => q.id === m.question_id)
                          ?.label ?? "A question on their form"}
                      </strong>
                    )}
                    {inert(m.text ?? "")}
                    {m.delivered &&
                      m.as_sent?.replace(/\s+/g, " ").trim() !==
                        m.text?.replace(/\s+/g, " ").trim() && (
                        <p>What went: {inert(m.as_sent ?? "")}</p>
                      )}
                  </div>
                ) : (
                  <div className="stack s" key={m.id}>
                    {m.parts.map((part, i) => (
                      <div className="stack s" key={i}>
                        {part.kind === "talk" ? (
                          words(part.text)
                        ) : (
                          <Draft
                            app={app}
                            message={m}
                            part={i}
                            sent={sent}
                            kept={Object.entries(talk.data!.kept).some(
                              ([id, k]) =>
                                k.message_id === m.id &&
                                k.part === i &&
                                app.answers[id] === part.text,
                            )}
                            onKept={() => {
                              if (m.question_id === question_id) forget();
                            }}
                            checkingDisabled={!!writing || busy}
                            check={() =>
                              action.mutate({ message_id: m.id, part: i })
                            }
                          />
                        )}
                      </div>
                    ))}
                    {receipt(index) && <strong>{receipt(index)}</strong>}
                    <Sources message={m} />
                    {interruption(m)}
                  </div>
                ),
              )}
              {answering &&
                (answering.search_state === "searching" ? (
                  <p role="status">Chai is searching the web</p>
                ) : answering.state !== "writing" ? (
                  <p>Checking the draft</p>
                ) : answering.parts.some((p) => p.text) ? (
                  <p>Chai is writing</p>
                ) : (
                  <Waiting>Waiting for the first word</Waiting>
                ))}
              {writing && action.error && (
                <p role="alert">{refusal(action.error)}</p>
              )}
            </div>
            {!sent && !writing && (missing || ai.error) && (
              <>
                {choice.elsewhere ? (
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
                    onClick={() => check.mutate(false)}
                  >
                    Look again
                  </Button>
                  {!more &&
                    others.map((other) => (
                      <TextButton key={other} onClick={() => pick(other)}>
                        Ask {PROGRAMS[other].name}
                      </TextButton>
                    ))}
                </div>
              </>
            )}
            {(search || changed) && !sent && !more && !full && (
              <p className="ch-soft chat-reminder">
                {changed && (
                  <strong role="status">
                    {search ? "Search is on" : "Search is off"}
                  </strong>
                )}
                {search && " Leave out private details."}
              </p>
            )}
          </div>
          <div className="unseen" role="status" aria-atomic="true">
            {last?.by === "chai" && last.state !== "writing" && (
              <>
                {last.parts.map((p) => p.text).join(" ")}{" "}
                {receipt(messages.length - 1)}
                {interruption(last)}
              </>
            )}
          </div>
          <div className="stack s chat-write">
            {writing && broken && (
              <Trouble
                title="The connection broke"
                onRetry={() => {
                  void talk.refetch();
                  retryStream();
                }}
              >
                Read the talk again.
              </Trouble>
            )}
            {sent ? (
              <p>
                You can still read this talk. Chai writes nothing more in it.
              </p>
            ) : full && !writing && !recheck ? (
              <p>
                You wrote 30 messages. To ask another question, choose{" "}
                <strong>See what goes</strong>, then{" "}
                <strong>Delete the talk</strong>.
              </p>
            ) : (
              <>
                {!recheck && question_id && (
                  <div className="ch-acts chat-question">
                    <details key={question_id} className="grow">
                      <summary>{label}</summary>
                    </details>
                    {selected?.max_length && (
                      <span>
                        Up to {selected.max_length}
                        <span className="unseen"> characters</span>
                      </span>
                    )}
                    <TextButton
                      disabled={busy}
                      onClick={() => {
                        setText(text);
                        forget();
                        back();
                      }}
                    >
                      Remove
                    </TextButton>
                  </div>
                )}
                {!recheck && (
                  <Field
                    label={prompt}
                    hint={
                      !phone &&
                      !touch &&
                      "Enter sends. Shift+Enter starts a new line."
                    }
                    error={tooLong && "Write at most 2,000 characters."}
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
                        readOnly={busy}
                        onChange={(e) => {
                          const next = e.target.value;
                          if (more && !busy) back();
                          setText(next);
                          if (next) keepDraft(key, next);
                          else dropDraft(key);
                        }}
                      />
                      <Search on={search} busy={busy} change={toggle} />
                    </div>
                  </Field>
                )}
                <Button
                  main={!writing}
                  busy={busy && "Working"}
                  disabled={!writing && !recheck && cannotSend}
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
