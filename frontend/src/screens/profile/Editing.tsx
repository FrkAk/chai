// Which sheet of Profile is open, and how any part of the page opens one.
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { href, navigate } from "../../shell/router";
import { Over } from "../../ui/Over";
import { Trouble, Waiting } from "../../ui/Trouble";
import type { Profile } from "./data";
import type { Kind } from "./model";
import type { CvRecord } from "./records";

/** Load only the requested form. A missing script leaves the profile and its drafts in place. */
export function editor<Props extends { onClose: () => void }>(
  name: string,
  load: () => Promise<ComponentType<Props>>,
) {
  return function Editor(props: Props) {
    const read = useQuery({
      queryKey: ["cv-editor", name],
      queryFn: load,
      staleTime: Infinity,
      gcTime: Infinity,
      retry: false,
      networkMode: "always",
    });
    const Form = read.data;
    if (Form) return <Form {...props} />;
    if (read.isFetching) return <Waiting>Opening the sheet</Waiting>;
    return (
      <Over title="Profile" onClose={props.onClose}>
        <Trouble
          title="Chai could not open this sheet"
          onRetry={() => void read.refetch()}
        >
          Your work is still here.
        </Trouble>
      </Over>
    );
  };
}

export const EditEntry = editor(
  "entry",
  async () => (await import("./EditEntry")).EditEntry,
);
const EditMe = editor("me", async () => (await import("./EditMe")).EditMe);
const EditSkills = editor(
  "skills",
  async () => (await import("./EditSkills")).EditSkills,
);
type Sheet =
  | { what: "me"; start?: "summary" }
  | { what: "entry"; id: string }
  | { what: "new"; kind: Kind; onKept?: () => void }
  | { what: "skills" };

const Edit = createContext<(sheet: Sheet) => void>(() => undefined);

/** Open a sheet of Profile. */
export const useEdit = () => useContext(Edit);

/** Asked for from another page: a slip outlives the page it was said on. */
let asked: Sheet | null = null;

/** Open Profile’s work form and resume First steps once the entry is saved. */
export function addWorkFromSetup(step: "about" | "done") {
  asked = {
    what: "new",
    kind: "experience",
    onKept: () => navigate(href("setup", {}, { step })),
  };
  navigate(href("profile"));
}

/** The page with the sheet that is open over it. */
export function Editing({
  profile,
  records,
  children,
}: {
  profile: Profile;
  records: CvRecord[];
  children: ReactNode;
}) {
  // `record` is the entry as it was: deleted elsewhere, its draft stays open.
  const [open, setOpen] = useState<
    (Sheet & { time: number; record?: CvRecord }) | null
  >(() => asked && { ...asked, time: 0, record: recordOf(asked) });
  const here = useRef(false);
  useEffect(() => {
    asked = null;
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  /** The entry a sheet is for. */
  function recordOf(sheet: Sheet) {
    return sheet.what === "entry"
      ? records.find(({ entry }) => entry.id === sheet.id)
      : undefined;
  }

  /** Open a sheet, on its own page. */
  function edit(sheet: Sheet) {
    if (here.current)
      return setOpen((last) => ({
        ...sheet,
        time: (last?.time ?? 0) + 1,
        record: recordOf(sheet),
      }));
    asked = sheet;
    navigate(href("profile"));
  }

  /** The sheet itself; another time is another form. */
  function sheet() {
    if (!open) return null;
    const key = open.time;
    const ways = { onOpen: () => edit(open), onClose: () => setOpen(null) };
    if (open.what === "me")
      return (
        <EditMe key={key} profile={profile} start={open.start} {...ways} />
      );
    if (open.what === "skills") {
      const entries = records.map(({ entry }) => entry);
      return <EditSkills key={key} entries={entries} {...ways} />;
    }
    if (open.what === "new")
      return (
        <EditEntry key={key} kind={open.kind} onKept={open.onKept} {...ways} />
      );
    return open.record && <EditEntry key={key} {...open.record} {...ways} />;
  }

  return (
    <Edit value={edit}>
      {children}
      {sheet()}
    </Edit>
  );
}
