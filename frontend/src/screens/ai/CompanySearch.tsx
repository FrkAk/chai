import { useQuery } from "@tanstack/react-query";
import { api, call, onDevice, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS } from "../../query/query";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { refusal } from "../applications/words";

type Preview = Schema<"LookupPreview">;

/** The switch of company searches, and for a job what goes and how its search stands. */
export const readLookup = (job_id?: string, signal?: AbortSignal) =>
  call(api.GET("/api/v1/profiles", { params: { query: { job_id } }, signal }));

/** One read for the page, and the one way to change it. */
export function useLookup(job_id?: string) {
  const { say } = useSlip();
  const read = useQuery({
    queryKey: ["profiles", job_id ?? null],
    enabled: !onDevice,
    queryFn: ({ signal }) => readLookup(job_id, signal),
    gcTime: 0,
    refetchInterval: ({ state }) => (state.data?.running ? 2000 : POLL_MS),
  });
  const write = useApiMutation({
    touches: ["profiles", "jobs"],
    mutationFn: (body: Schema<"LookupChange">) =>
      call(api.POST("/api/v1/profiles", { body })),
    onError: (error, { action }) => {
      // Nobody pressed "open", and the window of a press says it itself.
      if (action !== "open" && action !== "check")
        say({ text: refusal(error), stays: "refused" });
    },
  });
  return {
    data: read.data,
    write,
    trouble: read.isError && (
      <Trouble
        title="Could not read the company search"
        onRetry={() => void read.refetch()}
        trying={read.isFetching}
      />
    ),
  };
}

/** Which search is at work, and why another has to wait. */
const RUNNING = {
  waiting: "A company search is waiting.",
  another_waiting: "A search for another company is waiting.",
  company: "A company search is running.",
  another:
    "Chai is searching for another company. You can look this one up after that.",
  busy: "Chai is busy for a moment. You can look this one up after that.",
};

/** Why the last search for this company found nothing. */
const FAILED: Record<string, string> = {
  global_instructions: "The Codex instructions changed. Try again.",
  notice_unavailable:
    "Chai couldn’t check the Codex instructions. Check access to the Codex folder.",
  account_changed: "The sign-in changed before the company search. Try again.",
  pending_quota: "The last company search reached the plan limit.",
  timeout: "The last company search timed out.",
  tool_violation:
    "Chai stopped the last company search because the harness reported an unexpected action or warning. Check the harness before trying again.",
  codex_warning:
    "Codex reported a warning. Check your Codex settings before trying again.",
  unusable_answer:
    "Chai couldn’t use the results of the last company search. Try again later.",
  model_unavailable:
    "The harness couldn’t search the web with this model. Choose another in Settings.",
  failed:
    "The harness couldn’t finish the company search. Check the harness in Settings and try again.",
  interrupted: "The company search was interrupted. Try again.",
  conflict: "Something changed before the company search. Try again.",
  unavailable:
    "Chai couldn’t start the company search. Check that chai is running and try again.",
  not_installed:
    "The last company search couldn’t find the harness. Install it and try again.",
  update_required:
    "The last company search needed a newer version of the harness. Update it and try again.",
  login_check_failed:
    "The last company search couldn’t check the sign-in. Try again.",
  signed_out:
    "The harness was signed out at the last company search. Sign in and try again.",
  pending_login:
    "The last company search needed a sign-in. Sign in and try again.",
  unsupported_login:
    "The last company search needed a subscription. Sign in with your plan.",
  keyring_unavailable:
    "The last company search couldn’t read the keyring. Unlock it and try again.",
};

/** How the search for this company stands, if there is something to say. */
export function searchLine({ running, code }: Preview) {
  if (running) return RUNNING[running];
  return (
    code && (FAILED[code] ?? "The last company search failed. Try again later.")
  );
}
