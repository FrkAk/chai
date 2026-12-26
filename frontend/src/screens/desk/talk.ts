import { createContext } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call } from "../../api/client";

export const chat = "/api/v1/applications/{application_id}/chat";

/** The same talk identifies sent desks with history and answers with marks. */
export function useTalk(application_id: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["applications", "chat", application_id],
    queryFn: ({ signal }) =>
      call(api.GET(chat, { params: { path: { application_id } }, signal })),
  });
}

/** Open the talk, optionally at a question on this desk. */
export const AskChai = createContext<((id?: string) => void) | null>(null);
