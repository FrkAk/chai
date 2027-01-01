import type { ReactNode } from "react";
import { TextButton } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { href } from "../../shell/router";
import { Lamp, Mark } from "../../ui/Marks";
import { Table } from "../../ui/Table";
import { PickFirst, PickRow, Title, once, placeOf } from "./JobCard";
import { ageOf } from "./summary";
import { asideLine, type JobSummary } from "./model";
import { DECIDE, useJobRow } from "./useJobRow";
import type { Find } from "./useFind";

/** One job in a table: its name, two facts and the control of its state. */
function Row({
  job,
  find,
  children,
}: {
  job: JobSummary;
  find: Find;
  /** The cells between the name and the control. */
  children: ReactNode;
}) {
  const offline = useOffline();
  const where = find.where.get(job.id);
  return (
    <tr
      className={find.picked.ids.has(job.id) ? "sel" : undefined}
      {...useJobRow(job, find)}
    >
      <th scope="row">
        <PickRow job={job} find={find} />
        <PickFirst job={job} find={find} />
        <Title job={job} find={find} />
        <br />
        <span className="place">{placeOf(job)}</span>
      </th>
      {children}
      <td className="act">
        {where ? (
          <bdi>{where}</bdi>
        ) : job.triage === "shortlisted" ? (
          job.application && (
            <a
              className="ch-link"
              href={href("application", { id: job.application.id })}
            >
              See your application
            </a>
          )
        ) : (
          <TextButton
            disabled={offline}
            onClick={once(
              () =>
                void find.decide(
                  [job],
                  job.triage === "dismissed" ? "new" : "shortlisted",
                ),
            )}
          >
            {DECIDE[job.triage === "dismissed" ? "new" : "shortlisted"]}
          </TextButton>
        )}
      </td>
    </tr>
  );
}

/** What was put aside: by whom, when and why, with the way back. */
function AsideRows({ find }: { find: Find }) {
  return (
    <Table
      label="Put aside"
      columns={[
        { label: "Job", width: "36%" },
        { label: "Put aside", width: "22%" },
        { label: "Why", width: "28%" },
        { label: "", width: "14%" },
      ]}
    >
      {find.rows.map((job) => (
        <Row key={job.id} job={job} find={find}>
          <td>
            <bdi>{asideLine(job.dismissal)}</bdi>
          </td>
          <td>
            <bdi>{job.dismissal?.reason || "No reason written"}</bdi>
          </td>
        </Row>
      ))}
    </Table>
  );
}

/** Where a job is now, and how far its application is. */
function Where({ job }: { job: JobSummary }) {
  const { application } = job;
  if (job.triage === "new") return "New";
  if (job.triage === "dismissed")
    return <bdi>Put aside. {asideLine(job.dismissal)}</bdi>;
  if (application?.ready) return <Lamp />;
  const stage = application?.stage;
  return stage === "applied" ||
    stage === "interview" ||
    stage === "offer" ||
    stage === "closed" ? (
    <Mark is={stage} />
  ) : (
    "Circled"
  );
}

/** Every job chai knows, wherever it is now. */
function AllRows({ find }: { find: Find }) {
  return (
    <Table
      label="All jobs"
      columns={[
        { label: "Job", width: "42%" },
        { label: "Where it is", width: "22%" },
        { label: "Found", width: "18%" },
        { label: "", width: "18%" },
      ]}
    >
      {find.rows.map((job) => (
        <Row key={job.id} job={job} find={find}>
          <td>
            <Where job={job} />
          </td>
          <td>{ageOf(job, find.view.sort === "found").words}</td>
        </Row>
      ))}
    </Table>
  );
}

/** The jobs of Put aside or of All jobs, as a table. */
export default function Rows({ find }: { find: Find }) {
  return find.view.section === "all" ? (
    <AllRows find={find} />
  ) : (
    <AsideRows find={find} />
  );
}
