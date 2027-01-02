import { api, ApiError, call, type Schema } from "../../api/client";
import { href } from "../../shell/router";
import { Trouble } from "../../ui/Trouble";
import { OnePress } from "../ai/OnePress";
import type { Failure } from "../ai/programs";
import { refusal } from "../applications/words";

/** A program that was just stopped needs a moment to end. */
const ENDING_MS = 5000;
const AGAIN_MS = 500;

/** Start it. */
async function ask(body: Schema<"SearchProposalStart">) {
  const until = Date.now() + ENDING_MS;
  for (;;)
    try {
      return await call(api.POST("/api/v1/sources/proposal", { body }));
    } catch (error) {
      const ending = error instanceof ApiError && error.code === "busy";
      if (!ending || Date.now() > until) throw error;
      await new Promise((done) => setTimeout(done, AGAIN_MS));
    }
}

/** Why a request for proposals cannot be sent now. */
const HELD: Record<string, Failure> = {
  search_not_described: {
    what: "Chai does not know what you look for yet.",
    help: "Say it in a line or two, then ask.",
  },
  automation_paused: {
    what: "Chai is paused.",
    help: "Let it go on, then ask again.",
  },
  unavailable: {
    what: "Chai cannot ask an AI from here.",
    help: "You can type the titles yourself.",
  },
  changed: {
    what: "What you look for or your profile changed meanwhile.",
    help: "Nothing was sent. Ask again.",
  },
  busy: {
    what: "AI is already looking for names.",
    help: "Wait until it is done, then ask again.",
  },
};

/** Ask for names of the person's work, or look at the text first. */
export default function AskForNames({
  setup,
  look,
  onClose,
}: {
  setup: boolean;
  look: boolean;
  onClose: () => void;
}) {
  return (
    <OnePress
      title="Names of your work"
      verb="Find names of my work"
      look={look}
      touches={["sources"]}
      read={(_, signal) =>
        call(api.GET("/api/v1/sources/proposal/preview", { signal }))
      }
      stopped={({ blocked }) =>
        blocked && (
          <>
            <Trouble short={HELD[blocked].what}>{HELD[blocked].help}</Trouble>
            {blocked === "search_not_described" && (
              <a
                className="ch-btn main"
                href={
                  setup
                    ? href("setup", {}, { step: "about", ask: "work" })
                    : href("preferences")
                }
              >
                Say what I look for
              </a>
            )}
          </>
        )
      }
      send={({ digest }, provider, { account, login_version = null }) =>
        ask({ provider, account, login_version, digest })
      }
      refused={(error) => {
        const known = error instanceof ApiError && HELD[error.code];
        return (
          <Trouble short={known ? known.what : "Not sent."}>
            {known ? known.help : refusal(error)}
          </Trouble>
        );
      }}
      onClose={onClose}
      onSent={onClose}
    />
  );
}
