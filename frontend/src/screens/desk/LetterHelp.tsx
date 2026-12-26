import { useContext } from "react";
import { href } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { AskChai } from "./talk";

/** Both ways to ask for a draft before adding a letter. */
export function LetterHelp() {
  const ask = useContext(AskChai);
  if (!ask) return null;
  return (
    <p>
      <TextButton onClick={() => ask()}>Ask in the chat</TextButton> for a draft
      or use a{" "}
      <a className="ch-link" href={href("settings", {}, { section: "agents" })}>
        connected harness
      </a>
      .
    </p>
  );
}
