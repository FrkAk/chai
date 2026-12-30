// Which model a program takes for chai, and how much effort it makes.
import { Fragment, useRef, type Dispatch, type SetStateAction } from "react";
import type { Schema } from "../../api/client";
import {
  useCheckAi,
  usePreparation,
  useUpdatePreparation,
} from "../../query/ai";
import { isConflict } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { Input, Select } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { Fold } from "../../ui/Fold";
import { capital, plural } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { useLookup } from "../ai/CompanySearch";
import { firstAi } from "../ai/firstAi";
import {
  DETAILS,
  modelsOf,
  modelName,
  PROGRAMS,
  PROVIDERS,
  withDefaults,
  usesOf,
  usesWords,
  type Provider,
  type Uses,
} from "../ai/programs";
import type { Checks, Saving } from "./useYourAi";

/** What a program is asked for: the checks that go on alone, and all the rest. */
type Work = "checks" | "rest";
const OTHER = "other";
const EFFORTS = ["low", "medium", "high"] as const;

/** What stands in a row. `other` is a model by a name that is typed. */
type Shown = Uses & { other: boolean };
/** What is another now and not saved yet, by row. */
export type Typed = Record<string, Partial<Shown>>;
interface Row {
  key: string;
  id: Provider;
  work: Work;
  defaults: Schema<"RunDefaults">;
  choices: Map<string, string>;
  kept: Uses;
  now: Shown;
}

/** Only a model that is typed can still be without a name. */
const isChanged = ({ kept, now }: Row) =>
  now.model !== kept.model ||
  now.effort !== kept.effort ||
  (now.other && !now.model);

/** One kind of work: its name, its model and its effort. */
function Choices({
  row: { id, work, now, defaults, choices },
  withChecks,
  onChange,
}: {
  row: Row;
  withChecks: boolean;
  onChange: (change: Partial<Shown>) => void;
}) {
  const checks = work === "checks";
  const name = checks
    ? "Checking new jobs"
    : withChecks
      ? "Everything else"
      : DETAILS[id].work;
  const model = defaults.models[id];
  const listed = id === "antigravity";
  const missing =
    listed && now.model && !choices.has(now.model) ? now.model : null;
  return (
    <tr>
      <th scope="row">
        {name}
        {!checks && withChecks && (
          <div className="ch-soft">{DETAILS[id].work}</div>
        )}
        {!checks && id === "codex" && (
          <div className="ch-soft">
            Codex uses Luna for company searches and web searches in chat.
          </div>
        )}
      </th>
      <td data-name="Model">
        <Select
          aria-label={`Model for ${name}, ${PROGRAMS[id].name}`}
          value={now.other ? OTHER : (now.model ?? "")}
          onChange={({ target: { value } }) => {
            const other = !listed && value === OTHER;
            onChange({ model: other ? null : value || null, other });
          }}
        >
          <option value="">{choices.get(model) ?? model}, chai’s choice</option>
          {missing && (
            <option disabled value={missing}>
              {missing}
            </option>
          )}
          {[...choices].map(([model, short]) => (
            <option key={model} value={model}>
              {short}
            </option>
          ))}
          {!listed && <option value={OTHER}>Another one…</option>}
        </Select>
        {/* A failed listing can still return the default alone. */}
        {missing && choices.size > 1 && (
          <p role="status">This model is no longer listed. Choose another.</p>
        )}
        {now.other && (
          <Input
            aria-label="Name of the model"
            placeholder="Name of the model"
            required
            maxLength={60}
            pattern="[A-Za-z0-9][A-Za-z0-9._:\-]{0,59}"
            title={`A name such as ${model}, without spaces`}
            value={now.model ?? ""}
            onChange={({ target }) => onChange({ model: target.value || null })}
          />
        )}
      </td>
      {!listed && (
        <td data-name="Effort">
          <Select
            aria-label={`Effort for ${name}, ${PROGRAMS[id].name}`}
            value={now.effort ?? ""}
            onChange={({ target }) =>
              onChange({
                effort: EFFORTS.find((one) => one === target.value) ?? null,
              })
            }
          >
            <option value="">{capital(defaults.effort)}, chai’s choice</option>
            {EFFORTS.map((effort) => (
              <option key={effort} value={effort}>
                {capital(effort)}
              </option>
            ))}
          </Select>
        </td>
      )}
    </tr>
  );
}

