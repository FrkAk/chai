import { useIsMutating } from "@tanstack/react-query";
import { useLayoutEffect } from "react";
import { api, call, type ApiError, type Schema } from "../../api/client";
import { isConflict, useApiMutation } from "../../query/mutation";
import { queryClient } from "../../query/query";
import { Button, TextButton } from "../../ui/Button";
import { forgetDraft, useDraft } from "../../ui/drafts";
import { Field, Textarea } from "../../ui/Field";
import { TOUCHES } from "../applications/data";
import { runKey, waitingIn, type Run } from "./cv";

/** Keep the words the person started from, even as other lines change. */
export default function EditLine({
  run,
  line,
  id,
  removable,
  edit,
  refuse,
}: {
  run: Run;
  line?: Schema<"WrittenLine">;
  id: string;
  removable: boolean;
  edit: (id: string) => void;
  refuse: (error: ApiError | null) => void;
}) {
  const version = run.draft_version!;
  const path = "/api/v1/applications/{application_id}/cv/line";
  const params = { path: { application_id: run.application_id } };
  const words = line?.words ?? "";
  const start = { words: "", version: 0, before: "" };
  const draftKey = `edit-${run.id}-${id}`;
  const draft = useDraft(draftKey, start);
  const { value, reset } = draft;
  const changed = draft.changed && value.words !== words;
  const stale =
    changed &&
    (line?.out || (version !== value.version && words !== value.before));
  const base = {
    run_id: run.id,
    line_id: id,
    expected_version: version,
  };
  const queryKey = runKey(run.application_id);
  const sameRun = { mutationKey: queryKey, exact: true };
  const save = useApiMutation({
    mutationKey: queryKey,
    touches: TOUCHES,
    mutationFn: (change: Pick<Schema<"CVEdit">, "action" | "words">) =>
      call(api.POST(path, { params, body: { ...base, ...change } })),
    onSuccess: async (saved) => {
      forgetDraft(draftKey);
      await queryClient.cancelQueries({ queryKey, exact: true });
      queryClient.setQueryData<Run | null>(queryKey, (current) => {
        const waiting = waitingIn(current) ?? current;
        if (
          !current ||
          waiting?.id !== saved.id ||
          (waiting.draft_version ?? 0) >= (saved.draft_version ?? 0)
        )
          return;
        return waiting === current ? saved : { ...current, waiting: saved };
      });
    },
    // Keep the field's words until the desk has taken in the saved CV.
    onSettled: (_, error) => {
      if (!error) reset();
    },
    onMutate: () => refuse(null),
    onError: (error) => {
      if (isConflict(error) && error.code === "facts_changed") refuse(error);
    },
  });
  useLayoutEffect(
    () => edit(changed || save.isPending ? id : ""),
    [changed, save.isPending, edit, id],
  );
  const busy = useIsMutating(sameRun) > 0 && "Saving";
  /** A second press can arrive before the button shows Saving. */
  function submit(
    action: Schema<"CVEdit">["action"],
    words: string | null = null,
  ) {
    if (!queryClient.isMutating(sameRun)) save.mutate({ action, words });
  }
  /** Clear both the form's message and a refusal on another line. */
  function clearError() {
    save.reset();
    refuse(null);
  }
  return (
    <>
      {(!line?.out || changed) && (
        <Field label={line ? "Change this line" : "Your own words"}>
          <Textarea
            className="desk-line-edit"
            onFocus={({ currentTarget }) =>
              currentTarget.scrollIntoView({ block: "nearest" })
            }
            rows={3}
            lang={run.page?.labels?.language?.words ?? run.language}
            maxLength={line === run.page?.summary ? 800 : 500}
            value={changed ? value.words : words}
            disabled={save.isPending}
            onChange={(e) => {
              clearError();
              if (e.target.value === words) return reset();
              const base = changed ? value : { before: words, version };
              draft.change({ ...base, words: e.target.value });
            }}
          />
        </Field>
      )}
      {stale && (
        <p role="alert">
          This line changed since you typed this. Copy your words first.
        </p>
      )}
      <div className="ch-acts">
        {changed && (
          <>
            <Button
              busy={busy}
              disabled={stale || !value.words.trim()}
              onClick={() => submit(line ? "edit" : "add", value.words)}
            >
              Save line
            </Button>
            <TextButton
              disabled={save.isPending}
              onClick={() => {
                clearError();
                reset();
              }}
            >
              Discard edit
            </TextButton>
          </>
        )}
        {!changed && line && !line.out && line.edited && (
          <TextButton busy={busy} onClick={() => submit("edit")}>
            Put it back
          </TextButton>
        )}
        {!changed && removable && line && (
          <TextButton
            busy={(!line.edited || line.out) && busy}
            disabled={!!busy && line.edited && !line.out}
            onClick={() => submit(line.out ? "restore" : "remove")}
          >
            {line.out ? "Put it back" : "Take out this line"}
          </TextButton>
        )}
      </div>
      {save.error &&
        !stale &&
        !(isConflict(save.error) && save.error.code === "facts_changed") && (
          <p role="alert">{save.error.message}</p>
        )}
    </>
  );
}
