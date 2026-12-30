import type { Schema } from "../../api/client";
import { named } from "../../ui/format";
import { DETAILS, reported, type Provider } from "./programs";

/** What else starts with the harness, beside the permission for this run. */
export function Startup({
  id,
  program,
}: {
  id: Provider;
  program?: Schema<"AIProgram">;
}) {
  if (id !== "antigravity") return null;
  const { startup } = program ?? {};
  const words = DETAILS[id];
  const names = startup && [
    ...startup.hooks.map((name) => `hook “${reported(name)}”`),
    ...startup.servers.map((name) => `tool server “${reported(name)}”`),
    ...startup.plugins.map((name) => `plugin “${reported(name)}”`),
  ];
  return (
    <>
      <p>{words.privacy}</p>
      {!names ? (
        <p>{words.unknown}</p>
      ) : (
        names.length > 0 && (
          <p className="any">
            {words.starts} {named(names, names.length)}.
          </p>
        )
      )}
    </>
  );
}
