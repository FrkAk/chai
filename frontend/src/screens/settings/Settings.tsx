import { useEffect, type ComponentType } from "react";
import { focusPage, Main } from "../../shell/Main";
import { useTitle } from "../../shell/context";
import { part } from "../../shell/part";
import { href, navigate, useRoute } from "../../shell/router";
import { Field, Select } from "../../ui/Field";
import { Waiting } from "../../ui/Trouble";
import { SECTIONS, sectionOf, type SectionId } from "./shared";
import "./settings.css";

const waiting = <Waiting>Opening this page.</Waiting>;
const PAGES: Record<SectionId, ComponentType> = {
  preparation: part(() => import("./YourAi"), waiting),
  data: part(() => import("./Data"), waiting),
  account: part(() => import("./Look"), waiting),
  advanced: part(() => import("./Sites"), waiting),
  agents: part(() => import("./Programs"), waiting),
};

/** The settings: their pages at the left, on a phone in a list, and one page. */
export default function Settings() {
  const { query } = useRoute();
  const { id, label } = sectionOf(query.get("section"));
  useTitle(label);
  // The link that was pressed is gone, so reading goes on in the page.
  useEffect(() => {
    if (document.activeElement === document.body) focusPage();
  }, [id]);
  const Page = PAGES[id];
  return (
    <Main>
      <div className="cols set">
        <nav aria-label="Settings" className="ch-rows no-phone">
          {SECTIONS.map((section) => (
            <div key={section.id}>
              {section.id === id ? (
                <strong aria-current="page">{section.label}</strong>
              ) : (
                <a
                  className="section"
                  href={href("settings", {}, { section: section.id })}
                >
                  {section.label}
                </a>
              )}
            </div>
          ))}
        </nav>
        <div className="stack xl">
          <div className="only-phone">
            <Field label="Settings">
              <Select
                value={id}
                onChange={(event) =>
                  navigate(
                    href("settings", {}, { section: event.target.value }),
                  )
                }
              >
                {SECTIONS.map((section) => (
                  <option key={section.id} value={section.id}>
                    {section.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <h1 className="ch-sign-page">{label}</h1>
          <Page key={id} />
        </div>
      </div>
    </Main>
  );
}
