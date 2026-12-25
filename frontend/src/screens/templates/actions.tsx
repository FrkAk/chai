// What can be done with a look, from its card and from its own page.
import { useRef, useState, type ReactNode } from "react";
import { save } from "../../api/client";
import { newKey } from "../../api/key";
import {
  useCreateTemplate,
  useDeleteTemplate,
  useDuplicateTemplate,
  useTemplate,
  useUpdateTemplate,
  useUploadFiles,
  type NewTemplate,
  type Template,
} from "../../query/templates";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Field, Input, useChooser } from "../../ui/Field";
import { plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { GoesAndStays } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { failure } from "../profile/failure";
import { Failed } from "../profile/sheets";
import { copyName, kindOfFile, nameOfFile } from "./model";

/** Say in a slip that something was not done. */
export function useRefusal() {
  const { say } = useSlip();
  return (error: Error) => {
    const { what, help } = failure(error);
    say({ text: `${what} ${help}`, stays: "refused" });
  };
}

/** Add files to a look, and say which. */
export function useAddFiles(look: Pick<Template, "id">) {
  const upload = useUploadFiles(look.id);
  const { say } = useSlip();
  const refuse = useRefusal();
  return {
    busy: upload.isPending,
    add: (files: File[], done?: () => void) =>
      upload.mutate(files, {
        onSuccess: () => {
          say({
            text: `Added ${files.length === 1 ? files[0].name : plural(files.length, "file")}.`,
          });
          done?.();
        },
        onError: refuse,
      }),
  };
}

/**
 * The key to make something with. The same content gets the same key until it
 * is made, so that a second press after a lost answer makes it only once.
 */
function useTried<Content>() {
  const tried = useRef<{ words: string; content: Content; key: string }>(null);
  return {
    /** What to send for `words`: what was sent for them before, or `content`. */
    of(words: string, content: Content) {
      if (tried.current?.words !== words)
        tried.current = { words, content, key: newKey() };
      return tried.current;
    },
    done: () => (tried.current = null),
  };
}

/** A new look, from an example or from a file. */
export function useNewLook() {
  const create = useCreateTemplate();
  const tried = useTried<NewTemplate>();
  const { say } = useSlip();
  const refuse = useRefusal();
  /** Create it and open its page. */
  const start = (body: NewTemplate) =>
    create.mutate(
      { ...body, idempotency_key: tried.of(JSON.stringify(body), body).key },
      {
        onSuccess: (look) => {
          tried.done();
          navigate(href("look", { id: look.id }));
          say({
            text: (
              <>
                Added <strong>{look.name}</strong>.
              </>
            ),
          });
        },
        onError: refuse,
      },
    );
  const chooser = useChooser(
    async ([file]) => {
      if (file.size > 1_000_000)
        return say({
          text: "This file is too big. A look has at most 1 MB of code.",
          stays: "refused",
        });
      start({
        name: nameOfFile(file.name),
        kind: kindOfFile(file.name),
        tex: await file.text(),
        guidance: "",
        is_default: false,
      });
    },
    { accept: ".tex,.ltx,text/x-tex,application/x-tex" },
  );
  return { start, busy: create.isPending, chooser };
}

/** Copy, rename, download and delete one look. */
export function useLook(look: Template, names: string[], onGone: () => void) {
  const [open, setOpen] = useState<"rename" | "delete" | null>(null);
  const { data: full } = useTemplate(look.id);
  const copy = useDuplicateTemplate();
  const tried = useTried<string>();
  const update = useUpdateTemplate(full ?? look);
  const { say } = useSlip();
  const refuse = useRefusal();
  const close = () => setOpen(null);
  return {
    copy: () => {
      // The copy may be there already, and its name taken by itself.
      const { content, key } = tried.of(look.id, copyName(look.name, names));
      copy.mutate(
        { template: look, name: content, key },
        {
          onSuccess: ({ id, name }) => {
            tried.done();
            say({
              text: (
                <>
                  Copied it as <strong>{name}</strong>.
                </>
              ),
              actions: [
                {
                  label: "Open the copy",
                  run: () => navigate(href("look", { id })),
                },
              ],
            });
          },
          onError: refuse,
        },
      );
    },
    copying: copy.isPending,
    rename: () => setOpen("rename"),
    remove: () => setOpen("delete"),
    /** Not there until the code is read. */
    download:
      full &&
      (() =>
        save(
          new Blob([full.tex ?? ""], { type: "application/x-tex" }),
          `${look.name.replace(/[^\w.-]+/g, "-").toLowerCase() || "look"}.tex`,
        )),
    /** Let programs use this look for every new CV, or every new letter. */
    use: () =>
      update.mutate(
        { is_default: true },
        {
          onSuccess: () =>
            say({
              text: (
                <>
                  Agents use <strong>{look.name}</strong> for every new{" "}
                  {look.kind === "letter" ? "letter" : "CV"} now.
                </>
              ),
            }),
          onError: refuse,
        },
      ),
    using: update.isPending,
    sheet:
      open === "rename" ? (
        <Rename look={full ?? look} onClose={close} />
      ) : open === "delete" ? (
        <Delete
          look={full ?? look}
          onClose={close}
          onGone={() => {
            close();
            onGone();
          }}
        />
      ) : null,
  };
}

/** Give a look another name. */
function Rename({ look, onClose }: { look: Template; onClose: () => void }) {
  const [name, setName] = useState(look.name);
  const [tried, setTried] = useState(false);
  const update = useUpdateTemplate(look);
  return (
    <Over title="Rename a look" size="slim" onClose={onClose}>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          setTried(true);
          const next = name.trim();
          if (next === look.name) onClose();
          else if (next) update.mutate({ name: next }, { onSuccess: onClose });
        }}
      >
        <Field
          label="Name"
          error={tried && !name.trim() ? "This cannot be empty." : undefined}
        >
          <Input
            data-focus=""
            maxLength={200}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
        <Failed failure={update.error && failure(update.error)} />
        <div className="foot">
          <TextButton onClick={onClose}>Cancel</TextButton>
          <Button main type="submit" busy={update.isPending && "Keeping"}>
            Keep it
          </Button>
        </div>
      </form>
    </Over>
  );
}

