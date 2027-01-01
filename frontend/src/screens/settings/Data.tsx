import { useState } from "react";
import { download, save } from "../../api/client";
import { isRefusal } from "../../api/refusal";
import { useWorkspaceInfo } from "../../query/workspace";
import { OldData } from "../../shell/OldData";
import { useShell } from "../../shell/context";
import { href, navigate, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Drop } from "../../ui/Drop";
import { Check } from "../../ui/Field";
import { today } from "../../ui/days";
import { plural, dayName } from "../../ui/format";
import { Over } from "../../ui/Over";
import { GoesAndStays } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { NotDone, Trouble, Waiting } from "../../ui/Trouble";
import { bytes, moment } from "./model";
import { useBackups, useDeleteBackup, type KeptBackup } from "./queries";
import { Recovery } from "./Recovery";
import { Row } from "./Row";
import { thisComputer } from "../../ui/computer";

const MB = 1024 * 1024;

/** Fetch a file and give it to the browser. `fetching` is its address. */
function useDownload() {
  const { say } = useSlip();
  const [fetching, setFetching] = useState("");
  return {
    fetching,
    async get(path: string, name: string, done: string) {
      if (fetching) return;
      setFetching(path);
      try {
        const file = await download(path);
        save(file.blob, file.filename || name);
        say({ text: done });
      } catch (error) {
        say({
          text: `Nothing was downloaded. ${(error as Error).message}`,
          stays: "refused",
        });
      } finally {
        setFetching("");
      }
    },
  };
}
type Download = ReturnType<typeof useDownload>;

/** Replace everything here with a backup. The page then loads again. */
function Restore({ limit, onClose }: { limit?: number; onClose: () => void }) {
  const { demo } = useShell();
  const [file, setFile] = useState<File | null>(null);
  const [safe, setSafe] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const [refused, setRefused] = useState("");
  // Without an answer it may have happened: this page shows what was before.
  const [unknown, setUnknown] = useState(false);
  /** Send the file; everybody is signed out when it worked. */
  async function replace() {
    setReplacing(true);
    setRefused("");
    try {
      await download("/api/v1/backup/restore", {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/vnd.sqlite3" },
      });
      // After signing in again the page is there, without this sheet.
      history.replaceState(null, "", href("settings", {}, { section: "data" }));
      location.reload();
    } catch (error) {
      if (isRefusal(error)) setRefused((error as Error).message);
      else setUnknown(true);
      setReplacing(false);
    }
  }
  if (unknown) {
    /** Read what is there now. A new sign-in is asked for if it happened. */
    const look = () => {
      history.replaceState(null, "", href("street"));
      location.reload();
    };
    return (
      <Over title="Restore a backup" onClose={look}>
        <Trouble short="Chai cannot tell whether everything was replaced.">
          Its answer did not arrive. Load the page again and sign in if chai
          asks for it. Then look at your jobs and applications before you
          restore anything.
        </Trouble>
        <div className="foot">
          <span />
          <Button main onClick={look}>
            Load the page again
          </Button>
        </div>
      </Over>
    );
  }
  return (
    <Over
      title="Restore a backup"
      onClose={() => {
        if (!replacing) onClose();
      }}
    >
      <h2 className="ch-sign">Replace everything here?</h2>
      <GoesAndStays
        goes={[
          `Your jobs, applications and papers on ${thisComputer()}`,
          "Every sign-in and every key of an agent or script",
        ]}
        stays={
          demo
            ? ["Your password"]
            : ["Your password", "Your choice about daily update checks"]
        }
      />
      <p>Sources stay off until you turn them on again.</p>
      {file ? (
        <div className="ch-drop">
          <strong className="any">{file.name}</strong>
          <span>
            {bytes(file.size)}, from{" "}
            {moment(new Date(file.lastModified).toISOString(), true)}
          </span>
          <TextButton
            disabled={replacing}
            onClick={() => {
              setFile(null);
              setRefused("");
            }}
          >
            Choose another file
          </TextButton>
        </div>
      ) : (
        <Drop
          title="Drop your backup here"
          hint={`One file that ends in .sqlite${limit ? `, up to ${bytes(limit)}` : ""}`}
          rule={{
            kinds: [".sqlite", ".sqlite3", ".db"],
            limit: limit ? Math.floor(limit / MB) : Infinity,
          }}
          onFile={setFile}
        />
      )}
      {refused && <Trouble short="Nothing was replaced.">{refused}</Trouble>}
      <Check checked={safe} onChange={({ target }) => setSafe(target.checked)}>
        I have downloaded a backup of what is here now
      </Check>
      <div className="foot">
        <TextButton onClick={onClose} disabled={replacing}>
          Cancel
        </TextButton>
        <Button
          disabled={!file || !safe}
          busy={replacing && "Replacing everything"}
          onClick={() => void replace()}
        >
          Replace everything
        </Button>
      </div>
    </Over>
  );
}

