// The lines of an entry while it is edited: what the person did there.
import { useRef } from "react";
import { TextButton } from "../../ui/Button";
import { Field, Textarea } from "../../ui/Field";
import { Menu, type MenuItem } from "../../ui/Menu";
import { reordered } from "../../ui/gestures";
import { useOrder } from "../../ui/useOrder";
import { newLine, type Line } from "./entry";

/** What holds for a line, in a few words below it. */
const notes = (line: Line) =>
  [
    line.always && "Always in my CV",
    line.hidden && "Hidden",
    line.stored && !line.checked && "Not checked",
  ].filter(Boolean);

export function Lines({
  value,
  onChange,
}: {
  value: Line[];
  onChange: (lines: Line[]) => void;
}) {
  const list = useRef<HTMLDivElement>(null);
  /** Put the row at `from` in the place `to`. */
  const move = (from: number, to: number) =>
    onChange(reordered(value, from, to));
  const order = useOrder(list, value, move);

  /** Focus the words of the line with this key, once it is there. */
  const focus = (key: string) =>
    requestAnimationFrame(() =>
      document.getElementById(`line-${key}`)?.focus(),
    );

  /** Add an empty line after `index` and go to it. */
  function add(index: number) {
    const line = newLine();
    onChange([...value.slice(0, index + 1), line, ...value.slice(index + 1)]);
    focus(line.key);
  }

  /** What can be done with one line. */
  function menu(line: Line, index: number): MenuItem[] {
    /** Change this line. */
    const set = (change: Partial<Line>) => () =>
      onChange(
        value.map((other) =>
          other.key === line.key ? { ...other, ...change } : other,
        ),
      );
    return [
      {
        label: line.always ? "Not always in my CV" : "Always in my CV",
        hint: line.always ? undefined : "In every CV that shows this entry",
        run: set({ always: !line.always }),
      },
      line.checked
        ? { label: "I am not sure it is true", run: set({ checked: false }) }
        : { label: "Yes, it is true", run: set({ checked: true }) },
      {
        label: line.hidden ? "Use it again" : "Hide it. Never use it",
        run: set({ hidden: !line.hidden }),
      },
      {
        label: "Move up",
        disabled: index === 0,
        run: () => move(index, index - 1),
      },
      {
        label: "Move down",
        disabled: index === value.length - 1,
        run: () => move(index, index + 1),
      },
      {
        label: "Take it out",
        last: true,
        run: () => {
          onChange(value.filter((one) => one.key !== line.key));
          const next = value[index + 1] ?? value[index - 1];
          if (next) focus(next.key);
        },
      },
    ];
  }

  return (
    <Field group label="What you did">
      {order.shown.length > 0 && (
        <div className="ch-rows" ref={list}>
          {order.shown.map((line, index) => (
            <div
              key={line.key}
              className="cv-line"
              data-dragged={order.dragged === index || undefined}
              onKeyDown={(event) => order.onKeyDown(index, event)}
            >
              <span
                className="ch-grip"
                aria-hidden="true"
                onPointerDown={(event) => order.start(index, event)}
              />
              <div className="ch-row">
                <Textarea
                  id={`line-${line.key}`}
                  rows={1}
                  aria-label={`Line ${index + 1}`}
                  aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
                  maxLength={5000}
                  value={line.text}
                  onChange={(event) =>
                    onChange(
                      value.map((other) =>
                        other.key === line.key
                          ? { ...other, text: event.target.value }
                          : other,
                      ),
                    )
                  }
                  onKeyDown={(event) => {
                    if (event.key !== "Enter" || event.metaKey || event.ctrlKey)
                      return;
                    // A line is one line: Enter begins the next one.
                    event.preventDefault();
                    if (line.text.trim()) add(index);
                  }}
                />
                <Menu
                  name={`More for line ${index + 1}`}
                  items={menu(line, index)}
                />
              </div>
              {notes(line).length > 0 && (
                <span className="ch-soft">{notes(line).join(". ")}</span>
              )}
            </div>
          ))}
        </div>
      )}
      <div>
        <TextButton onClick={() => add(value.length - 1)}>
          Add a line
        </TextButton>
      </div>
    </Field>
  );
}
