// One look for experts: its code, its limits and its files.
import { useId, useState } from "react";
import {
  templateKeys,
  useDeleteFile,
  useTemplate,
  useTemplateFiles,
  useTemplates,
  type Template,
  type TemplateFile,
} from "../../query/templates";
import { api, call } from "../../api/client";
import { queryClient } from "../../query/query";
import { Main } from "../../shell/Main";
import { href, navigate, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Field, Input, Textarea, useChooser } from "../../ui/Field";
import { TRY_AGAIN } from "../../ui/computer";
import { plural } from "../../ui/format";
import { isModKey } from "../../ui/keys";
import { useSlip } from "../../ui/Slip";
import { LostPage, Trouble, Waiting } from "../../ui/Trouble";
import { Both, type Clash } from "../../ui/Both";
import { changed, over } from "../profile/entry";
import { fileSize } from "../../ui/files";
import { useForm } from "../profile/save";
import { Failed } from "../profile/sheets";
import { DeleteSheet, useAddFiles, useLook, useRefusal } from "./actions";
import {
  LIMITS,
  limitError,
  limitOf,
  otherRules,
  sampleOf,
  withLimits,
  type LimitKey,
} from "./model";
import "./templates.css";

/** What is edited here: the code and the limits as they are typed. */
type Fields = Record<"tex" | LimitKey, string>;
interface Draft {
  version: number;
  was: Fields;
  now: Fields;
}

/** The form of a look as it is stored. */
function draftOf(look: Template): Draft {
  const fields = {
    tex: look.tex ?? "",
    ...Object.fromEntries(
      LIMITS.map(({ key }) => [key, String(limitOf(look.rules, key) ?? "")]),
    ),
  } as Fields;
  return { version: look.version, was: fields, now: fields };
}

/** The draft on top of what is stored now, with what both changed. */
function rebase(draft: Draft, there: Draft) {
  const { merged, both } = over(draft.was, draft.now, there.now);
  const clashes: Clash[] = both.map((key) => ({
    what: LIMITS.find((limit) => limit.key === key)?.label ?? "The code",
    mine: draft.now[key] || "Nothing",
    theirs: there.now[key] || "Nothing",
  }));
  return { draft: { ...there, now: merged }, clashes };
}

/** The page of the look in the address. */
export default function Look() {
  const { id } = useRoute().params;
  const look = useTemplate(id);
  // Kept, the form begins anew with what is stored.
  const [times, setTimes] = useState(0);
  if (look.data)
    return (
      <Expert
        key={`${id}-${times}`}
        look={look.data}
        kept={times > 0}
        onKept={() => setTimes(times + 1)}
      />
    );
  const gone = (look.error as { status?: number } | null)?.status === 404;
  return (
    <Main>
      {gone ? (
        <LostPage
          title="This look is gone"
          action={
            <a className="ch-btn main" href={href("templates")}>
              Back to how my papers look
            </a>
          }
        >
          It was deleted, or the address is wrong.
        </LostPage>
      ) : look.isError ? (
        <Trouble
          page
          title="Chai could not open this look"
          onRetry={() => void look.refetch()}
          trying={look.isFetching}
        >
          Nothing is lost. {TRY_AGAIN}
        </Trouble>
      ) : (
        <Waiting>Opening the code</Waiting>
      )}
    </Main>
  );
}

