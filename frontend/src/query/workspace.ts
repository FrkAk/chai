import { useQuery } from "@tanstack/react-query";
import { api, call } from "../api/client";

/** This workspace: version, schema, address, storage and who is asking. */
export function useWorkspaceInfo() {
  return useQuery({
    queryKey: ["workspace", "info"],
    queryFn: ({ signal }) => call(api.GET("/api/v1/workspace", { signal })),
  });
}