/** Delete a look for good. */
function Delete({
  look,
  onClose,
  onGone,
}: {
  look: Template;
  onClose: () => void;
  onGone: () => void;
}) {
  const remove = useDeleteTemplate();
  const { say } = useSlip();
  const files = look.files?.length ?? look.file_count ?? 0;
  return (
    <DeleteSheet
      title="Delete a look"
      name={look.name}
      goes={["Its code", ...(files ? [plural(files, "file")] : [])]}
      busy={remove.isPending}
      error={remove.error}
      onClose={onClose}
      onDelete={() =>
        remove.mutate(look, {
          onSuccess: () => {
            say({
              text: (
                <>
                  Deleted: <strong>{look.name}</strong>.
                </>
              ),
            });
            onGone();
          },
        })
      }
    />
  );
}

/** What goes and what stays, before a look or one of its files is deleted. */
export function DeleteSheet({
  title,
  name,
  goes,
  busy,
  error,
  onClose,
  onDelete,
}: {
  title: string;
  name: string;
  goes: ReactNode[];
  busy: boolean;
  error: Error | null;
  onClose: () => void;
  onDelete: () => void;
}) {
  return (
    <Over title={title} onClose={onClose}>
      <h2 className="ch-sign any">Delete {name}?</h2>
      <GoesAndStays
        goes={goes}
        stays={["CVs and letters you already made keep their copy"]}
      />
      <Failed failure={error && failure(error)} />
      <div className="foot">
        <Button onClick={onClose}>Keep it</Button>
        <Button busy={busy && "Deleting"} onClick={onDelete}>
          Delete it
        </Button>
      </div>
    </Over>
  );
}
