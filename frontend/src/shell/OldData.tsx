import { ApiError } from "../api/client";
import { TextButton } from "../ui/Button";
import { Line, useOffline } from "../ui/Frame";
import { formatTime, isoDay, nearDay } from "../ui/format";

/** What a page reads, as its query has it. */
interface Read {
  data: unknown;
  error: unknown;
  dataUpdatedAt: number;
  isFetching: boolean;
  /** Whether the page reads it now, or only knows what others read. */
  isEnabled: boolean;
  refetch: () => unknown;
}

/** When something was read: "14:05", "yesterday, 14:05". */
function readAt(at: number) {
  const day = isoDay(new Date(at));
  const time = formatTime(at);
  return day === isoDay(new Date()) ? time : `${nearDay(day)}, ${time}`;
}

/**
 * The line under the header while a page shows what could not be read again:
 * that chai does not answer, and from when the page is. A page puts it before
 * its `Main`, with the `reads` it stands on, once it has what it is about:
 * without that the page itself says so, and offline the line of the frame does.
 */
export function OldData({ reads }: { reads: Read[] }) {
  const offline = useOffline();
  const old = reads.filter(
    ({ data, error, isEnabled }) => isEnabled && data !== undefined && error,
  );
  if (offline || !old.length) return null;
  const answered = old.every(
    ({ error }) => error instanceof ApiError && error.status < 500,
  );
  return (
    <Line old>
      <span>
        <strong>
          {answered
            ? "This page could not be read again."
            : "Chai does not answer."}
        </strong>{" "}
        This is from{" "}
        {readAt(Math.min(...old.map(({ dataUpdatedAt }) => dataUpdatedAt)))}.
      </span>
      <TextButton
        busy={old.some(({ isFetching }) => isFetching) && "Trying again"}
        onClick={() => old.forEach(({ refetch }) => void refetch())}
      >
        Try again
      </TextButton>
    </Line>
  );
}
