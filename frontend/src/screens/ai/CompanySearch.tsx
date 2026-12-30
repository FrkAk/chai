import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS } from "../../query/query";
import { Fold } from "../../ui/Fold";
import { inert } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { DETAILS, PROGRAMS, usesWords, type Provider } from "./programs";

const UNAVAILABLE =
  "Chai couldn’t start the company search. Check that chai is running and try again.";

type Preview = Schema<"LookupPreview">;

/** A run may discover a changed account while the stored grant still exists. */
function needsPermission(code: Preview["code"]) {
  return code === "global_instructions" || code === "account_changed";
}

/** A press covers just the question on screen. Refetch even after a refusal. */
export function useLookup(query: { job_id?: string; provider?: Provider }) {
  const { say } = useSlip();
  const read = useQuery({
    queryKey: ["profiles", query],
    queryFn: async ({ signal }) => {
      // A choice in this window may be older than a permission in another.
      const preview = await call(
        api.GET("/api/v1/profiles", { params: { query }, signal }),
      );
      if (!query.provider) return { ...preview, granted: !!preview.provider };
      const current = await call(api.GET("/api/v1/profiles", { signal }));
      if (
        current.provider ||
        preview.allowed ||
        (preview.code && preview.code !== "notice_unavailable")
      )
        return { ...current, granted: !!current.provider };
      return { ...preview, granted: false };
    },
    gcTime: 0,
    refetchInterval: ({ state }) => (state.data?.running ? 2000 : POLL_MS),
  });
  const write = useApiMutation({
    touches: ["profiles", "jobs"],
    mutationFn: (body: Schema<"LookupChange">) =>
      call(api.POST("/api/v1/profiles", { body })),
    onError: (error, change) =>
      say({
        text:
          error instanceof ApiError && error.code !== "request_failed"
            ? change.provider === "antigravity" &&
              error.code === "account_changed"
              ? DETAILS.antigravity.changed.what
              : error.message
            : "No answer. Check the company search before trying again.",
        stays: "refused",
      }),
  });
  const data = read.data;
  return {
    data,
    isFetched: read.isFetched,
    maySearch: data?.allowed && !needsPermission(data.code),
    checkLogin:
      !!data?.code &&
      [
        "failed",
        "account_changed",
        "not_installed",
        "update_required",
        "login_check_failed",
        "signed_out",
        "pending_login",
        "unsupported_login",
        "keyring_unavailable",
      ].includes(data.code),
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

/** In Settings the run and any failure cover company searches as a whole. */
export function PreviewText({
  data,
  program,
  job,
}: {
  data: Preview;
  program?: Schema<"AIProgram">;
  job?: "new" | "saved";
}) {
  const { provider, notice, code, available } = data;
  // A chat that searches concerns only a button that waits for it.
  const running =
    data.running &&
    (data.running === "company" ||
      data.running === "waiting" ||
      (job && data.allowed))
      ? RUNNING[data.running]
      : null;
  const expired = (job && provider && !data.allowed) || needsPermission(code);
  const message: Record<string, string> = {
    choice_changed: "The company search model or effort changed.",
    question_changed: "The company search question changed.",
    global_instructions: "The Codex instructions changed.",
    notice_unavailable:
      "Chai couldn’t check the Codex instructions. Check access to the Codex folder.",
    account_changed:
      provider === "antigravity"
        ? DETAILS.antigravity.changed.what
        : "The harness does not show the sign-in you allowed.",
    pending_quota:
      "The last company search reached the plan limit. Automatic searches resume after the wait.",
    timeout:
      "The last company search timed out. Automatic searches resume after a short wait.",
    restricted_page:
      "Chai stopped the company search because the agent tried to open Kununu, Glassdoor or LinkedIn. No results were saved. Choose Look again on the job to retry.",
    tool_violation:
      "Chai stopped the last company search because the harness reported an unexpected action or warning. Check the harness before trying again.",
    unusable_answer:
      "Chai couldn’t use all the results of a company search. Try again later.",
    model_unavailable: `The harness couldn’t search the web with this model. In Settings, ${provider ? DETAILS[provider].searchHelp : "stop company searches and choose another harness."}`,
    failed:
      "The harness couldn’t finish the company search. Check the harness in Settings and try again.",
    interrupted:
      "The company search was interrupted. Try again when chai is running.",
    conflict:
      "The company search changed before it could finish. Check what chai sends and try again.",
    unavailable: UNAVAILABLE,
    not_installed:
      "The last company search couldn’t find the harness. Install it and check again.",
    update_required:
      "The last company search needed a newer version of the harness. Update it and check again.",
    login_check_failed:
      "The last company search couldn’t check the sign-in. Check it again.",
    signed_out:
      "The harness was signed out at the last company search. Sign in and check again.",
    pending_login:
      "The last company search needed a sign-in. Sign in and check again.",
    unsupported_login:
      "The last company search needed a subscription. Sign in with your plan.",
    keyring_unavailable:
      "The last company search couldn’t read the keyring. Unlock it and check again.",
  };
  const details = (
    <>
      {provider && (
        <p>
          {PROGRAMS[provider].name} · {usesWords(provider, data, program)}
          {DETAILS[provider].companySearch}
        </p>
      )}
      <p>This uses your plan. Other sites may see search words.</p>
      {job && data.allowed && <p>This search is outside the daily limit.</p>}
      {provider && DETAILS[provider].retry && <p>{DETAILS[provider].retry}</p>}
    </>
  );
  const clues = (
    <p>
      {data.allowed
        ? "Chai sends the company name, and the city and careers address it knows."
        : "If you allow a search, chai will send the company name and, if known, the city and careers address."}
    </p>
  );
  const first = job === "new" && !data.allowed;
  return (
    <>
      {(running || code || expired || !available) && (
        <p role="status">
          {running ??
            (code &&
              (message[code] ??
                "The last company search failed. Try again later."))}
          {job && expired && " Permission needs updating."}
          {!available &&
            " To search, resume chai on the computer where it runs."}
        </p>
      )}
      {(!job || first) && clues}
      {!job && details}
      <Fold title={data.allowed ? "What chai sends" : "What chai would send"}>
        {job && !first && clues}
        {job && details}
        <div className="ch-code">
          <code>{inert(data.sent)}</code>
        </div>
        {notice && <p>{notice}</p>}
      </Fold>
      {!job && notice && <p>{notice}</p>}
    </>
  );
}
