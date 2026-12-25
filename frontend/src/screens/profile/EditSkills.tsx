// Every skill of the profile in one sheet. Each entry holds its own skills, so
// taking one out changes every entry that names it.
import { useRef } from "react";
import { useApiMutation } from "../../query/mutation";
import { TextButton } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { named, plural } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { Words } from "../../ui/Words";
import { cached, writes, type Entry } from "./data";
import { allSkills, byPosition } from "./model";
import { EditSheet } from "./EditSheet";
import { newDraft } from "./entry";
import { failure } from "./failure";
import { keepEntry, useForm } from "./save";
import { onlyChecked } from "./StaysOut";

const SKILLS_DRAFT = "cv-skills";
interface SkillsDraft {
  out: string[];
  added: string[];
}
const NOTHING: SkillsDraft = { out: [], added: [] };

/** So many entries a skill is used in stand beside it by name. */
const USED_IN = 3;

const plain = (skill: string) => skill.trim().toLowerCase();

/** The entries that name a skill. */
const using = (entries: Entry[], skill: string) =>
  entries.filter((entry) =>
    entry.skills.some((one) => plain(one) === plain(skill)),
  );

/** Give an entry other skills; a failure says at which entry it stopped. */
async function giveSkills(entry: Entry, skills: string[]) {
  try {
    await writes.updateEntry(entry.id, {
      skills,
      expected_version: entry.version,
    });
  } catch (error) {
    throw Object.assign(error as Error, { at: entry.title });
  }
}

export function EditSkills({
  entries,
  onOpen,
  onClose,
}: {
  entries: Entry[];
  onOpen: () => void;
  onClose: () => void;
}) {
  const { say } = useSlip();
  // What each entry named before, for the way back.
  const before = useRef(new Map<string, string[]>());
  /** Each entry that was written, in either direction. */
  const written = useRef(new Set<string>());
  const waits = () =>
    onlyChecked(cached.entries().filter(({ id }) => written.current.has(id)));
  const undo = useApiMutation({
    touches: ["career", "documents"],
    mutationFn: async (out: string[]) => {
      const taken = new Set(out.map(plain));
      for (const [id, skills] of before.current) {
        const entry = cached.entries().find((entry) => entry.id === id);
        if (!entry) continue;
        const now = new Set(entry.skills);
        await giveSkills(entry, [
          ...skills.filter((one) => now.has(one) || taken.has(plain(one))),
          ...entry.skills.filter((one) => !skills.includes(one)),
        ]);
      }
    },
    onSettled: (_, error) => {
      const text = waits();
      if (!error && text) say({ text: `Put it back. ${text}` });
    },
    onError: (error) => {
      const { what, help } = failure(error);
      say({ text: `${what} ${help}`, stays: "refused" });
    },
  });

  /** Take skills out of every entry, then add the new ones to one. */
  async function write(draft: SkillsDraft, step: (draft: SkillsDraft) => void) {
    const out = new Set(draft.out.map(plain));
    const all = byPosition(cached.entries());
    const home = all.find((entry) => entry.kind === "skill");
    for (const entry of all) {
      const skills = entry.skills.filter((one) => !out.has(plain(one)));
      if (entry === home) skills.push(...draft.added);
      if (skills.join("\n") === entry.skills.join("\n")) continue;
      await giveSkills(entry, skills);
      written.current.add(entry.id);
      if (skills.length < entry.skills.length)
        before.current.set(entry.id, entry.skills);
      step(entry === home ? { ...draft, added: [] } : draft);
    }
    if (home || !draft.added.length) return;
    const fresh = newDraft("skill");
    const about = { ...fresh.now.about, title: "Skills", skills: draft.added };
    await keepEntry(
      { ...fresh, now: { about, lines: [] } },
      { added: [], removed: [] },
      () => step({ ...draft, added: [] }),
    );
  }

  const form = useForm<SkillsDraft>({
    key: SKILLS_DRAFT,
    start: NOTHING,
    write,
    // Only what to do is in the draft, and it fits the newest entries.
    read: (draft) => draft,
    rebase: (draft) => ({ draft, clashes: [] }),
    onKept: ({ out }) => {
      const more = waits() || "";
      say(
        before.current.size
          ? {
              text: `Took out ${out.length === 1 ? out[0] : plural(out.length, "skill")}. ${more}`,
              actions: [
                { label: "Undo", undo: true, run: () => undo.mutate(out) },
              ],
            }
          : { text: `Kept your skills. ${more}` },
      );
      onClose();
    },
  });
  const { draft, change } = form;
  const skills = allSkills(entries);
  const out = draft.out.filter((skill) => skills.includes(skill));
  return (
    <EditSheet
      title="Edit skills"
      what="Your profile"
      draftKey={SKILLS_DRAFT}
      form={form}
      changes={out.length + draft.added.length}
      onOpen={onOpen}
      onClose={onClose}
    >
      <Field group label="New skills">
        <Words
          add="Add a skill"
          value={draft.added}
          onChange={(added) => {
            const named = new Set(added.map(plain));
            const there = new Set(skills.map(plain));
            // One that is there already is not added, but put back.
            change({
              out: out.filter((one) => !named.has(plain(one))),
              added: added.filter((one) => !there.has(plain(one))),
            });
          }}
        />
      </Field>
      {skills.length > 0 && (
        <Field group label="Skills in my profile">
          <div className="ch-rows">
            {skills.map((skill) => {
              const gone = out.includes(skill);
              return (
                <div className="ch-row" key={skill}>
                  <span className="grow">
                    <strong>{skill}</strong>{" "}
                    <span className="ch-soft">
                      {gone
                        ? "Taken out"
                        : named(
                            using(entries, skill).map((entry) => entry.title),
                            USED_IN,
                          )}
                    </span>
                  </span>
                  <TextButton
                    aria-label={`${gone ? "Put back" : "Take out"} ${skill}`}
                    onClick={() =>
                      change({
                        ...draft,
                        out: gone
                          ? out.filter((one) => one !== skill)
                          : [...out, skill],
                      })
                    }
                  >
                    {gone ? "Put it back" : "Take out"}
                  </TextButton>
                </div>
              );
            })}
          </div>
        </Field>
      )}
    </EditSheet>
  );
}
