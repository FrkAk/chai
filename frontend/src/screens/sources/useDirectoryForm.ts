// The state behind the reviewed sources: the choices, the review a person
// sees, and the one confirmation that sends exactly this review.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api, call, type Schema } from "../../api/client";
import {
  afterConfirmation,
  isConfirmed,
  options,
  proposal,
  reviewChanges,
  reviewStatus,
  sameChoice,
  updateSnapshot,
  type Choice,
  type DirectoryRead,
  type Review,
  type Snapshot,
} from "./directory";
import { forgetDraft, keepDraft, readDraft } from "../../ui/drafts";
import { useSettled } from "../../ui/useSettled";
import { sourceKeys } from "./queries";
import { useConfirmSelection } from "./reviewed";

/** The saved choice, or what chai proposes without one. */
function start({ directory, state }: DirectoryRead) {
  if (state.selection) return state.selection;
  const choice = proposal(directory, state.yours);
  return choice && state.suggested
    ? { ...choice, other_countries: undefined, ...state.suggested }
    : choice;
}

/**
 * Read the directory and the saved choice, then what confirming `draft` (or,
 * without one, the saved or proposed choice) would do. A refused review still
 * returns the choices, because changing them can be the way out.
 */
async function readDirectory(draft: string, signal: AbortSignal) {
  const [directory, state] = await Promise.all([
    call(api.GET("/api/v1/sources/directory", { signal })),
    call(api.GET("/api/v1/sources/directory/selection", { signal })),
  ]);
  const read: DirectoryRead = { directory, state };
  let choice: Choice | null = draft ? JSON.parse(draft) : start(read);
  if (!choice) return read;
  try {
    if (choice.circles?.length) {
      read.nearby = await call(
        api.POST("/api/v1/sources/directory/places", {
          body: { circles: choice.circles },
          signal,
        }),
      );
      const { country, cities, other_countries } = read.nearby;
      choice = { ...choice, country, cities, other_countries };
    }
    read.body = {
      expected_version: state.version,
      expected_generation: state.generation,
      expected_directory_revision: directory.revision,
      selection: options(directory, state.selection, choice).selection,
    } satisfies Schema<"SelectionUpdate">;
    read.review = await call(
      api.POST("/api/v1/sources/directory/review", { body: read.body, signal }),
    );
  } catch (error) {
    if (!(error instanceof ApiError) || ![409, 422].includes(error.status))
      throw error;
    read.refusal = error;
  }
  return read;
}

/** What the draft of this list looks like without one. */
const NO_CHOICE: Choice = {
  country: "",
  cities: null,
  kinds: [],
  excluded_keys: [],
};
const KEPT = "reviewed-sources";
/** A confirmation without an answer yet, for the next look at this list. */
let unanswered: Snapshot | null = null;

/**
 * The snapshot on screen changes only with an edit or `again`. Reads that
 * come later (on focus, after a write) just tell whether it still holds: once
 * it does not, or after a confirmation without a clear result, the page
 * stays locked until the person asks for a new review. What was changed and
 * not confirmed is kept as a draft.
 */
