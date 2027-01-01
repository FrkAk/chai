import { useEffect } from "react";
import { LostPage } from "../ui/Trouble";
import { Main } from "./Main";
import { href, navigate } from "./router";

/** The address names no page. */
export default function NothingHere() {
  // A code for a device (EnterCode.tsx), opened where somebody is signed in already.
  const code = location.hash.startsWith("#code=");
  useEffect(() => {
    if (code) navigate(href("street"), { replace: true });
  }, [code]);
  if (code) return null;
  return (
    <Main>
      <LostPage
        title="There is nothing at this address"
        action={
          <a className="ch-btn main" href={href("street")}>
            Go to Street
          </a>
        }
      >
        The link may be old or have a typing mistake.
      </LostPage>
    </Main>
  );
}
