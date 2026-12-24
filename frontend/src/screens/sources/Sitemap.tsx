import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { loaded } from "../../shell/Broken";
import { Field, Input } from "../../ui/Field";
import { isOffline } from "../../ui/Frame";
import { useSitemapPreview } from "./queries";

const Results = lazy(() => loaded(() => import("./SitemapResults")));

const empty = { url: "", job_path: "" };
const fields = [
  [
    "url",
    "Address of the sitemap",
    "https://example.org/careers.xml",
    "It should start with https:// and have no password, ? or # in it.",
  ],
  [
    "job_path",
    "Path of the jobs",
    "/jobs",
    "It should start with / and name a part of the site, such as /jobs.",
  ],
] as const;

/** Keep the literal paths, including escapes. The service validates the full scope. */
export function useSitemapTest() {
  const [input, setInput] = useState(empty);
  const [issue, setIssue] = useState("");
  const { run, reset, pending, data, error } = useSitemapPreview();
  const code = error instanceof ApiError ? error.code : issue;
  return {
    input,
    data,
    pending,
    code,
    error,
    /** Detach an old test even when the owner edits back to the same spelling. */
    clear(next = empty) {
      reset();
      setIssue("");
      setInput(next);
    },
    /** Refuse malformed and offline requests before dispatch. */
    run() {
      const { url, job_path } = input;
      if (
        url.length > 2000 ||
        !/^https:\/\/[a-z\d.-]+\.[a-z][a-z\d-]*(?::443)?(?:\/[^\s?#\\]*)?$/i.test(
          url,
        )
      )
        setIssue("invalid_url");
      else if (
        job_path.length > 2000 ||
        !/^\/[^\s?#\\]+$/.test(job_path) ||
        /\/\/|\/\.{1,2}(?:\/|$)|%2f/i.test(job_path)
      )
        setIssue("invalid_job_path");
      else if (isOffline()) {
        reset();
        setIssue("offline");
      } else {
        setIssue("");
        run(input);
      }
    },
  };
}

/** What to do about a test that was refused, without repeating its address. */
function failure(code: string, error: Error | null) {
  switch (code) {
    case "offline":
      return "You are offline. Test again when you are back online.";
    case "providers_closed":
      return "This chai may not open job sites.";
    case "recovery_required":
      return "Chai first wants you to look at your data. Go to Where jobs come from, then test again.";
    case "automation_paused":
      return "All automatic work is paused. Let it go on, then test again.";
    case "invalid_url":
    case "invalid_job_path":
      return "";
  }
  if (error?.name === "TimeoutError")
    return "This took too long. Chai may still be working on it. Try again later.";
  if (error instanceof ApiError && error.status === 403) return NOT_OWNER;
  return error
    ? "The test did not work. Check the address, then try again."
    : "";
}

/** Only the person whose chai this is may try a site. */
export const NOT_OWNER = "Sign in again, then test it.";

/** One try of a sitemap. It is no form, so Enter in a field sends nothing. */
export function SitemapFields({
  preview,
}: {
  preview: ReturnType<typeof useSitemapTest>;
}) {
  const { input, clear, pending, data, code, error } = preview;
  const status = useRef<HTMLDivElement>(null);
  const invalid = useRef<HTMLInputElement>(null);
  const message = failure(code, error);
  useEffect(() => {
    if (invalid.current) invalid.current.focus();
    else if (data || message || pending)
      status.current?.scrollIntoView({ block: "nearest" });
  }, [code, data, message, pending]);
  return (
    <>
      <p>
        Read the site’s terms first. Chai opens up to three of its job pages and
        keeps nothing.
      </p>
      {fields.map(([key, label, placeholder, problem]) => {
        const bad = code === "invalid_" + key;
        return (
          <Field
            key={key}
            label={label}
            error={bad && "This cannot be used."}
            hint={
              bad &&
              (input[key].length > 2000 ? "At most 2,000 letters." : problem)
            }
          >
            <Input
              ref={bad ? invalid : null}
              data-focus={key === "url" ? "" : undefined}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              inputMode="url"
              placeholder={placeholder}
              value={input[key]}
              onChange={(event) =>
                clear({ ...input, [key]: event.target.value })
              }
            />
          </Field>
        );
      })}
      <div ref={status} aria-live="polite">
        {pending ? (
          <p>
            Testing. Chai waits between two pages, so this can take 20 seconds
            and more.
          </p>
        ) : message ? (
          <p>
            <strong>{message}</strong>
          </p>
        ) : (
          data && (
            <Suspense>
              <Results result={data} />
            </Suspense>
          )
        )}
      </div>
    </>
  );
}
