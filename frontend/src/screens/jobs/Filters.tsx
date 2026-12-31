import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call } from "../../api/client";
import { useCollection } from "../../query/collection";
import { href } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { CityPicker } from "../sources/CityPicker";
import { cityDraft, cityError, type CityDraft } from "../sources/city";
import { Check, Field, Input, OneOf } from "../../ui/Field";
import { formatNumber } from "../../ui/format";
import { languageName } from "../../ui/languages";
import { sourceName } from "../sources/labels";
import { jobKeys } from "./data";
import {
  EMPLOYMENTS,
  SIGNALS,
  WORK_PLACES,
  foundChoices,
  foundSince,
  listQuery,
  type FilterKey,
  type ListQuery,
} from "./model";
import { companyOf, unspokenLine } from "./filterChoices";
import type { Find } from "./useFind";

/**
 * The values the filters can take among the jobs of the other filters:
 * companies, places, sources, most frequent first.
 */
function useFacets(query: ListQuery, enabled: boolean) {
  const facets = {
    ...query,
    limit: 1,
    include_counts: false,
    include_facets: true,
  } satisfies ListQuery;
  return useQuery({
    queryKey: jobKeys.facets(facets),
    enabled,
    staleTime: 60_000,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/jobs", { params: { query: facets }, signal })),
    select: (page) => page.facets ?? {},
  });
}

/** A filter that is typed: it counts once the person goes on, or with Enter. */
function Typed({
  label,
  placeholder,
  value,
  known,
  read = (text) => text.trim(),
  onChange,
}: {
  label: string;
  placeholder: string;
  value: string;
  /** What the jobs of the list have, offered while typing. */
  known: string[];
  /** What is meant by a typed text, or null if that is not clear. */
  read?: (text: string) => string | null;
  onChange: (value: string) => void;
}) {
  const [typed, setTyped] = useState(value);
  const [unclear, setUnclear] = useState(false);
  useEffect(() => setTyped(value), [value]);
  /** Narrow the list to what is typed. */
  function take() {
    const meant = read(typed);
    setUnclear(meant === null);
    if (meant === null) return;
    setTyped(meant);
    if (meant !== value) onChange(meant);
  }
  const list = `known-${label.toLowerCase()}`;
  return (
    <Field
      label={label}
      error={unclear && "No single company has this name."}
      hint={unclear && "Choose one from the list."}
    >
      <Input
        placeholder={placeholder}
        autoComplete="off"
        list={list}
        value={typed}
        onChange={(event) => {
          setTyped(event.target.value);
          setUnclear(false);
        }}
        onBlur={take}
        onKeyDown={(event) => event.key === "Enter" && take()}
      />
      <datalist id={list}>
        {known.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
    </Field>
  );
}

/** Keep a saved filter visible while its choices load or after its last ad changes. */
function languageOptions(codes: string[] = [], selected: string) {
  const values = new Set(codes);
  if (selected) values.add(selected);
  return Object.fromEntries(
    [...values]
      .map((code) => [code, languageName(code)])
      .sort(([, a], [, b]) => a.localeCompare(b, "en")),
  );
}

/** Everything the list can be narrowed by. */
export default function Filters({ find }: { find: Find }) {
  const { view, setFilter, unspoken } = find;
  const { filters } = view;
  const [editing, setEditing] = useState<CityDraft>();
  const city = filters.circle
    ? (editing ?? cityDraft(find.city))
    : editing?.picked && !cityError(editing)
      ? undefined
      : editing;
  const { data: collection } = useCollection();
  const facets = useFacets(listQuery({ ...view, page: 1 }), true).data ?? {};
  /** The value of a filter and how to change it. */
  const of = (key: FilterKey) => ({
    value: filters[key],
    onChange: (value: string) => setFilter(key, value),
  });
  const sources = [
    ...new Set([filters.source, ...(facets.sources ?? [])].filter(Boolean)),
  ];
  const found = foundChoices().map(({ value, label }) => [value, label]);
  const since = filters.created_since;
  if (since && !found.some(([value]) => value === since))
    found.push([since, foundSince(since)]);
  const spoken = unspoken?.spoken_languages;
  const hides = unspokenLine(unspoken);
  return (
    <>
      <OneOf
        label="Work place"
        any="Anywhere"
        options={WORK_PLACES}
        {...of("work_mode")}
      />
      <OneOf label="Job type" options={EMPLOYMENTS} {...of("employment")} />
      <OneOf
        label="Source"
        any={
          collection?.source_count
            ? `All ${formatNumber(collection.source_count)} sources`
            : "Any"
        }
        options={Object.fromEntries(sources.map((id) => [id, sourceName(id)]))}
        {...of("source")}
      />
      <Typed
        label="Company"
        placeholder="Any"
        known={facets.companies ?? []}
        read={(text) =>
          text === filters.company
            ? text
            : companyOf(text, facets.companies ?? [])
        }
        {...of("company")}
      />
      {city ? (
        <div className="stack s">
          <CityPicker
            value={city}
            submitted={!!city.picked}
            unknown="Try another spelling or search by place name."
            onChange={(next) => {
              setEditing(next);
              if (next.picked && !cityError(next))
                find.setPlace(`${next.picked.id},${Number(next.km)}`);
              else if (filters.circle) find.setPlace("");
            }}
          />
          <div>
            <TextButton
              onClick={() => {
                setEditing(undefined);
                find.setPlace("");
              }}
            >
              Search by place name
            </TextButton>
          </div>
        </div>
      ) : (
        <div className="stack s">
          <Typed
            label="Place"
            placeholder="Any"
            known={facets.locations ?? []}
            {...of("location")}
          />
          <div>
            <TextButton
              onClick={() =>
                setEditing({ ...cityDraft(), text: filters.location })
              }
            >
              Choose by distance
            </TextButton>
          </div>
        </div>
      )}
      <OneOf
        label="Language of the ad"
        options={languageOptions(
          facets.posting_languages,
          filters.posting_language,
        )}
        {...of("posting_language")}
      />
      <OneOf
        label="Found"
        any="Any time"
        options={Object.fromEntries(found)}
        {...of("created_since")}
      />
      <OneOf label="Label" options={SIGNALS} {...of("signal")} />
      <OneOf
        label="Needs a language"
        options={{
          ...languageOptions(facets.required_languages, filters.requires),
          unknown: "Not known",
        }}
        {...of("requires")}
      />
      <OneOf
        label="Pay"
        options={{ true: "Only with pay", unknown: "Not known" }}
        {...of("only_with_pay")}
      />
      {Array.isArray(spoken) && !spoken.length ? (
        <p>
          To hide jobs that need a language you do not speak,{" "}
          <a href={href("preferences")}>say which ones you speak</a>.
        </p>
      ) : (
        <Check
          checked={filters.hide_unspoken === "true"}
          onChange={(event) =>
            setFilter("hide_unspoken", event.target.checked ? "true" : "")
          }
        >
          Hide jobs that need a language I do not speak{" "}
          {hides && <span className="ch-soft">({hides})</span>}
        </Check>
      )}
    </>
  );
}
