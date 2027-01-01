// The reads and writes of the settings, over the generated client.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { afterRefusal } from "../../query/ai";
import { isConflict, useApiMutation } from "../../query/mutation";
import { invalidate, POLL_MS } from "../../query/query";
import { shellKeys } from "../../query/shell";

const settingsKeys = {
  tokens: ["tokens", "list"] as const,
  skills: ["skills", "list"] as const,
  backups: ["backups", "list"] as const,
};

export type TokenRow = Schema<"TokenRow">;

export function useTokens(enabled = true) {
  return useQuery({
    queryKey: settingsKeys.tokens,
    enabled,
    queryFn: async ({ signal }) =>
      (await call(api.GET("/api/v1/tokens", { signal }))).items,
  });
}

export function useCreateToken() {
  return useApiMutation({
    gcTime: 0,
    touches: ["tokens"],
    mutationFn: (body: Schema<"TokenInput">) =>
      call(api.POST("/api/v1/tokens", { body })),
  });
}

export function useRevokeToken() {
  return useApiMutation({
    touches: ["tokens"],
    mutationFn: (token_id: string) =>
      call(
        api.DELETE("/api/v1/tokens/{token_id}", {
          params: { path: { token_id } },
        }),
      ),
  });
}

/** What the shipped skills let the owner ask their agent. */
export function useSkills() {
  return useQuery({
    queryKey: settingsKeys.skills,
    staleTime: Infinity,
    queryFn: async ({ signal }) => {
      // Without a name, the read is the list of skills.
      const list = (await call(
        api.GET("/api/v1/skills", { signal }),
      )) as Schema<"SkillList">;
      return list.items;
    },
  });
}

export type KeptBackup = Schema<"KeptBackup">;

/** Scheduled backups and copies kept before upgrades. */
export function useBackups() {
  return useQuery({
    queryKey: settingsKeys.backups,
    queryFn: ({ signal }) => call(api.GET("/api/v1/backups", { signal })),
  });
}

export function useDeleteBackup() {
  return useApiMutation({
    touches: ["backups", "workspace"],
    mutationFn: (name: string) =>
      call(
        api.DELETE("/api/v1/backups/{name}", { params: { path: { name } } }),
      ),
  });
}

export function useChangePassword() {
  return useApiMutation({
    touches: [],
    mutationFn: (body: Schema<"PasswordChange">) =>
      call(api.POST("/api/v1/auth/password", { body })),
  });
}

/** Install the confirmed version before another poll. Read back a lost reply. */
export function useUpdateMatching() {
  const client = useQueryClient();
  const queryKey = shellKeys.matching;
  return useMutation({
    mutationKey: queryKey,
    networkMode: "always",
    gcTime: 0,
    // Only an answer about a limit of the plan goes without a version.
    mutationFn: (
      body: Schema<"MatchingUpdate"> & { expected_version: number },
    ) => call(api.PATCH("/api/v1/matching", { body })),
    onSuccess: async (saved) => {
      await client.cancelQueries({ queryKey });
      client.setQueryData<Schema<"Matching">>(queryKey, (current) =>
        current && current.version > saved.version ? current : saved,
      );
    },
    onError: (error) => {
      if (isConflict(error)) void afterRefusal(error.code);
      void client.invalidateQueries({ queryKey });
    },
    onSettled: (_, __, change) => {
      // A yes to job checks counts for the chats too, and the harness list shows it.
      if (change.allowed !== undefined)
        void client.invalidateQueries({ queryKey: ["ai"] });
      if (change.start) return invalidate(["sources", "collection", "tasks"]);
    },
  });
}

/** Start chai's own checking again after it failed. */
export function useRetryMatching() {
  return useApiMutation({
    touches: ["matching"],
    mutationFn: () => call(api.POST("/api/v1/matching/retry")),
  });
}

/** What the runs that chai started used, including checks that finish while this is open. */
export function useUsage() {
  return useQuery({
    queryKey: ["ai", "usage"],
    queryFn: ({ signal }) => call(api.GET("/api/v1/ai/usage", { signal })),
    refetchInterval: POLL_MS,
  });
}

/** Only an explicit tick can add a fact. The other ticks exclude lines of Profile. */
export function permission(text: Schema<"Background">, out: Set<string>) {
  const facts = text.facts.filter(({ id }) => !out.has(id)).map(({ id }) => id);
  return {
    person_version: text.person_version,
    without: text.lines.flatMap(({ id }) => (id && out.has(id) ? [id] : [])),
    facts,
  };
}
