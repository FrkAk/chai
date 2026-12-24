import { OldData } from "../../shell/OldData";
import { formatTime } from "../../ui/format";
import { TextButton } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { Over } from "../../ui/Over";
import { Trouble } from "../../ui/Trouble";
import { failedTasks, isActive, type CheckView } from "./model";
import { checkDay, checkWords } from "./words";
import { useRecentChecks } from "./queries";
import type { SourceActions } from "./useSourceActions";

/** One check: when, what it found or why it did not work, and what can be done. */
export function Check({
  check,
  actions,
  named,
  brief,
}: {
  check: CheckView;
  actions: SourceActions;
  /** Why it did not work stands above the list already. */
  brief?: boolean;
  /** In a list of several sources: say which one, and always the time. */
  named?: boolean;
}) {
  const offline = useOffline();
  const when = check.started_at || check.created_at;
  const day = checkDay(when);
  const name = check.source_name || "A removed source";
  const active = isActive(check.state);
  const { stopping } = actions;
  return (
    <div>
      <div className="ch-row">
        <div className="grow">
          {named && (
            <>
              <strong>{check.managed ? `Reviewed: ${name}` : name}</strong>
              <br />
            </>
          )}
          <time dateTime={when}>
            {named && !day.includes(",") ? `${day}, ${formatTime(when)}` : day}
          </time>
          <br />
          {checkWords(check, brief)}
        </div>
        {named && active && (
          <TextButton
            aria-label={`Stop checking ${name}`}
            disabled={offline || (!!stopping && stopping !== check.id)}
            busy={stopping === check.id && "Stopping"}
            onClick={() => actions.stop(check.id, check.source_name)}
          >
            Stop
          </TextButton>
        )}
        {check.state === "failed" &&
          failedTasks(check).length > 0 &&
          check.source_id &&
          !check.managed && (
            <TextButton
              aria-label={`Again: ${name}, ${day}`}
              disabled={offline}
              onClick={() => actions.again(check)}
            >
              Again
            </TextButton>
          )}
      </div>
    </div>
  );
}

/** The last twenty checks of all sources, also of those that are deleted. */
export function AllChecks({
  actions,
  onClose,
}: {
  actions: SourceActions;
  onClose: () => void;
}) {
  const checks = useRecentChecks(true);
  return (
    <Over title="The last checks" onClose={onClose}>
      <OldData reads={[checks]} />
      {checks.data ? (
        checks.data.length ? (
          <div className="ch-rows">
            {checks.data.map((check) => (
              <Check key={check.id} check={check} actions={actions} named />
            ))}
          </div>
        ) : (
          <p>Nothing was checked yet.</p>
        )
      ) : checks.isError ? (
        <Trouble
          title="Could not load the last checks"
          onRetry={() => void checks.refetch()}
          trying={checks.isFetching}
        >
          Chai did not answer. Your sources are not affected.
        </Trouble>
      ) : (
        <p role="status">Loading the last checks.</p>
      )}
    </Over>
  );
}
