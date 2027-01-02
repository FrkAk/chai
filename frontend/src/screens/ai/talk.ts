import { useQuery } from "@tanstack/react-query";
import { api, call } from "../../api/client.ts";

export const chat = "/api/v1/applications/{application_id}/chat";
export const profileChat = "/api/v1/career/chat";

/** Profile has no application id and shares no cached answer or draft with a desk. */
export function conversation(id?: string) {
  return id === undefined
    ? {
        queryKey: ["career", "chat"],
        draft: "profile-chat",
        url: profileChat,
      }
    : {
        queryKey: ["applications", "chat", id],
        draft: "chat-" + id,
        url: chat.replace("{application_id}", encodeURIComponent(id)),
      };
}

/** The chat reads the talk. A sent desk needs it to know whether there is one. */
export function useTalk(application_id: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: conversation(application_id).queryKey,
    queryFn: ({ signal }) =>
      call(api.GET(chat, { params: { path: { application_id } }, signal })),
  });
}