function Expert({
  look,
  kept,
  onKept,
}: {
  look: Template;
  /** Whether it was just kept: then the work goes on in the code. */
  kept: boolean;
  onKept: () => void;
}) {
  const names = (useTemplates().data?.items ?? []).map(({ name }) => name);
  const does = useLook(look, names, () => navigate(href("templates")));
  const others = otherRules(look.rules);
  const { say } = useSlip();
  const [tried, setTried] = useState(false);
  const [start] = useState(() => draftOf(look));
  const one = templateKeys.one(look.id);
  /** The look as it was read last. */
  const newest = () => queryClient.getQueryData<Template>(one);
  const form = useForm<Draft>({
    key: `look-${look.id}`,
    start,
    touches: ["templates"],
    unread: () => Boolean(queryClient.getQueryState(one)?.isInvalidated),
    write: ({ version, was, now }) => {
      const mine = changed(was, now);
      return call(
        api.PATCH("/api/v1/templates/{template_id}", {
          params: { path: { template_id: look.id } },
          body: {
            expected_version: version,
            ...(mine.includes("tex") && { tex: now.tex }),
            ...(mine.some((key) => key !== "tex") && {
              rules: withLimits(newest()?.rules, now),
            }),
          },
        }),
      );
    },
    read: () => {
      const there = newest();
      return there ? draftOf(there) : null;
    },
    rebase,
    onKept: () => {
      onKept();
      say({ text: "Kept your changes." });
    },
  });
  const { draft, change, busy, clashes, trouble } = form;
  const changes = changed(draft.was, draft.now).length;
  /** Take a new text for one field. */
  const set = (key: keyof Fields, text: string) =>
    change({ ...draft, now: { ...draft.now, [key]: text } });
  const wrong = LIMITS.filter(({ key, max }) =>
    limitError(draft.now[key], max),
  );

  /** Keep the changes, or go to the first limit that is wrong. */
  function keep() {
    setTried(true);
    if (wrong.length) document.getElementsByName(wrong[0].key)[0]?.focus();
    else if (changes) void form.keep();
  }

  return (
    <Main>
      <div className="stack l">
        <div>
          <a className="ch-link" href={href("templates")}>
            Back to how my papers look
          </a>
        </div>
        <div className="ch-row wrap">
          <h1 className="ch-sign-page any">{look.name}</h1>
          <div className="ch-acts">
            <Button busy={does.copying && "Copying"} onClick={does.copy}>
              Copy it
            </Button>
            <Button onClick={does.rename}>Rename</Button>
            <Button onClick={does.download}>Download</Button>
            <TextButton atComputer onClick={does.remove}>
              Delete
            </TextButton>
          </div>
        </div>
        <div
          className="cols tp-code"
          onKeyDown={(event) => {
            if (event.key !== "Enter" || !isModKey(event.nativeEvent)) return;
            event.preventDefault();
            keep();
          }}
        >
          <div className="stack">
            <Field label={look.kind === "letter" ? "letter.tex" : "cv.tex"}>
              <Textarea
                rows={13}
                autoFocus={kept}
                spellCheck={false}
                autoCapitalize="off"
                disabled={busy}
                value={draft.now.tex}
                onChange={(event) => set("tex", event.target.value)}
              />
            </Field>
            <Failed failure={trouble} />
            <div className="ch-row wrap">
              <strong>
                {changes
                  ? `${plural(changes, "change")} not kept yet`
                  : "Everything is kept"}
              </strong>
              {changes > 0 && (
                <span className="ch-acts">
                  <TextButton
                    onClick={() => {
                      form.reset();
                      say({
                        text: `Threw away ${plural(changes, "change")}.`,
                        actions: [
                          {
                            label: "Undo",
                            undo: true,
                            run: () => change(draft),
                          },
                        ],
                      });
                    }}
                  >
                    Throw it away
                  </TextButton>
                  <Button main busy={busy && "Keeping"} onClick={keep}>
                    Keep it
                  </Button>
                </span>
              )}
            </div>
            {look.guidance?.trim() && (
              <section className="stack s">
                <h2 className="ch-sign">For the agent that writes</h2>
                <p className="tp-guide">{look.guidance}</p>
              </section>
            )}
          </div>
          <div className="stack l">
            <section className="stack s">
              <h2 className="ch-sign">Limits</h2>
              <div className="cols tp-limits">
                {LIMITS.map(({ key, label, max }) => (
                  <Field
                    key={key}
                    label={label}
                    error={
                      (tried && limitError(draft.now[key], max)) || undefined
                    }
                  >
                    <Input
                      name={key}
                      inputMode="numeric"
                      placeholder="No limit"
                      disabled={busy}
                      value={draft.now[key]}
                      onChange={(event) => set(key, event.target.value)}
                    />
                  </Field>
                ))}
              </div>
            </section>
            <Files look={look} />
            {others.length > 0 && (
              <section className="stack s tp-others">
                <h2 className="ch-sign">Other settings</h2>
                <div className="ch-rows">
                  {others.map(({ label, value }) => (
                    <div className="ch-row" key={label}>
                      <span className="grow">{label}</span>
                      <span className="any">{value}</span>
                    </div>
                  ))}
                </div>
                <p className="ch-soft">You can’t change these settings here.</p>
              </section>
            )}
          </div>
        </div>
      </div>
      {does.sheet}
      {clashes.length > 0 && (
        <Both
          clashes={clashes}
          what="This look"
          onMine={keep}
          onTheirs={() => {
            const there = newest();
            form.later();
            form.reset();
            if (there) change(draftOf(there));
          }}
          onClose={form.later}
        />
      )}
    </Main>
  );
}

