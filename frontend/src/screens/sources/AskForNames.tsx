import { ApiError } from "../../api/client";
import { href } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { thisComputer } from "../../ui/computer";
import { Over } from "../../ui/Over";
import { GoesAndStays } from "../../ui/Sheet";
import { Trouble, Waiting } from "../../ui/Trouble";
import { planWords, PROGRAMS } from "../ai/programs";
import { AllowOnce, LookAgain, NoAi, PickAi, useWhichAi } from "../ai/WhichAi";
import { HELD } from "./names";
import { useAsk, usePreview } from "./proposing";
import { refusal } from "./model";

/** May chai send this? Who gets what, in the words that are sent, once. */
export function AskForNames({
  setup,
  onClose,
}: {
  setup: boolean;
  onClose: () => void;
}) {
  const ai = useWhichAi();
  const preview = usePreview();
  const ask = useAsk();
  const { provider, program } = ai;
  // It keeps its place and the focus when one is picked.
  const who = <PickAi key="who" ai={ai} label="Who proposes names" />;
  const shown = preview.data;
  const held = shown?.blocked && HELD[shown.blocked];
  const notNow = <TextButton onClick={onClose}>Not now</TextButton>;

  let inside;
  if (preview.error || ai.error)
    inside = (
      <Trouble
        title="Chai could not get this ready"
        onRetry={() => {
          void preview.refetch();
          ai.refetch();
        }}
        trying={preview.isFetching || ai.fetching}
      >
        Nothing was sent.
      </Trouble>
    );
  else if (!shown || !ai.programs) inside = <Waiting>Getting it ready</Waiting>;
  else if (held)
    inside = (
      <>
        <Trouble short={held.what}>{held.help}</Trouble>
        <div className="foot">
          {notNow}
          {shown.blocked === "search_not_described" && (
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
        </div>
      </>
    );
  else if (!provider || !program)
    inside = (
      <>
        <NoAi ai={ai} />
        {who}
        <div className="foot">
          {notNow}
          <LookAgain ai={ai} />
        </div>
      </>
    );
  else {
    const { name, company } = PROGRAMS[provider];
    const known = ask.error instanceof ApiError && HELD[ask.error.code];
    inside = (
      <>
        <h2 className="ch-sign">May chai send this to {company}?</h2>
        <p>
          Your own {name} reads it once
          {program.account ? (
            <>
              , signed in as <strong className="any">{program.account}</strong>
              {program.plan && `, ${planWords(program.plan)}`}. If that is an
              account from your employer, they may be able to see it.
            </>
          ) : (
            `. ${name} does not show which account is signed in. If it is one from your employer, they may be able to see it.`
          )}
        </p>
        {who}
        <GoesAndStays
          to={company}
          goes={[
            "What you look for and what you rule out",
            "The languages you speak",
            "Job, education and course titles and skills from checked lines or unchanged lines from imports without AI",
            ...(program.adds_global_instructions
              ? [`The instructions you wrote for all ${name} work`]
              : []),
          ]}
          stays={[
            "Your name, email, phone and links, as they stand in your profile",
            "Facts a model wrote that you haven’t checked",
            "Unchecked jobs without a listed employer",
            "Lines you checked, saved and later unchecked",
            "Facts that are hidden or marked “Ask first”",
          ]}
        />
        <p>
          Chai removes years and listed employers it recognizes in titles. Other
          names may remain. Look over the text before you send it.
        </p>
        <details className="tucked">
          <summary>Show the text chai sends</summary>
          <div
            className="sent"
            tabIndex={0}
            role="group"
            aria-label="The text chai sends"
          >
            {shown.sent}
          </div>
        </details>
        {ask.error && (
          <Trouble short={known ? known.what : "Not sent."}>
            {known ? known.help : refusal(ask.error)}
          </Trouble>
        )}
        <div className="foot">
          {notNow}
          <AllowOnce
            busy={(ask.isPending || preview.isFetching) && "Getting it ready"}
            onClick={() =>
              ask.mutate(
                {
                  provider,
                  account: program.account,
                  login_version: program.login_version ?? null,
                  model: program.model,
                  effort: program.effort,
                  allow_once: true,
                  digest: shown.digest,
                },
                {
                  onSuccess: onClose,
                  // What is shown now is not what would be sent any more.
                  onError: (error) => {
                    void preview.refetch();
                    if (
                      error instanceof ApiError &&
                      error.code === "account_changed"
                    )
                      ai.refetch(error);
                  },
                },
              )
            }
          >
            Allow and ask once
          </AllowOnce>
        </div>
      </>
    );
  }
  return (
    <Over
      title={`Names of your work, from the AI on ${thisComputer()}`}
      onClose={onClose}
    >
      {inside}
    </Over>
  );
}
