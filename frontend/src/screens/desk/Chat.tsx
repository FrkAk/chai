import { useEffect, useState } from "react";
import { api, ApiError, call, type Schema } from "../../api/client";
import { afterRefusal } from "../../query/ai";
import { useApiMutation } from "../../query/mutation";
import { TextButton } from "../../ui/Button";
import { dropDraft, keepDraft, readDraft } from "../../ui/drafts";
import { useSettled } from "../../ui/useSettled";
import { inert } from "../../ui/format";
import { Waiting } from "../../ui/Trouble";
import type { Application } from "../applications/data";
import { PROGRAMS } from "../ai/programs";
import {
  ChatSheet,
  MyWords,
  useChat,
  words,
  interruption,
  type ChatAction,
} from "../ai/ChatSheet";
import { chat, conversation, unanswered, useTalk } from "../ai/talk";
import { Disclosure, Search, Sources } from "./ChatWeb";
import { sheet as loadSheet } from "./sheets";
import "./chat.css";

const Draft = loadSheet("Draft", () => import("./Draft"));

type Target = Pick<Schema<"ChatKeep">, "message_id" | "part">;
type Preview = Schema<"ChatPreview"> & { question?: string | null };

/** One application, including an answer still being written after a reload. */
export default function Chat({
  app,
  question: request,
  forget: drop,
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
  // Like the words in the field, the choice stays in this browser until it is sent.
  const unsent = conversation(id).draft + "-question";
  const [left, leave] = useState(() => readDraft(unsent, ""));
  /** The question chosen for the next message, "" for none, null without a choice. */
  const choice = request ? (request.id ?? "") : left;
  useEffect(() => {
    if (request) keepDraft(unsent, request.id ?? "");
  }, [request, unsent]);
  /** Go on without the choice. */
  function forget() {
    dropDraft(unsent);
    leave(null);
    drop();
  }
  const talk = useTalk(id);
  const [switched, announce] = useState(0);
  const changed = useSettled(switched, 2500) !== switched;
  const search = talk.data?.search ?? true;
  const { messages = [], read_only, version = 0 } = talk.data ?? {};
  const sent = read_only || app.stage !== "shortlisted";
  const state = useChat(messages, id, sent, choice || undefined);
  const { retry, pick, provider, setMore, typed, text, tooLong } = state;
  const { answering } = state.stream;
  const writing = answering?.id;
  const [shownBefore, show] = useState<Preview>();
  const asked = choice || (typed === null && retry?.question_id) || undefined;
  const question_id =
    asked ??
    (choice === null
      ? unanswered(app).find((q) => q.id === messages.at(-1)?.question_id)?.id
      : undefined);
  const retry_id =
    state.delivered === false &&
    retry?.text === text &&
    retry.question_id === (question_id ?? null)
      ? retry.id
      : undefined;
  const [previous, remember] = useState(request);
  if (previous !== request) {
    remember(request);
    show(undefined);
    state.ask(undefined);
    setMore(false);
  }
  const preview =
    shownBefore?.question === question_id ? shownBefore : undefined;
  const selected = app.questions.find((q) => q.id === question_id);
  const label = selected?.label ?? "Question removed";
  const path = { application_id: id };
  const action = useApiMutation({
    touches: [],
    mutationFn: async (what: ChatAction | "switch" | Target) => {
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
        if (!state.more) return;
        expected_version = updated.version;
      }
      if (what === "stop") {
        state.box.current?.focus({ preventScroll: true });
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
        const again = typeof what === "object" && what;
        const reading = what === "preview" || what === "switch";
        const body = {
          expected_version,
          provider,
          // Only a look leaves out a text that is too long. A send is refused and keeps it.
          text: again || (reading && tooLong) ? "" : text,
          ...(again || { question_id, retry_id }),
        };
        const shown = await call(
          api.POST(`${chat}/preview`, { params: { path }, body }),
        );
        if (reading) {
          pick(provider);
          show({ ...shown, question: question_id });
          setMore(true);
          return;
        }
        if (!(await state.mayGo(shown, () => action.mutate(what)))) return;
        const route = again ? `${chat}/recheck` : chat;
        await call(
          api.POST(route, {
            params: { path },
            body: {
              ...body,
              digest: shown.digest,
              account: shown.account!,
            },
          }),
        );
        if (!again) {
          state.submitted();
          dropDraft(unsent);
        }
      }
      state.bottom.current = true;
      await talk.refetch();
      // The talk holds the question now, and its follow-ups find it there until it has an answer.
      if (what === "send" && unanswered(app).some((q) => q.id === question_id))
        forget();
      show(undefined);
      setMore(false);
    },
    onError: (error) => {
      if (error instanceof ApiError) void afterRefusal(error.code);
      void talk.refetch();
      show(undefined);
      setMore(false);
    },
  });
  const busy = action.isPending;
  const toggle = () => action.mutate("switch");
  /** Return to the same words after reading what goes or switching programs. */
  function back(stayOpen = false) {
    setMore(stayOpen);
    show(undefined);
    action.reset();
  }

  return (
    <ChatSheet
      state={state}
      talk={talk}
      action={action}
      preview={preview}
      back={back}
      phone={phone}
      active={active}
      close={close}
      request={request}
      retrying={!!retry_id}
      wordless={!!asked}
      goes={
        preview ? (
          <>
            {tooLong && <p>Your message is too long and is left out here.</p>}
            <Disclosure
              shown={preview}
              program={state.program}
              provider={provider}
              busy={busy}
              change={sent ? undefined : toggle}
            />
          </>
        ) : (
          <p>
            {PROGRAMS[provider].company} gets the ad, your checked facts, your
            Writing rules except those for CVs, the form questions and this
            talk.
          </p>
        )
      }
      search={<Search on={search} busy={busy} change={toggle} />}
      attached={
        question_id && (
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
                state.setText(text);
                state.ask(undefined);
                forget();
                keepDraft(unsent, "");
                leave("");
                back();
              }}
            >
              Remove
            </TextButton>
          </div>
        )
      }
      reminder={
        (search || changed) && (
          <>
            {changed && (
              <strong role="status">
                {search ? "Search is on" : "Search is off"}
              </strong>
            )}
            {search && " Leave out private details."}
          </>
        )
      }
    >
      {!messages.length && (
        <>
          <h2 className="ch-sign">Ask about this job</h2>
          <p>Paste a question from their form, or just ask.</p>
        </>
      )}
      {messages.map((m, index) =>
        m.id === retry_id ? null : m.by === "person" ? (
          <MyWords key={m.id} first={m.number === talk.data?.new_talk}>
            {m.question_id && (
              <strong className="chat-question">
                {app.questions.find((q) => q.id === m.question_id)?.label ??
                  "A question on their form"}
              </strong>
            )}
            {inert(m.text ?? "")}
            {m.delivered &&
              m.as_sent?.replace(/\s+/g, " ").trim() !==
                m.text?.replace(/\s+/g, " ").trim() && (
                <p>What went: {inert(m.as_sent ?? "")}</p>
              )}
          </MyWords>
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
                    asked={
                      messages
                        .slice(0, index + 1)
                        .filter((one) => one.question_id)
                        .at(-1)?.question_id
                    }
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
                    check={() => action.mutate({ message_id: m.id, part: i })}
                  />
                )}
              </div>
            ))}
            {state.receipt(index) && <strong>{state.receipt(index)}</strong>}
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
    </ChatSheet>
  );
}