/** Delete a copy from before an update, once it is asked. */
function DeleteCopy({
  copy,
  onClose,
}: {
  copy: KeptBackup;
  onClose: () => void;
}) {
  const { say } = useSlip();
  const remove = useDeleteBackup();
  const day = dayName(copy.created_at);
  return (
    <Over title="Delete an old copy" size="slim" onClose={onClose}>
      <h2 className="ch-sign">Delete the copy from {day}?</h2>
      <p>
        It was made before chai changed its database. Your daily backups stay.
      </p>
      {remove.isError && (
        <NotDone
          error={remove.error}
          what="It is not deleted."
          unsure="It may be done already. Look at the list before you try again."
        >
          {remove.error.message}
        </NotDone>
      )}
      <div className="foot">
        <Button onClick={onClose}>Keep it</Button>
        <Button
          busy={remove.isPending && "Deleting it"}
          onClick={() =>
            remove.mutate(copy.name, {
              onSuccess: () => {
                say({ text: `Deleted the copy from ${day}.` });
                onClose();
              },
            })
          }
        >
          Delete it
        </Button>
      </div>
    </Over>
  );
}

/** The backups that chai made by itself, and its copies before updates. */
function Kept({
  backups,
  files: { fetching, get },
}: {
  backups: NonNullable<ReturnType<typeof useBackups>["data"]>;
  files: Download;
}) {
  const [deleting, setDeleting] = useState<KeptBackup>();
  const { items, schedule } = backups;
  const { last_attempt } = schedule;
  const failed = last_attempt?.outcome === "failed" && last_attempt;
  if (!items.length && !failed) return null;
  const again = (item: KeptBackup) => {
    const path = `/api/v1/backups/${encodeURIComponent(item.name)}`;
    return (
      <TextButton
        busy={fetching === path && "Downloading"}
        aria-label={`Download ${moment(item.created_at)}`}
        onClick={() => void get(path, item.name, "Your backup is downloaded.")}
      >
        Download
      </TextButton>
    );
  };
  return (
    <section className="stack" aria-labelledby="daily">
      <h2 className="ch-sign" id="daily">
        Daily backups
      </h2>
      <div className="ch-rows">
        {failed && (
          <Row title={`${moment(failed.attempted_at)}: did not work.`}>
            {failed.error || "Chai tries again by itself."}
          </Row>
        )}
        {items.map((item) =>
          item.kind === "scheduled" ? (
            <Row key={item.name} control={again(item)}>
              {moment(item.created_at)}
              <br />
              {bytes(item.size_bytes)}
            </Row>
          ) : (
            <Row
              key={item.name}
              control={
                <span className="ch-acts">
                  {again(item)}
                  <TextButton
                    aria-label={`Delete the copy from ${dayName(item.created_at)}`}
                    onClick={() => setDeleting(item)}
                  >
                    Delete
                  </TextButton>
                </span>
              }
            >
              Copy before an update
              <br />
              {dayName(item.created_at)}, {bytes(item.size_bytes)}
            </Row>
          ),
        )}
      </div>
      {deleting && (
        <DeleteCopy copy={deleting} onClose={() => setDeleting(undefined)} />
      )}
    </section>
  );
}

