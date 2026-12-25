import { Page } from "./Page";
import { PAGES } from "./model";

/** How to write for me: what every CV and letter follows. */
export default function Writing() {
  return (
    <Page
      title="How to write for me"
      back={{ to: "profile", name: "Profile" }}
      sections={PAGES.write}
    />
  );
}
