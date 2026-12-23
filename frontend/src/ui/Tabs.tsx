import { useRef, type ComponentProps, type KeyboardEvent } from "react";
import { formatNumber } from "./format";
import { cycleIndex } from "./keys";
import { Gap } from "./Marks";

/** The ids that tie a tab to its panel. */
const tabId = (group: string, id: string) => `${group}-tab-${id}`;
const panelId = (group: string) => `${group}-panel`;

/** What the chosen tab shows. `group` and `value` are those of the tabs. */
export function Panel({
  group,
  value,
  ...rest
}: ComponentProps<"div"> & { group: string | null; value: string }) {
  // At another width the same content can stand outside the tabs.
  if (!group) return <div {...rest} />;
  return (
    <div
      role="tabpanel"
      id={panelId(group)}
      aria-labelledby={tabId(group, value)}
      {...rest}
    />
  );
}

interface Props<T extends string> {
  /** Names the tabs and their `Panel`. */
  group: string;
  label: string;
  value: T;
  onChange: (id: T) => void;
}

/** Tabs with the arrow keys, Home and End. */
function TabList<T extends string>({
  group,
  label,
  value,
  onChange,
  items,
  className,
}: Props<T> & {
  items: { id: T; label: string; count?: number | null }[];
  className: string;
}) {
  const list = useRef<HTMLDivElement>(null);
  /** Choose and focus the tab an arrow leads to. */
  function onKeyDown(event: KeyboardEvent) {
    const from = items.findIndex((item) => item.id === value);
    const next = cycleIndex(event.key, from, items.length, "horizontal");
    if (next === null) return;
    event.preventDefault();
    onChange(items[next].id);
    list.current?.querySelectorAll<HTMLElement>("[role=tab]")[next].focus();
  }
  return (
    <div
      ref={list}
      className={className}
      role="tablist"
      aria-label={label}
      onKeyDown={onKeyDown}
    >
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          role="tab"
          id={tabId(group, item.id)}
          aria-selected={item.id === value}
          aria-controls={panelId(group)}
          tabIndex={item.id === value ? 0 : -1}
          onClick={() => onChange(item.id)}
        >
          {item.count !== undefined && (
            <>
              <b>{item.count === null ? "…" : formatNumber(item.count)}</b>
              <Gap />
            </>
          )}
          {item.label}
        </button>
      ))}
    </div>
  );
}

/** Parts of one thing, one at a time. */
export function Tabs<T extends string>(
  props: Props<T> & { items: { id: T; label: string }[] },
) {
  return <TabList {...props} className="ch-tabs" />;
}

/** Groups of a list, each with how many it holds, `null` when not known yet. */
export function Groups<T extends string>(
  props: Props<T> & { items: { id: T; label: string; count: number | null }[] },
) {
  return <TabList {...props} className="ch-groups" />;
}
