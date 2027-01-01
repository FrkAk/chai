import type { Schema } from "../../api/client";
import { named } from "../../ui/format";
import { DETAILS, reported, type Provider } from "./programs";

/** The hooks, tool servers and plugins that chai found, or nothing. */
export function startsWith({ startup }: Pick<Schema<"AIProgram">, "startup">) {
  const names = startup && [
    ...startup.hooks.map((name) => `hook “${reported(name)}”`),
    ...startup.servers.map((name) => `tool server “${reported(name)}”`),
    ...startup.plugins.map((name) => `plugin “${reported(name)}”`),
  ];
  return names?.length ? named(names, names.length) : null;
}

/** What else starts with the harness, beside the permission for this run. */
export function Startup({
  id,
  program,
}: {
  id: Provider;
  program?: Schema<"AIProgram">;
}) {
  if (id !== "antigravity") return null;
  const words = DETAILS[id];
  const names = program && startsWith(program);
  return (
    <>
      <p>{words.privacy}</p>
      {!program?.startup ? (
        <p>{words.unknown}</p>
      ) : (
        names && (
          <p className="any">
            {words.starts} {names}.
          </p>
        )
      )}
    </>
  );
}