/** How the backups that chai makes by itself stand. */
function standing({
  enabled,
  last_at,
  last_attempt,
  ok,
  interval_hours,
  keep,
}: NonNullable<ReturnType<typeof useBackups>["data"]>["schedule"]) {
  if (!enabled)
    return {
      lead: "Chai makes no backups by itself",
      text: "They are turned off for this chai. Download one now and then.",
    };
  const often =
    interval_hours === 24
      ? "every day"
      : `every ${plural(interval_hours, "hour")}`;
  const text = `Chai makes one ${often} and keeps the last ${keep}.`;
  if (last_attempt?.outcome === "failed" || (!ok && last_at))
    return {
      lead: "The last backup did not work",
      text: `${last_at ? `The one before is from ${moment(last_at, true)}. ` : ""}Download one yourself.`,
    };
  return {
    lead: last_at ? `Last backup: ${moment(last_at, true)}` : "No backup yet",
    text: last_at ? text : `Chai makes one ${often}. You can download one now.`,
  };
}

/** Your data: backups, moving to another computer, and what is kept. */
export default function Data() {
  const { query } = useRoute();
  const info = useWorkspaceInfo();
  const backups = useBackups();
  const files = useDownload();
  const storage = info.data?.storage;
  const restoring = query.has("restore");
  const open = (restore: boolean) =>
    navigate(
      href(
        "settings",
        {},
        { section: "data", ...(restore && { restore: "1" }) },
      ),
    );
  const is = backups.data && standing(backups.data.schedule);
  return (
    <>
      <OldData reads={[backups, info]} />
      <Recovery />
      {info.data?.demo && (
        <p>
          <strong>This is a demo.</strong> A backup that you put back here, or a
          new password, lasts until the demo stops.
        </p>
      )}
      {backups.isError && !backups.data ? (
        <Trouble
          title="Could not load your backups"
          onRetry={() => void backups.refetch()}
          trying={backups.isFetching}
        >
          Chai did not answer. Your backups are not affected.
        </Trouble>
      ) : is ? (
        <div className="ch-trouble">
          <div className="ch-row wrap">
            <div className="grow">
              <div className="ch-lead">{is.lead}</div>
              {is.text}
            </div>
            <Button
              main
              busy={files.fetching === "/api/v1/backup" && "Downloading"}
              onClick={() =>
                void files.get(
                  "/api/v1/backup",
                  `chai-${today()}.sqlite`,
                  `Your backup is downloaded. It holds your job search and is not encrypted, so keep it safe and not only on ${thisComputer()}.`,
                )
              }
            >
              Download a backup
            </Button>
          </div>
        </div>
      ) : (
        <Waiting>Loading your backups.</Waiting>
      )}
      <div className="ch-rows">
        <Row
          title="Move to another computer"
          control={<Button onClick={() => open(true)}>Restore a backup</Button>}
        >
          Download a backup here. Install chai there, then restore it.
        </Row>
        <Row
          title="Take your records out"
          control={
            <Button
              busy={files.fetching === "/api/v1/export" && "Exporting"}
              onClick={() =>
                void files.get(
                  "/api/v1/export",
                  "chai-records.json",
                  "Your records are downloaded.",
                )
              }
            >
              Export
            </Button>
          }
        >
          One JSON file, without your PDFs.
        </Row>
        {storage && (
          <>
            <Row title="Space">
              {bytes(storage.database_bytes)} used, {bytes(storage.free_bytes)}{" "}
              free
            </Row>
            <Row title="Old checks">
              {storage.retention_days
                ? `Finished checks are kept for ${plural(storage.retention_days, "day")}.`
                : "Finished checks are kept."}{" "}
              Jobs and papers are never removed by themselves.
            </Row>
          </>
        )}
      </div>
      {backups.data && <Kept backups={backups.data} files={files} />}
      {restoring && (
        <Restore
          limit={storage?.restore_limit_bytes}
          onClose={() => open(false)}
        />
      )}
    </>
  );
}
