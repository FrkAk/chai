import { Over } from "../ui/Over";
import { SHEET } from "./shortcuts";
import "./shell.css";

/** The key for commands is ⌘ on a Mac and Ctrl on every other computer. */
const MOD = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";

/** `?`: every key, for the whole of chai and for its lists. */
export default function Keys({ onClose }: { onClose: () => void }) {
  return (
    <Over title="Keyboard shortcuts" size="wide" onClose={onClose}>
      <div className="cols keys">
        {SHEET.map(({ title, items }) => (
          <section key={title} className="stack s">
            <h2 className="ch-sign">{title}</h2>
            <div className="ch-rows">
              {items.map(([keys, label]) => (
                <div key={label}>
                  <div className="ch-row">
                    <div className="grow">{label}</div>
                    {keys.map((key) => (
                      <kbd key={key}>{key === "Mod" ? MOD : key}</kbd>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>
    </Over>
  );
}
