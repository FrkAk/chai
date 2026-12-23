import { LostPage } from "../ui/Trouble";
import { Main } from "./Main";
import { href } from "./router";

/** The address names no page. */
export default function NothingHere() {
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
