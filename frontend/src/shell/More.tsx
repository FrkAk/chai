import { useQuery } from "@tanstack/react-query";
import { api, call, onDevice } from "../api/client";
import { useSetup } from "../query/setup";
import { Button } from "../ui/Button";
import { PickOne } from "../ui/Choice";
import { savedOn } from "../ui/computer";
import { ago, isoDay, plural } from "../ui/format";
import { useChoice } from "../ui/look";
import { aiLine } from "./aiWords";
import { useAiNow } from "./AiNow";
import { useShell } from "./context";
import { Main } from "./Main";
import { href, type RouteId } from "./router";
import { ROUTES } from "./routes";
import "./shell.css";

/** The other pages of chai, for the last place at the foot of a phone. */
export default function More() {
  const { demo, signOut } = useShell();
  const [look, setLook] = useChoice("look");
  const setup = useSetup();
  const { now: ai } = useAiNow();
  const backups = useQuery({
    queryKey: ["backups", "list"],
    enabled: !onDevice,
    queryFn: ({ signal }) => call(api.GET("/api/v1/backups", { signal })),
  });
  const last = backups.data?.schedule.last_at;
  const settings = (section: string) => href("settings", {}, { section });
  const page = (id: RouteId) => ({ name: ROUTES[id].title, to: href(id) });
  const rows: {
    name: string;
    to: string;
    now?: string | false;
    /** Something there waits for the person: the 1 at the foot leads to it. */
    needs?: boolean;
  }[] = [
    page("settings"),
    {
      name: "AI",
      to: settings("preparation"),
      now: ai ? aiLine(ai) : ai === null && "Off",
      needs: !!ai?.needs,
    },
    {
      ...page("sources"),
      now: setup.loaded && plural(setup.facts.sources, "source"),
    },
    page("preferences"),
    ...(onDevice
      ? []
      : [
          {
            name: "Your data",
            to: settings("data"),
            now:
              backups.data &&
              (last
                ? `Last backup ${ago(isoDay(new Date(last)))}`
                : "No backup yet"),
          },
        ]),
    {
      ...page("setup"),
      now: setup.loaded && `${setup.done} of ${setup.total} done`,
    },
  ];
  return (
    <Main>
      <div className="more">
        <h1 className="ch-sign-page">More</h1>
        <p>{savedOn(demo)}</p>
        <div className="stack">
          <div className="ch-rows">
            {rows.map(({ name, to, now, needs }) => (
              <a key={name} href={to} className={needs ? "needs" : undefined}>
                <strong>{name}</strong>
                {now && (
                  <>
                    <br />
                    {now}
                  </>
                )}
              </a>
            ))}
          </div>
          <h2 className="ch-sign">Light or dark</h2>
          <PickOne
            label="Light or dark"
            value={look}
            onChange={setLook}
            options={[
              { value: "computer", label: "Like my device" },
              { value: "light", label: "Light" },
              { value: "dark", label: "Dark" },
            ]}
          />
          <Button onClick={signOut}>Sign out</Button>
        </div>
      </div>
    </Main>
  );
}
