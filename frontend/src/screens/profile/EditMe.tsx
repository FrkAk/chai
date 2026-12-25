// Who the person is: name, how to reach them, links and a few words.
import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { Field, Input, Textarea } from "../../ui/Field";
import { useSlip } from "../../ui/Slip";
import { cached, type Profile } from "./data";
import { EditSheet } from "./EditSheet";
import { ME_DRAFT, changed, meOf, rebaseMe } from "./entry";
import { ME_WORDS, type Me } from "./display";
import { keepMe, useForm } from "./save";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** The most letters each field takes. */
const MOST = {
  name: 200,
  headline: 500,
  location: 300,
  email: 300,
  phone: 100,
} as const;
/** What the browser may fill in by itself. */
const KNOWN = { name: "name", email: "email", phone: "tel" } as const;

export function EditMe({
  profile,
  start = "name",
  onOpen,
  onClose,
}: {
  profile: Profile;
  /** The field the person came for. */
  start?: "name" | "summary";
  onOpen: () => void;
  onClose: () => void;
}) {
  const { say } = useSlip();
  const [stored] = useState(() => meOf(profile));
  const [left, setLeft] = useState(false);
  const form = useForm({
    key: ME_DRAFT,
    start: stored,
    write: keepMe,
    read: () => meOf(cached.profile() ?? profile),
    rebase: rebaseMe,
    onKept: () => {
      say({ text: "Kept. New CVs start like this." });
      onClose();
    },
  });
  const { draft, change } = form;
  const me = draft.now;
  /** Take a new value for some fields. */
  const set = (fields: Partial<Me>) =>
    change({ ...draft, now: { ...me, ...fields } });
  const email = me.email.trim();
  const wrong = email && !EMAIL.test(email);

  /** One line to type in. */
  const line = (key: keyof typeof MOST) => (
    <Field
      label={ME_WORDS[key]}
      error={
        key === "email" && left && wrong
          ? "Write the whole address, like deniz@example.org."
          : undefined
      }
    >
      <Input
        name={key}
        type={key === "email" ? "email" : key === "phone" ? "tel" : "text"}
        autoComplete={key in KNOWN ? KNOWN[key as keyof typeof KNOWN] : "off"}
        maxLength={MOST[key]}
        data-focus={start === key ? "" : undefined}
        value={me[key]}
        onChange={(event) => set({ [key]: event.target.value })}
        onBlur={() => key === "email" && setLeft(true)}
      />
    </Field>
  );
  return (
    <EditSheet
      title="Edit about me"
      what="This part"
      draftKey={ME_DRAFT}
      form={form}
      changes={changed(draft.was, me).length}
      ready={() => {
        setLeft(true);
        if (wrong)
          document.querySelector<HTMLElement>(".ch-over [name=email]")?.focus();
        return !wrong;
      }}
      onOpen={onOpen}
      onClose={onClose}
    >
      <div className="cols cv-pair">
        {line("name")}
        {line("headline")}
        {line("location")}
        {line("email")}
        {line("phone")}
      </div>
      <Field label={ME_WORDS.summary}>
        <Textarea
          name="summary"
          rows={4}
          maxLength={20000}
          data-focus={start === "summary" ? "" : undefined}
          value={me.summary}
          onChange={(event) => set({ summary: event.target.value })}
        />
      </Field>
      <Field group label={ME_WORDS.links}>
        {me.links.length > 0 && (
          <div className="ch-rows">
            {me.links.map((link, index) => {
              /** Change this link. */
              const setLink = (part: Partial<typeof link>) =>
                set({
                  links: me.links.map((other, at) =>
                    at === index ? { ...other, ...part } : other,
                  ),
                });
              return (
                <div className="ch-row cv-link" key={index}>
                  <Input
                    aria-label={`What link ${index + 1} is`}
                    placeholder="Website"
                    value={link.label}
                    onChange={(event) => setLink({ label: event.target.value })}
                  />
                  <Input
                    aria-label={`Address of link ${index + 1}`}
                    placeholder="https://"
                    inputMode="url"
                    value={link.url}
                    onChange={(event) => setLink({ url: event.target.value })}
                  />
                  <TextButton
                    aria-label={`Take out link ${index + 1}`}
                    onClick={() =>
                      set({ links: me.links.filter((_, at) => at !== index) })
                    }
                  >
                    Take out
                  </TextButton>
                </div>
              );
            })}
          </div>
        )}
        <div>
          <Button
            onClick={() =>
              set({ links: [...me.links, { label: "", url: "" }] })
            }
          >
            Add a link
          </Button>
        </div>
      </Field>
    </EditSheet>
  );
}
