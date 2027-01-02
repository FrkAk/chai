import type { Schema } from "../../api/client";
import { capital, formatNumber, plural } from "../../ui/format";
import { Trouble, Waiting } from "../../ui/Trouble";
import { PROGRAMS } from "../ai/programs";
import { useUsage } from "./queries";

const WORK = {
  check_job: "Checking new jobs",
  read_cv: "Reading a CV",
  propose_searches: "Names for searches",
  chat: "Chat about an application",
  web_search: "Searching the web",
  make_cv: "Making a CV",
} satisfies Record<Schema<"AiRun">["purpose"], string>;

/** Round large counts only after adding up the runs. */
function amount(n: number) {
  return n < 10000
    ? formatNumber(n)
    : "about " + formatNumber(Math.round(n / 1000) * 1000);
}

/** A run that gave no count is different from one that reported zero. */
function count({ runs, tokens, unreported }: Schema<"RunTotal">) {
  const name = plural(runs, "run");
  if (!runs) return name;
  if (unreported === runs) return name + ", tokens unknown";
  return name + ", " + (tokens === 1 ? "1 token" : amount(tokens) + " tokens");
}

/** Keep the period beside the numbers when a phone stacks the columns. */
function row(name: string, values: Schema<"Periods">) {
  return (
    <tr key={name}>
      <th scope="row">{name}</th>
      <td data-name="Today">{count(values.today)}</td>
      <td data-name="Last 7 days">{count(values.week)}</td>
    </tr>
  );
}

/** The totals come first. A cached token was already counted as input. */
function Table({ program, work, total }: Schema<"ProgramUsage">) {
  const { cached_input_tokens: cached, unreported } = total.week;
  const name = PROGRAMS[program].name;
  return (
    <div className="stack s">
      <table className="ch-table ai-use" aria-label={name}>
        <thead>
          <tr>
            <th scope="col">{name}</th>
            <th scope="col">Today</th>
            <th scope="col">Last 7 days</th>
          </tr>
        </thead>
        <tbody>
          {row("Total", total)}
          {Object.entries(WORK).map(
            ([purpose, label]) => work[purpose] && row(label, work[purpose]),
          )}
        </tbody>
      </table>
      {cached > 0 && (
        <p>
          {capital(amount(cached))} of these tokens it had read shortly before.
        </p>
      )}
      {unreported > 0 && (
        <p>
          {unreported === 1
            ? "1 run did not say how many tokens it took. It is missing in the numbers."
            : plural(unreported, "run") +
              " did not say how many tokens they took. They are missing in the numbers."}
        </p>
      )}
    </div>
  );
}

/** Only the work chai asked for, whether or not checks are on now. */
export default function Used() {
  const { data, isPending, isError, refetch, isFetching } = useUsage();
  return (
    <section className="stack" aria-labelledby="used">
      <h2 className="ch-sign" id="used">
        What chai used
      </h2>
      {isPending && <Waiting>Counting runs.</Waiting>}
      {isError && (
        <Trouble
          title="Could not read the counts"
          trying={isFetching}
          onRetry={() => void refetch()}
        >
          {data
            ? "These are the last counts chai showed."
            : "Chai did not answer."}
        </Trouble>
      )}
      {data &&
        (data.programs.length ? (
          <>
            <p>
              Tokens are the pieces of text AI read and wrote. Only work chai
              asked for counts here.
            </p>
            {data.programs.map((item) => (
              <Table key={item.program} {...item} />
            ))}
          </>
        ) : (
          <p>Nothing yet.</p>
        ))}
    </section>
  );
}
