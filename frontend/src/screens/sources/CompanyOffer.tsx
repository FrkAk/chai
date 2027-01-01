import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError, call, signedIn } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { jobLink } from "../jobs/link";
import { shortUrl } from "./model";
import { TermsNotice } from "./Terms";

/** Keep the same suggestion on Sources for the day, even after a reload. */
function today(value?: string) {
  const key = "chai-company-offer:" + signedIn;
  const day = new Date().toDateString() + ":";
  try {
    if (value)
      localStorage.setItem(key, value === "hidden" ? value : day + value);
    const saved = localStorage.getItem(key);
    if (saved === "hidden") return "done";
    if (saved?.startsWith(day)) return saved.slice(day.length);
  } catch {
    // Without storage a decision still removes this company from the workspace.
  }
}

/** On an open ad, ask about its own company even when suggestions are hidden. */
export default function CompanyOffer({ job }: { job?: string }) {
  const { say } = useSlip();
  const [hidden, hide] = useState(false);
  const { data } = useQuery({
    queryKey: ["sources", "company-offer", job],
    staleTime: 0,
    enabled: !hidden,
    queryFn: async ({ signal }) => {
      const job_id = job ?? today();
      if (job_id === "done") return null;
      const offer = await call(
        api.GET("/api/v1/sources/company-offer", {
          params: { query: { job_id } },
          signal,
        }),
      );
      if (!job && offer && !job_id) today(offer.job_id);
      return offer;
    },
  });
  const choice = useApiMutation({
    touches: ["sources", "collection", "providers"],
    mutationFn: (follow: boolean) =>
      call(
        api.POST("/api/v1/sources/company-offer", {
          body: { job_id: data!.job_id, digest: data!.digest, follow },
          signal: AbortSignal.timeout(90000),
        }),
      ),
    onSuccess: (saved) => {
      if (!job || today() === job) today("done");
      hide(true);
      if (saved)
        say({
          text: (
            <>
              Added <strong>{saved.name}</strong>. Chai looks there now.{" "}
              <a
                className="ch-link"
                href={href("sources", {}, { source: saved.id })}
              >
                Where jobs come from
              </a>
            </>
          ),
        });
    },
  });
  if (!data || hidden) return null;
  const testing = choice.isPending && choice.variables;
  return (
    <div className="ch-sheet">
      <div className="in stack">
        <p>
          <a className="ch-link" href={href("jobs", {}, jobLink(data.job_id))}>
            {data.company} · {data.title}
          </a>{" "}
          {data.area ? (
            <>
              Chai looks for jobs {data.area} at{" "}
              {shortUrl(data.url).replace(/\/[a-z]{2}\/vacancies$/, "")}.
            </>
          ) : (
            shortUrl(data.url)
          )}
        </p>
        {data.terms && <TermsNotice site={data.terms} />}
        {testing && <p role="status">This can take a minute.</p>}
        {choice.error && (
          <Trouble short={choice.error.message}>
            {choice.error instanceof ApiError &&
              choice.error.status < 500 &&
              "Nothing is saved."}
          </Trouble>
        )}
        <div className="ch-acts">
          {data.area ? (
            <Button
              busy={testing && "Testing"}
              disabled={choice.isPending && !testing}
              onClick={() => choice.mutate(true)}
            >
              {choice.error ? "Test it again" : "Follow this company"}
            </Button>
          ) : (
            <a
              className="ch-btn"
              href={href(
                "source",
                {},
                { kind: "company", board: data.url, company: data.company },
              )}
            >
              Follow one company
            </a>
          )}
          <TextButton
            disabled={choice.isPending}
            onClick={() => choice.mutate(false)}
          >
            Not this company
          </TextButton>
          {!job && (
            <TextButton
              disabled={choice.isPending}
              onClick={() => {
                today("hidden");
                hide(true);
              }}
            >
              Hide company suggestions
            </TextButton>
          )}
        </div>
      </div>
    </div>
  );
}