/** The files the code loads, and the page people see. */
function Files({ look }: { look: Template }) {
  const id = useId();
  const files = useTemplateFiles(look.id);
  const items = files.data?.items ?? [];
  const sample = sampleOf(items);
  const { add, busy } = useAddFiles(look);
  const remove = useDeleteFile();
  const refuse = useRefusal();
  const [removing, setRemoving] = useState<TemplateFile | null>(null);
  const more = useChooser((chosen) => add(chosen), { several: true });
  // The new page is there before the old one goes.
  const other = useChooser(
    (chosen) =>
      add(chosen, () => sample && remove.mutate(sample, { onError: refuse })),
    { accept: ".pdf,application/pdf" },
  );
  return (
    <section className="stack s" aria-labelledby={id}>
      <h2 className="ch-sign" id={id}>
        Files
      </h2>
      {files.isError ? (
        <Trouble
          title="Chai could not read the files"
          onRetry={() => void files.refetch()}
          trying={files.isFetching}
        >
          Nothing is lost.
        </Trouble>
      ) : (
        items.length > 0 && (
          <div className="ch-rows">
            {items.map((file) => (
              <div className="ch-row" key={file.id}>
                <div className="grow">
                  <a
                    href={`/api/v1/files/${encodeURIComponent(file.id)}/content?inline=false`}
                    download={file.name}
                  >
                    {file.name}
                  </a>
                  <br />
                  <span className="ch-soft">
                    {file === sample
                      ? "The picture people see"
                      : fileSize(file.size)}
                  </span>
                </div>
                {file === sample && (
                  <TextButton
                    atComputer
                    aria-label={`Change ${file.name}`}
                    onClick={other.open}
                  >
                    Change
                  </TextButton>
                )}
                {file !== sample && (
                  <TextButton
                    atComputer
                    aria-label={`Remove ${file.name}`}
                    onClick={() => setRemoving(file)}
                  >
                    Remove
                  </TextButton>
                )}
              </div>
            ))}
          </div>
        )
      )}
      {files.isSuccess && !items.length && (
        <p className="ch-soft">
          Add the fonts, pictures and class files the code loads, and a PDF that
          was made with it.
        </p>
      )}
      <Button busy={busy && "Adding"} onClick={more.open}>
        Add a file
      </Button>
      {more.field}
      {other.field}
      {removing && (
        <DeleteSheet
          title="Remove a file"
          name={removing.name}
          goes={["This file"]}
          busy={remove.isPending}
          error={remove.error}
          onClose={() => {
            remove.reset();
            setRemoving(null);
          }}
          onDelete={() =>
            remove.mutate(removing, { onSuccess: () => setRemoving(null) })
          }
        />
      )}
    </section>
  );
}
