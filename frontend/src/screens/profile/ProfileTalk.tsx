import { Fragment, useLayoutEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call, onDevice, type Schema } from "../../api/client";
import { afterRefusal } from "../../query/ai";
import { isConflict, useApiMutation } from "../../query/mutation";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { dropDraft } from "../../ui/drafts";
import { Fold } from "../../ui/Fold";
import { inert, plural } from "../../ui/format";
import { GoesAndStays } from "../../ui/Sheet";
import { useOffline } from "../../ui/Frame";
import { refusal } from "../applications/words";
import { Waiting } from "../../ui/Trouble";
import {
  ChatAccount,
  ChatSheet,
  MyWords,
  interruption,
  useChat,
  words,
  type ChatAction,
} from "../ai/ChatSheet";
import { PROGRAMS } from "../ai/programs";
import { conversation, profileChat as chat } from "../ai/talk";
import { bringMessage } from "./reading";
import { editor } from "./Editing";
import { Decision, draftKey } from "./Decision";

const Compare = editor(
  "organization",
  async () => (await import("./CompareEntries")).CompareOrganization,
);

/** Keep the large comparison out of the conversation until the owner opens it. */
function Organization({
  message,
  proposal,
}: {
  message: string;
  proposal: Schema<"OrganizationSummary">;
}) {
  const [open, show] = useState(false);
  const offline = useOffline();
  const undo = useApiMutation({
    touches: ["career"],
    mutationFn: () =>
      call(
        api.POST(`${chat}/{message_id}/organization/undo`, {
          params: { path: { message_id: message } },
        }),
      ),
  });
  const { status, entries, facts, skills, hide } = proposal;
  const summary = [
    entries && plural(entries, "entry", "entries"),
    facts && plural(facts, "fact"),
    skills && plural(skills, "skill"),
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <section className="pick-change stack s">
      {status === "pending" ? (
        <>
          <strong>
            {[
              summary && "Organize " + summary,
              hide && "Hide " + plural(hide, "item"),
            ]
              .filter(Boolean)
              .join(" · ")}
          </strong>
          <div>
            <Button onClick={() => show(true)} disabled={offline}>
              Compare changes
            </Button>
          </div>
          {open && (
            <Compare
              message={message}
              quotes={proposal.quotes}
              onClose={() => show(false)}
            />
          )}
        </>
      ) : (
        <div className="ch-acts">
          <strong>
            {
              {
                saved: "Saved in Profile.",
                undone: "Put back.",
                skipped: "Left out.",
                expired: "This change expired when you restored your data.",
              }[status]
            }
          </strong>
          {status === "saved" && (
            <TextButton
              disabled={offline || undo.isPending}
              onClick={() => undo.mutate()}
            >
              Undo
            </TextButton>
          )}
        </div>
      )}
      {undo.error && (
        <p role="alert">
          {isConflict(undo.error)
            ? "This changed again. Chai could not put it back."
            : refusal(undo.error)}
        </p>
      )}
    </section>
  );
}

type Preview = Schema<"ProfilePreview">;