export function useDirectoryForm(onAccepted: (review: Review) => void) {
  const [choice, setDraft] = useState(
    () =>
      readDraft<Choice>(KEPT, { ...NO_CHOICE, circles: [] }) ??
      readDraft<Choice>(KEPT, {
        ...NO_CHOICE,
        circles: [],
        other_countries: {},
      }) ??
      readDraft(KEPT, NO_CHOICE) ??
      readDraft<Choice>(KEPT, { ...NO_CHOICE, other_countries: {} }),
  );
  const [shown, setShown] = useState(() => unanswered);
  // A read begun before the write or the explicit retry cannot answer it.
  const [round, setRound] = useState(0);
  const confirm = useConfirmSelection((result) => {
    const next = afterConfirmation(shown!, result);
    unanswered = next.answer === "lost" ? next : null;
    setShown(next);
    setRound((n) => n + 1);
    if (next.answer !== "accepted") return;
    forgetDraft(KEPT);
    onAccepted(shown!.read.review!);
  });
  // This page was left and opened again while the answer was on its way.
  const [awaited, setAwaited] = useState(confirm.pending);
  if (awaited && !confirm.pending) {
    setAwaited(false);
    setShown(unanswered);
    setRound(round + 1);
  }
  useEffect(() => {
    // A new review came after the lost answer.
    if (unanswered?.answer && shown && !shown.answer) unanswered = null;
  }, [shown]);
  const wanted = choice ? JSON.stringify(choice) : "";
  // A review follows the edits.
  const asked = useSettled(wanted, 300);
  const ready = !confirm.pending && asked === wanted;
  const live = useQuery({
    queryKey: [...sourceKeys.review, asked, round],
    enabled: ready,
    staleTime: 0,
    gcTime: 0,
    queryFn: ({ signal }) => readDirectory(asked, signal),
  });
  const answered = ready && live.fetchStatus === "idle";
  const fresh = answered && !live.isError ? live.data : undefined;
  const next = updateSnapshot(shown, fresh);
  if (next !== shown) {
    // Also what the first cities do not offer: other ones may.
    if (!choice) setDraft(fresh ? start(fresh) : null);
    setShown(next);
  }

  const read = shown?.read;
  const area = read?.nearby;
  const draft =
    choice?.circles?.length &&
    area &&
    JSON.stringify(area.circles) === JSON.stringify(choice.circles)
      ? {
          ...choice,
          country: area.country,
          cities: area.cities,
          other_countries: area.other_countries,
        }
      : choice;
  const saved = read?.state.selection ?? null;
  const offered = (choice: Choice) => options(read!.directory, saved, choice);
  const offer = read && draft ? offered(draft) : null;
  const error = answered && live.isError ? live.error : null;
  const { current, reviewing } = reviewStatus(shown, !!error);
  const review = current?.review;
  const answer = shown?.answer;
  const refusal = answer instanceof ApiError ? answer : null;
  const mismatch = shown?.mismatch;
  /** What became of the last confirmation, or of the review itself. */
  function outcomeNow() {
    if (confirm.pending) return "sending";
    if (refusal) return refusal.code === "conflict" ? "changed" : "refused";
    if (answer === "lost") return "lost";
    if (mismatch) return "changed";
    if (answer === "accepted" || (current && isConfirmed(current)))
      return "confirmed";
    return null;
  }
  const outcome = outcomeNow();
  const locked = outcome !== null && outcome !== "confirmed";

  /** The name of a directory source; one no release lists is its key. */
  const name = (key: string) =>
    [read, mismatch ?? fresh]
      .flatMap((each) => each?.directory.items ?? [])
      .find((item) => item.key === key)?.name ?? key;

  return {
    read,
    live,
    /** Not read again, and the line of the page has no time to name. */
    refreshError: !!error && !live.data && !!(review || outcome),
    error: review || outcome ? null : (current?.refusal ?? error),
    draft,
    offer,
    name,
    edited:
      !!offer && !sameChoice(offered(start(read!)!).selection, offer.selection),
    /** An edit replaces the old draft, including any previous confirmation result. */
    change(part: Partial<Choice>) {
      if (locked) return;
      const next = { ...draft!, ...part };
      setDraft(next);
      keepDraft(KEPT, next);
      setShown({ reviewing: true, read: read! });
    },
    /** Go back to what is saved, or to what chai proposes. */
    undo() {
      forgetDraft(KEPT);
      setDraft(start(read!));
      setShown({ reviewing: true, read: read! });
    },
    review,
    reviewing,
    outcome,
    locked,
    accepted: answer === "accepted",
    refusal,
    /** What the newest read says, once it is in. */
    now: fresh?.state,
    changes:
      review && mismatch?.review
        ? reviewChanges(review, mismatch.review, name)
        : [],
    /** Ask for a new review; the choices stay. */
    again() {
      setShown(shown && { ...shown, reviewing: true });
      setRound((n) => n + 1);
    },
    /** Send exactly the review on screen. */
    send() {
      if (outcome || !review || !current?.body) return;
      unanswered = shown;
      confirm.run({
        ...current.body,
        expected_confirmation_version: review.expected_confirmation_version,
        review_digest: review.review_digest,
      });
    },
  };
}

export type Form = ReturnType<typeof useDirectoryForm>;
