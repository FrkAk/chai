import { useId, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { Fold } from "../../ui/Fold";
import { Over } from "../../ui/Over";
import { Waiting } from "../../ui/Trouble";
import { inert } from "../../ui/format";
import { ChatAccount } from "../ai/ChatSheet";
import {
  AiList,
  AllowOnce,
  useWhichAi,
  PickAi,
  Missing,
  LookAgain,
} from "../ai/WhichAi";
import { profileChat } from "../ai/talk";
import { refusal } from "../applications/words";

/** Bind one comparison to the exact account, profile and conversation shown. */
export default function CompareOnce({
  question,
  picker,
  program,
  onClose,
  onSent,
}: {
  picker?: ReactNode;
  question: Omit<Schema<"ProfileQuestion">, "expected_version">;
  program: Schema<"AIProgram">;
  onClose: () => void;
  onSent: () => void;
}) {
  const id = useId();
  const read = useQuery({
    queryKey: ["profile-comparison", id],
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
    queryFn: async ({ signal }) => {
      const { version } = await call(api.GET(profileChat, { signal }));
      const body = { ...question, expected_version: version };
      const preview = await call(
        api.POST(`${profileChat}/preview`, { body, signal }),
      );
      return { body, preview };
    },
  });
  const send = useApiMutation({
    touches: ["career"],
    mutationFn: async () => {
      const { body, preview } = read.data!;
      return call(
        api.POST(profileChat, {
          body: {
            ...body,
            account: preview.account!,
            digest: preview.digest,
            allow: true,
          },
        }),
      );
    },
    onSuccess: onSent,
  });
  const seen = read.data?.preview;
  return (
    <Over
      title={question.group_skills ? "Group skills" : "Compare with Profile"}
      onClose={onClose}
    >
      {picker}
      {read.isPending && <Waiting>Checking what goes</Waiting>}
      {read.error && <p role="alert">{refusal(read.error)}</p>}
      {seen && (
        <>
          <ChatAccount
            shown={seen}
            provider={question.provider}
            program={program}
            asks={!seen.code && !!seen.account}
          />
          <p>{seen.sharing}</p>
          <p>Review the changes in Profile chat. You choose what to save.</p>
          <Fold title="Show the text chai sends">
            <div className="talk-copy">{inert(seen.sent)}</div>
          </Fold>
          {seen.code || !seen.account ? (
            <p role="alert">
              Open Profile chat to check whether you can send a message.
            </p>
          ) : (
            <AllowOnce
              busy={send.isPending && "Sending"}
              onClick={() => send.mutate()}
            >
              {question.group_skills
                ? "Allow and group once"
                : "Allow and compare once"}
            </AllowOnce>
          )}
          {send.error && <p role="alert">{refusal(send.error)}</p>}
        </>
      )}
    </Over>
  );
}

/** Ask once with the checked profile and no chat history. */
export function GroupSkills({
  onClose,
  onSent,
}: {
  onClose: () => void;
  onSent: () => void;
}) {
  const ai = useWhichAi();
  const { provider, program } = ai;
  if (!provider || !program)
    return (
      <Over title="Group skills" onClose={onClose}>
        {ai.pending ? (
          <Waiting>Looking for a harness</Waiting>
        ) : (
          <>
            <Missing ai={ai} />
            <PickAi ai={ai} label="Who groups the skills" />
            <LookAgain ai={ai} />
          </>
        )}
      </Over>
    );
  return (
    <CompareOnce
      key={provider}
      question={{ text: "Group my skills.", group_skills: true, provider }}
      program={program}
      picker={
        ai.usable.length > 1 && (
          <AiList
            label="Who groups the skills"
            programs={ai.programs}
            value={provider}
            onPick={(id) => id !== "none" && ai.pick(id)}
          />
        )
      }
      onClose={onClose}
      onSent={onSent}
    />
  );
}
