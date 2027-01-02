import { useEffect, useId, useRef, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { onDevice, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import type { Resource } from "../../query/query";
import { aiAsked } from "../../query/shell";
import { AtComputer } from "../../ui/AtComputer";
import { Button, TextButton } from "../../ui/Button";
import { Over } from "../../ui/Over";
import { Trouble, Waiting } from "../../ui/Trouble";
import { refusal } from "../applications/words";
import type { Provider } from "./programs";
import { NoHarness, useHarness, usePress, WhatGoes } from "./useHarness";

/**
 * A task without choices of its own. The press that opens this starts it, and it closes once the
 * harness has it. With `look` it shows the text first, and its button starts.
 */
export function OnePress<Text extends { sent: string }>({
  title,
  verb,
  look,
  provider: before,
  touches,
  read,
  stopped,
  send,
  refused = (error) => <p role="alert">{refusal(error)}</p>,
  onClose,
  onSent,
  children,
}: {
  title: string;
  /** The words of its button. */
  verb: string;
  look: boolean;
  /** The harness that the page below names already. */
  provider?: Provider;
  touches: readonly Resource[];
  read: (provider: Provider, signal: AbortSignal) => Promise<Text>;
  /** Why this text cannot go now, with what helps. */
  stopped: (text: Text) => ReactNode;
  send: (
    text: Text,
    provider: Provider,
    program: Schema<"AIProgram">,
  ) => Promise<unknown>;
  refused?: (error: Error) => ReactNode;
  onClose: () => void;
  onSent: () => void;
  /** What else to know before the text that goes. */
  children?: ReactNode;
}) {
  const id = useId();
  const harness = useHarness(true, before);
  const { provider, missing, choosing, ai } = harness;
  const known = !choosing && !!ai.data;
  const text = useQuery({
    queryKey: ["one-press", id, provider],
    enabled: known && !missing && !onDevice,
    // What is shown is what goes: never an older one.
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => read(provider, signal),
  });
  const start = useApiMutation({
    touches,
    networkMode: "always",
    mutationFn: (program: Schema<"AIProgram">) =>
      send(text.data!, provider, program),
    onSuccess: () => {
      aiAsked();
      onSent();
    },
    // Another try sends what is there then.
    onError: () => void text.refetch(),
  });
  const { press, question } = usePress(harness, start.mutateAsync, onClose);
  const reason = text.data && stopped(text.data);
  const ready = !!text.data && !reason && !missing;
  const pressed = useRef(look);
  useEffect(() => {
    if (!ready || pressed.current) return;
    pressed.current = true;
    press();
  });

  if (onDevice) return <AtComputer title={title} onClose={onClose} />;
  let inside;
  if (question) inside = question;
  else if (ai.error || missing)
    inside = (
      <>
        <NoHarness harness={harness} />
        <div className="foot">
          <TextButton onClick={onClose}>Not now</TextButton>
        </div>
      </>
    );
  else if (text.error)
    inside = (
      <Trouble
        title="Chai could not get this ready"
        onRetry={() => void text.refetch()}
        trying={text.isFetching}
      >
        {refusal(text.error)} Nothing was sent.
      </Trouble>
    );
  else if (!text.data || (!look && !reason && !start.error))
    inside = <Waiting>Getting it ready</Waiting>;
  else
    inside = (
      <>
        {look && (
          <WhatGoes harness={harness} text={text.data.sent}>
            {children}
          </WhatGoes>
        )}
        {reason || (start.error && refused(start.error))}
        <div className="foot">
          <TextButton onClick={onClose}>Not now</TextButton>
          {!reason && (
            <Button
              main
              busy={(start.isPending || text.isFetching) && "Getting it ready"}
              onClick={({ detail }) => detail < 2 && press()}
            >
              {verb}
            </Button>
          )}
        </div>
      </>
    );
  return (
    <Over title={title} onClose={onClose}>
      {inside}
    </Over>
  );
}