/** A table for each program, and Save as soon as something is another. */
export default function Model({
  data,
  programs,
  saving: { save, saveChoice, saving },
  typed,
  setTyped,
}: {
  data: Checks;
  /** How they stand on this computer, once that is known. */
  programs?: Schema<"AIPrograms">;
  saving: Saving;
  /** Kept by the page: this part moves on it when something else is pressed. */
  typed: Typed;
  setTyped: Dispatch<SetStateAction<Typed>>;
}) {
  const { say } = useSlip();
  const rest = usePreparation();
  const check = useCheckAi();
  const update = useUpdatePreparation();
  const heading = useRef<HTMLHeadingElement>(null);
  const busy = update.isPending || !!saving;
  const here = PROVIDERS.filter((id) => programs?.[id].state === "signed_in");
  const company = useLookup({});
  const companyHarness = company.data?.provider;

  /** The row of a program, with what is chosen in it now. */
  function rowOf(
    id: Provider,
    work: Work,
    { models, efforts, defaults }: Schema<"Preparation"> | Checks,
  ) {
    const key = `${id} ${work}`;
    const kept = { model: models[id], effort: efforts[id] };
    const choices = modelsOf(id, programs?.[id]);
    const other =
      id !== "antigravity" && !!kept.model && !choices.has(kept.model);
    return {
      key,
      id,
      work,
      defaults,
      choices,
      kept,
      now: { ...kept, other, ...typed[key] },
    };
  }
  const first = data.before_start ? firstAi()?.provider : null;
  const checking = PROVIDERS.find((id) => id === first) ?? data.harness;
  const providers = company.isFetched || !checking ? PROVIDERS : [checking];
  const rows: Row[] = providers.flatMap((id) => [
    ...(id === checking || (!checking && here.includes(id))
      ? [rowOf(id, "checks", data)]
      : []),
    ...(rest.data &&
    (id === checking || id === companyHarness || here.includes(id))
      ? [rowOf(id, "rest", rest.data)]
      : []),
  ]);
  const visible: Provider[] = checking ? [checking] : [];
  const folded: Provider[] = [];
  for (const id of providers) {
    if (id === checking || !rows.some((row) => row.id === id)) continue;
    (!checking || id === companyHarness ? visible : folded).push(id);
  }
  const changed = rows.filter(isChanged);
  const foldedChanges = changed.some((row) => folded.includes(row.id));

  /** What a row changes, and nothing else. An empty name is the default. */
  const changeOf = ({ id, kept, now }: Row) => ({
    provider: id,
    ...(now.model !== kept.model && { model: now.model ?? "" }),
    ...(now.effort !== kept.effort && { effort: now.effort ?? ("" as const) }),
  });
  /** A row is as it is kept again. */
  const settle = ({ key }: Row) =>
    setTyped(({ [key]: _, ...others }) => others);

  /** Each harness choice advances the version for the next one. */
  async function saveAll() {
    if (busy) return;
    let kept = "";
    let said = "Kept.";
    let checksVersion = data.version;
    let version = rest.data?.version;
    try {
      for (const row of changed)
        if (row.work === "checks") {
          const change = { ...changeOf(row), expected_version: checksVersion };
          ({ version: checksVersion } = await saveChoice(change));
          settle(row);
          kept = data.harness ? "Kept for new jobs. " : "Kept in part. ";
          if (row.id === data.harness)
            said = `Kept. The next check uses ${usesWords(row.id, withDefaults(row.id, row.now, row.defaults), programs?.[row.id])}.`;
        }
      for (const row of changed)
        if (row.work === "rest") {
          const change = { ...changeOf(row), expected_version: version };
          ({ version } = await update.mutateAsync(change));
          settle(row);
          kept = "Kept in part. ";
        }
      say({ text: said });
    } catch (error) {
      if (isConflict(error) && error.code === "model_unavailable") {
        check.mutate(false);
        say({ text: kept + error.message, stays: "refused" });
        return;
      }
      say({
        text: !isConflict(error)
          ? `${kept}Chai did not answer${kept && " for the rest"}. Look how it stands before you press again.`
          : kept
            ? `${kept}The rest is not kept: it changed in another window. Look at it and try again.`
            : "This changed in another window, so your change was not kept. Look at it and try again.",
        stays: "refused",
      });
    }
  }
  const { harness, recheck } = data;
  const unread =
    (!!checking || !!companyHarness || here.length > 0) &&
    !rest.data &&
    rest.isError;
  const antigravity = programs?.antigravity;
  const startup = antigravity?.startup;
  const limited =
    antigravity?.state === "signed_in" &&
    antigravity.models &&
    Object.keys(antigravity.models).length === 1 &&
    Object.hasOwn(antigravity.models, data.defaults.models.antigravity) &&
    (!startup || startup.servers.length > 0 || startup.plugins.length > 0);
  const effort = rows.some((row) => row.id !== "antigravity");

  /** Show the work and choices for the harnesses in this part of the form. */
  function tables(ids: readonly Provider[]) {
    return ids.map((id) => {
      const own = rows.filter((row) => row.id === id);
      if (!own.length) return null;
      return (
        <Fragment key={id}>
          <table className="ch-table ai-use">
            <thead>
              <tr>
                <th scope="col">{PROGRAMS[id].name}</th>
                <th scope="col">Model</th>
                {id !== "antigravity" && <th scope="col">Effort</th>}
              </tr>
            </thead>
            <tbody>
              {own.map((row) => (
                <Choices
                  key={row.key}
                  row={row}
                  withChecks={own[0].work === "checks"}
                  onChange={(change) =>
                    setTyped((before) => ({
                      ...before,
                      [row.key]: { ...before[row.key], ...change },
                    }))
                  }
                />
              ))}
            </tbody>
          </table>
          {id === "antigravity" && limited && (
            <p>{DETAILS.antigravity.moreModels}</p>
          )}
        </Fragment>
      );
    });
  }

  if (!rows.length && !unread) return null;
  return (
    <section aria-labelledby="model">
      <form
        className="stack"
        onInvalidCapture={(event) => {
          // The browser needs the folded field in view to show its error.
          const fold = (event.target as HTMLElement).closest("details");
          if (fold) fold.open = true;
        }}
        onSubmit={(event) => {
          event.preventDefault();
          void saveAll();
        }}
      >
        <h2 className="ch-sign" id="model" ref={heading} tabIndex={-1}>
          {effort ? "Model and effort" : "Model"}
        </h2>
        <p>
          A stronger model{effort && " or a higher effort"} takes longer and
          uses more of your plan.
        </p>
        <Fields busy={busy}>
          {tables(visible)}
          {folded.length > 0 && (
            <Fold
              open={foldedChanges}
              keep={foldedChanges}
              title={
                "Other harnesses on this computer" +
                (foldedChanges ? " (unsaved changes)" : "")
              }
            >
              <p>
                Chai uses them when you choose one for a CV, search suggestions,
                a chat or company searches.
              </p>
              {tables(folded)}
            </Fold>
          )}
        </Fields>
        {harness && recheck && !changed.length && (
          <>
            <p>
              <strong>
                Check {plural(recheck.jobs, "job")} again with{" "}
                {modelName(
                  harness,
                  usesOf(data, harness).model,
                  programs?.[harness],
                )}
                ?
              </strong>{" "}
              New ads come first. These checks count toward your daily limit.
              {recheck.later && " Some checks will have to wait."} Ads older
              than 14 days drop out of the queue.
            </p>
            {data.enabled ? (
              <div className="ch-acts">
                <Button
                  busy={busy && "Saving"}
                  onClick={() =>
                    save({ recheck: recheck.version }, () => {
                      say({
                        text: `Added ${plural(recheck.jobs, "job")} to check again.`,
                      });
                      heading.current?.focus({ preventScroll: true });
                    })
                  }
                >
                  Check again
                </Button>
              </div>
            ) : (
              <p>Turn on job checks first.</p>
            )}
          </>
        )}
        {unread && (
          <Trouble
            title="Could not load what you chose"
            onRetry={() => void rest.refetch()}
            trying={rest.isFetching}
          >
            Chai did not answer. It stays as you left it.
          </Trouble>
        )}
        {changed.length > 0 && (
          <div className="ch-acts">
            <Button type="submit" busy={busy && "Saving"}>
              Save
            </Button>
            <TextButton
              onClick={() => {
                setTyped({});
                heading.current?.focus();
              }}
            >
              Leave it as it was
            </TextButton>
          </div>
        )}
      </form>
    </section>
  );
}
