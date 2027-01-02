// The frame of the two pages of sentences: the way back, the name, and what
// is said while they are read.
import type { ReactNode } from "react";
import { TRY_AGAIN } from "../../ui/computer";
import {
  usePreferences,
  type SectionName,
  type Settings,
} from "../../query/preferences";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href } from "../../shell/router";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Sentences } from "./Sentences";
import { useStatements } from "./useStatements";
import "./preferences.css";

export function Page({
  title,
  lead,
  back,
  sections,
  children,
}: {
  title: string;
  lead?: string;
  /** The page it belongs to. */
  back: { to: "jobs" | "profile"; name: string };
  sections: readonly SectionName[];
  children?: (settings: Settings) => ReactNode;
}) {
  const query = usePreferences();
  const statements = useStatements(query.data?.sections ?? []);
  return (
    <>
      <OldData reads={[query]} />
      <Main>
        <div className="stack l">
          <div>
            <a className="ch-link" href={href(back.to)}>
              Back to {back.name}
            </a>
          </div>
          <h1 className="ch-sign-page">{title}</h1>
          {lead && <p className="lede">{lead}</p>}
          {query.data ? (
            <>
              <div className="cols pr-pair">
                {sections.map((name) => (
                  <Sentences key={name} name={name} statements={statements} />
                ))}
              </div>
              {children?.(query.data.settings)}
            </>
          ) : query.isError ? (
            <Trouble
              page
              title="Chai could not read your sentences"
              onRetry={() => void query.refetch()}
              trying={query.isFetching}
            >
              Nothing is lost. {TRY_AGAIN}
            </Trouble>
          ) : (
            <Waiting>Reading your sentences</Waiting>
          )}
        </div>
      </Main>
    </>
  );
}
