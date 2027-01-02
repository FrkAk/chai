import { useEffect, type ComponentType } from "react";
import { onDevice } from "../../api/client";
import { focusPage, Main } from "../../shell/Main";
import { useShell, useTitle } from "../../shell/context";
import { part } from "../../shell/part";
import { href, navigate, useRoute } from "../../shell/router";
import { AT_COMPUTER } from "../../ui/computer";
import { Field, Select } from "../../ui/Field";
import { Waiting } from "../../ui/Trouble";
import { SECTIONS, type SectionId } from "./shared";
import "./settings.css";

const waiting = <Waiting>Opening this page.</Waiting>;
const PAGES: Record<SectionId, ComponentType> = {
  preparation: part(() => import("./YourAi"), waiting),
  mobile: part(() => import("./Devices"), waiting),
  data: part(() => import("./Data"), waiting),
  account: part(() => import("./Look"), waiting),
  advanced: part(() => import("./Sites"), waiting),
  agents: part(() => import("./Programs"), waiting),
};

/** On a device signed in with a code these pages have nothing to set. */
const worksHere = (id: SectionId) =>
  !onDevice || !["mobile", "data", "agents"].includes(id);

/** The settings: their pages at the left, on a phone in a list, and one page. */
export default function Settings() {
  const { query } = useRoute();
  const { demo } = useShell();
  // The demo opens for no phone.
  const pages = SECTIONS.filter((one) => !demo || one.id !== "mobile");
  const asked = query.get("section");
  const { id, label } = pages.find((one) => one.id === asked) ?? pages[0];
  // The list of a phone has to hold the page that is open.
  const sections = pages.filter((one) => worksHere(one.id) || one.id === id);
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
          {sections.map((section) => (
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
                {sections.map((section) => (
                  <option key={section.id} value={section.id}>
                    {section.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <h1 className="ch-sign-page">{label}</h1>
          {worksHere(id) ? <Page key={id} /> : <p>{AT_COMPUTER}</p>}
        </div>
      </div>
    </Main>
  );
}
