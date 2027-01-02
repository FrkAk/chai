import { api, call, type Schema } from "../../api/client";
import { OnePress } from "../ai/OnePress";
import type { Provider } from "../ai/programs";
import { profileChat } from "../ai/talk";

type Question = Omit<
  Schema<"ProfileQuestion">,
  "expected_version" | "provider"
>;

/** One question about the checked profile without a talk before it. The answer comes in Profile chat. */
export default function AskProfile({
  question,
  ...window
}: {
  question: Question;
  look: boolean;
  provider?: Provider;
  onClose: () => void;
  onSent: () => void;
}) {
  const title = question.group_skills ? "Group skills" : "Compare with Profile";
  return (
    <OnePress
      {...window}
      title={title}
      verb={title}
      touches={["career"]}
      read={async (provider, signal) => {
        const { version } = await call(api.GET(profileChat, { signal }));
        const body = { ...question, provider, expected_version: version };
        const shown = await call(
          api.POST(`${profileChat}/preview`, { body, signal }),
        );
        return { ...shown, body };
      }}
      stopped={({ code, message }) => code && <p role="alert">{message}</p>}
      send={({ body, digest, account }) =>
        call(
          api.POST(profileChat, {
            body: { ...body, digest, account: account ?? "" },
          }),
        )
      }
    />
  );
}