/** Each send reads what goes again, and names that text and its account. */
export function ProfileTalk({
  onClose,
  unchecked,
}: {
  onClose: () => void;
  unchecked: number;
}) {
  const [started, setStarted] = useState(false);
  const [phone, narrow] = useState(
    () => document.querySelector(".ch-app")!.clientWidth < 1100,
  );
  useLayoutEffect(() => {
    const size = new ResizeObserver(([entry]) =>
      narrow(entry.contentRect.width < 1100),
    );
    size.observe(document.querySelector(".ch-app")!);
    return () => size.disconnect();
  }, []);
  useLayoutEffect(() => {
    if (phone) return;
    /** An editor over the chat handles its own Escape. */
    function leave(event: KeyboardEvent) {
      if (
        event.key === "Escape" &&
        !event.defaultPrevented &&
        !document.querySelector("dialog:modal") &&
        document.querySelector(".profile-talk:focus-within")
      )
        onClose();
    }
    window.addEventListener("keydown", leave);
    return () => window.removeEventListener("keydown", leave);
  }, [phone, onClose]);
  const talk = useQuery({
    queryKey: conversation().queryKey,
    queryFn: ({ signal }) => call(api.GET(chat, { signal })),
    staleTime: 0,
  });
  const { messages = [], version: expected_version = 0 } = talk.data ?? {};
  const state = useChat(messages);
  const { provider, text, retry, delivered, stream, setMore, program } = state;
  const [preview, show] = useState<Preview>();
  const again = delivered === false && retry?.text === text;
  const action = useApiMutation({
    touches: [],
    mutationFn: async (what: ChatAction) => {
      if (what === "clear") {
        await call(
          api.DELETE(chat, { params: { query: { expected_version } } }),
        );
        for (const m of messages)
          m.changes.forEach((_, i) => dropDraft(draftKey(m.id, i)));
        state.pick(undefined);
      } else if (what === "stop") {
        state.box.current?.focus({ preventScroll: true });
        await call(
          api.POST(`${chat}/{message_id}/stop`, {
            params: {
              path: { message_id: stream.answering!.id },
              query: { expected_version },
            },
          }),
        );
      } else {
        if (!text.trim() || state.tooLong) {
          setMore(true);
          return;
        }
        const body = { expected_version, provider, text };
        const seen = await call(api.POST(`${chat}/preview`, { body }));
        if (what === "preview") {
          state.pick(provider);
          show(seen);
          setMore(true);
          return;
        }
        if (!(await state.mayGo(seen, () => action.mutate(what)))) return;
        await call(
          api.POST(chat, {
            body: {
              ...body,
              account: seen.account!,
              digest: seen.digest,
            },
          }),
        );
        state.submitted();
      }
      state.bottom.current = true;
      await talk.refetch();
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
  const company = PROGRAMS[provider].company;
  return (
    <ChatSheet
      state={state}
      talk={talk}
      action={action}
      preview={preview}
      active
      request={state.input}
      phone={phone}
      close={onClose}
      retrying={again}
      back={(stay = false) => {
        setMore(stay);
        show(undefined);
        action.reset();
      }}
      goes={
        <>
          {preview ? (
            <ChatAccount
              shown={preview}
              program={program}
              provider={provider}
            />
          ) : (
            <h2 className="ch-sign">What goes to {company}</h2>
          )}
          {preview?.maker && preview.maker !== company && (
            <p>{preview.maker} makes this model.</p>
          )}
          {preview && !preview.maker && (
            <p>Chai cannot tell who makes this model.</p>
          )}
          {provider === "codex" && <p>Codex may add your own instructions.</p>}
          <GoesAndStays
            to={company}
            goes={[
              "Checked, visible entries, employers, facts, skills and languages",
              "Descriptions, work types, levels, separate titles, stars and which jobs projects belong to",
              "Your job wishes and what job checks found missing or unclear",
              "This talk and what you type, including pay and links",
            ]}
            stays={[
              // The harness may know some of them from earlier in the talk.
              ...((preview ? preview.continues : messages.length > 0)
                ? []
                : ["Hidden and unchecked facts"]),
              "Saved pay, notes, files and other chats",
            ]}
          />
          <p>
            Chai opens links you type. Each site sees a visit from this
            computer. For a web search, the harness gets your wishes and last
            messages. The search service gets the search words. Pages and search
            results go to the harness.
          </p>
          {!onDevice && (
            <p>
              The harness keeps this talk on this computer, so that it can go
              on. Chai deletes it there when you delete the talk.
            </p>
          )}
          <p>
            Chai takes your saved name, email, phone and links out of its text.
            Check the text for anything it missed.
          </p>
          {preview?.continues && (
            <p>
              The harness already has the rest of this talk. This is what is
              new.
            </p>
          )}
          {preview ? (
            <Fold
              title="Show the text before any web results"
              key={preview.digest}
            >
              <div className="talk-copy">{inert(preview.sent)}</div>
            </Fold>
          ) : !text.trim() ? (
            <p>Write a message to see the text chai sends.</p>
          ) : null}
        </>
      }
      attached={
        state.length > 2000 &&
        !!text.trim() &&
        (started ? (
          <p>
            You already started a CV.{" "}
            <a className="ch-link" href={href("import")}>
              Open it
            </a>
          </p>
        ) : (
          <TextButton
            disabled={action.isPending}
            onClick={() => {
              if (bringMessage(text)) navigate(href("import"));
              else setStarted(true);
            }}
          >
            Bring this in as a CV
          </TextButton>
        ))
      }
      reminder={
        unchecked > 0 &&
        `Chai can’t see your ${plural(unchecked, "unchecked fact")}.`
      }
    >
      {!messages.length && (
        <>
          <h2 className="ch-sign">What changed?</h2>
          <p>
            Tell chai what you did. Ask it to rewrite or organize your profile,
            or suggest what could improve your chances.
          </p>
          <p>You choose what to save.</p>
        </>
      )}
      {messages.map((m, i) =>
        m.by === "person" ? (
          again && m.id === retry?.id ? null : (
            <Fragment key={m.id}>
              {m.number === talk.data?.new_talk && (
                <p className="ch-soft">
                  New talk. The harness does not know the messages above.
                </p>
              )}
              <MyWords>{inert(m.text)}</MyWords>
            </Fragment>
          )
        ) : (
          <div key={m.id} className="stack s">
            {words(m.text)}
            {state.receipt(i) && <strong>{state.receipt(i)}</strong>}
            {interruption(m)}
            {m.organization && (
              <Organization message={m.id} proposal={m.organization} />
            )}
            {!!m.changes.length && (
              <>
                <h2 className="ch-sign">
                  {plural(m.changes.length, "change")}
                </h2>
                {m.changes.some((c) => c.status === "pending") && (
                  <p>Save only what’s true. Saved facts can go into your CV.</p>
                )}
                {m.changes.map((change, index) => (
                  <Decision
                    key={index}
                    message={m.id}
                    index={index}
                    change={change}
                  />
                ))}
              </>
            )}
          </div>
        ),
      )}
      {stream.answering && <Waiting>Chai is writing</Waiting>}
    </ChatSheet>
  );
}
