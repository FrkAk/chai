// The writes of the sentences. Every change of a section sends the whole
// section with its version. Changes run one after the other, each on the
// section as the one before it left it, and show at once. A change that meets
// a newer version is dropped and the section is read again.
import { useCallback, useRef, useState } from "react";
import { isRefusal } from "../../api/refusal";
import { isConflict } from "../../query/mutation";
import {
  useSectionWrite,
  type Section,
  type SectionName,
  type SectionWrite,
  type Statement,
} from "../../query/preferences";
import { itemsBody } from "./model";

type Change = (items: Statement[]) => Statement[];
/** Why a change was not kept, in two sentences. */
export interface Refused {
  what: string;
  help: string;
}

const CONFLICT: Refused = {
  what: "This was changed in another window.",
  help: "Here is how it is now. Look at it, then try again.",
};

const UNKNOWN: Refused = {
  what: "Chai did not answer.",
  help: "It may be done already. Look at the list, then try again.",
};

/** Why a change of the sentences was not kept, or that nobody knows. */
export const refusedBy = (cause: unknown): Refused =>
  isConflict(cause)
    ? CONFLICT
    : isRefusal(cause)
      ? { what: "This was not kept.", help: (cause as Error).message }
      : UNKNOWN;

interface Base {
  before?: Section["before"];
  version: number;
  items: Statement[];
}

export function useStatements(sections: Section[]) {
  const latest = useRef(new Map<SectionName, Base>());
  // Keep the newest version known: the server's, or the last save's answer.
  for (const section of sections) {
    const name = section.section as SectionName;
    const known = latest.current.get(name);
    if (!known || section.version >= known.version)
      latest.current.set(name, {
        version: section.version,
        before: section.before,
        items: section.items as Statement[],
      });
  }
  const [shown, setShown] = useState<Partial<Record<SectionName, Statement[]>>>(
    {},
  );
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const waiting = useRef(new Map<SectionName, number>());
  const write = useSectionWrite();

  const itemsOf = useCallback(
    (name: SectionName) => shown[name] ?? latest.current.get(name)?.items ?? [],
    [shown],
  );

  /** A whole list, including Undo, belongs to exactly the version the person saw. */
  const replace = useCallback(
    async (
      section: SectionName,
      version: number,
      items: Statement[],
      decision?: SectionWrite["decision"],
    ) => {
      const result = await write.mutateAsync({
        section,
        version,
        items: itemsBody(section, items),
        decision,
      });
      // The refresh that follows a save may already have seen a later edit.
      const known = latest.current.get(section);
      if (!known || known.version < result.version)
        latest.current.set(section, {
          version: result.version,
          before: decision ? undefined : known?.before,
          items: result.items as Statement[],
        });
      return result.version;
    },
    [write],
  );

  /** Apply a change now and save it after the ones before it. */
  const change = useCallback(
    (section: SectionName, apply: Change): Promise<Refused | null> => {
      setShown((current) => ({
        ...current,
        [section]: apply(
          current[section] ?? latest.current.get(section)?.items ?? [],
        ),
      }));
      waiting.current.set(section, (waiting.current.get(section) ?? 0) + 1);
      const run = queue.current.then(async (): Promise<Refused | null> => {
        const base = latest.current.get(section) ?? { version: 0, items: [] };
        let refused: Refused | null = null;
        try {
          await replace(section, base.version, apply(base.items));
        } catch (cause) {
          refused = refusedBy(cause);
        }
        const left = (waiting.current.get(section) ?? 1) - 1;
        waiting.current.set(section, left);
        // Once nothing waits, what the server holds is what is shown.
        if (!left || refused)
          setShown((current) => {
            const next = { ...current };
            delete next[section];
            return next;
          });
        return refused;
      });
      queue.current = run;
      return run;
    },
    [replace],
  );

  return {
    itemsOf,
    change,
    replace,
    savedSection: (name: SectionName) => latest.current.get(name),
  };
}
