import { useEffect, useState } from "react";
import type { Schema } from "../../api/client";
import { queryClient } from "../../query/query";

type Message = Schema<"ChatMessage">;

/** A second look can outlive the writing, or be requested later. */
const running = (m: Message) =>
  m.state === "writing" || m.parts.some((p) => p.checking);

/** Each line replaces the answer with this id. A late line cannot undo Stop. */
async function follow(id: string, message: string, signal: AbortSignal) {
  const response = await fetch(
    `/api/v1/applications/${encodeURIComponent(id)}/chat/${encodeURIComponent(message)}`,
    { signal, headers: { Accept: "application/x-ndjson" } },
  );
  if (!response.ok || !response.body) throw Error();
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  while (!signal.aborted) {
    const { value, done } = await reader.read();
    if (done) throw Error();
    const lines = (rest + value).split("\n");
    rest = lines.pop()!;
    for (const line of lines) {
      const next: Message = JSON.parse(line);
      if (signal.aborted || next.id !== message) return;
      // Delivery belongs to the paired person message, absent from the stream.
      // Read both final rows together before offering Send again or copying marks.
      if (!running(next)) {
        await queryClient.invalidateQueries(
          { queryKey: ["applications", "chat", id] },
          { throwOnError: true },
        );
        return;
      }
      queryClient.setQueryData<Schema<"Conversation">>(
        ["applications", "chat", id],
        (old) =>
          old && {
            ...old,
            messages: old.messages.map((m) =>
              m.id === message && running(m) ? next : m,
            ),
          },
      );
    }
  }
}

/** Closing the tab ends only the reader. A new one starts at the saved snapshot. */
export function useAnswer(id: string, messages: Message[]) {
  const answering = messages.find(running);
  const writing = answering?.id;
  const [lost, setLost] = useState<string>();
  const broken = !!writing && lost === writing;
  useEffect(() => {
    if (!writing || broken) return;
    const controller = new AbortController();
    void follow(id, writing, controller.signal).catch(() => {
      if (!controller.signal.aborted) setLost(writing);
    });
    return () => controller.abort();
  }, [id, writing, broken]);
  return { answering, broken, retryStream: () => setLost(undefined) };
}
