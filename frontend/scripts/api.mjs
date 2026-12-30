// The dashboard's API types, generated from the backend's OpenAPI document.
//
//   npm run api:gen     writes src/api/schema.d.ts
//   npm run api:check   exits with 1 when src/api/schema.d.ts is not what the
//                       backend generates now (a model changed without api:gen)

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import * as prettier from "prettier";

const frontend = fileURLToPath(new URL("..", import.meta.url));
const target = new URL("../src/api/schema.d.ts", import.meta.url);
const check = process.argv.includes("--check");

const schema = JSON.parse(
  execFileSync(
    "uv",
    ["run", "--project", "..", "python", "-m", "chai.web.openapi"],
    {
      cwd: frontend,
      timeout: 60000,
      encoding: "utf8",
      maxBuffer: 64 * 1024 * 1024,
    },
  ),
);

/** Stop on new OpenAPI or JSON Schema keywords until we know their effect on the types. */
function checkKeys(object, allowed) {
  const keys = allowed.split(" ");
  for (const key of Object.keys(object))
    if (!keys.includes(key))
      throw new Error(`Unsupported OpenAPI field: ${key}`);
}

/** Show descriptions and defaults on hover without letting them end a comment. */
function doc(text = "", value) {
  if (value !== undefined)
    text += `${text ? "\n" : ""}@default ${JSON.stringify(value)}`;
  if (!text) return "";
  const lines = text.replaceAll("*/", "*\\/").replaceAll("\n", "\n * ");
  return `\n/**\n * ${lines}\n */\n`;
}

/** Render the subset of JSON Schema produced by the backend. */
function typeOf(s) {
  const metadata = "title description default";
  if (s.$ref) {
    checkKeys(s, `${metadata} $ref`);
    const name = s.$ref.split("/").at(-1);
    if (
      s.$ref !== `#/components/schemas/${name}` ||
      !Object.hasOwn(schema.components.schemas, name)
    )
      throw new Error(`Unknown reference: ${s.$ref}`);
    return `components["schemas"][${JSON.stringify(name)}]`;
  }
  if (s.anyOf || s.oneOf) {
    checkKeys(
      s,
      `${metadata} ${s.anyOf ? "anyOf x-owner-only" : "oneOf discriminator"}`,
    );
    if (s.discriminator) checkKeys(s.discriminator, "propertyName mapping");
    return (s.anyOf ?? s.oneOf).map(typeOf).join(" | ");
  }
  switch (s.type) {
    case "string":
    case "boolean":
    case "number":
    case "integer":
    case "null":
      checkKeys(
        s,
        `${metadata} type enum const format minimum maximum exclusiveMinimum multipleOf minLength maxLength pattern`,
      );
      if ("const" in s) return JSON.stringify(s.const);
      if (s.enum)
        return s.enum.map((value) => JSON.stringify(value)).join(" | ");
      return s.type === "integer" ? "number" : s.type;
    case "array":
      checkKeys(s, `${metadata} type items minItems maxItems uniqueItems`);
      return `Array<${typeOf(s.items)}>`;
    case "object": {
      checkKeys(
        s,
        `${metadata} type properties required additionalProperties propertyNames patternProperties maxProperties`,
      );
      if (s.propertyNames) checkKeys(s.propertyNames, "enum");
      const parts = [];
      if (s.properties) {
        const fields = Object.entries(s.properties).map(([name, field]) => {
          // The dashboard sees defaulted model fields as present, even on input.
          const required = s.required?.includes(name) || "default" in field;
          return `${doc(field.description, field.default)}${JSON.stringify(name)}${required ? "" : "?"}: ${typeOf(field)};`;
        });
        parts.push(`{${fields.join("")}}`);
      }
      // Pattern and enum restrictions on keys are enforced by the server.
      const values = Object.values(s.patternProperties ?? {}).map(typeOf);
      if (s.additionalProperties)
        values.push(
          s.additionalProperties === true
            ? "unknown"
            : typeOf(s.additionalProperties),
        );
      if (values.length) parts.push(`Record<string, ${values.join(" | ")}>`);
      if (parts.length) return parts.join(" & ");
      break;
    }
    case undefined:
      // Empty schemas allow arbitrary JSON (including ErrorBody.details).
      if (typeof s !== "object") break;
      checkKeys(s, "title description");
      return "unknown";
  }
  throw new Error(`Unsupported schema: ${JSON.stringify(s)}`);
}

/** Group parameters by location. A group is optional if all its fields are. */
function parameters(params = []) {
  for (const p of params) {
    checkKeys(p, "in name required schema description");
    if (!["query", "path"].includes(p.in))
      throw new Error(`Unsupported parameter location: ${p.in}`);
  }
  return ["query", "header", "path", "cookie"]
    .map((location) => {
      const group = params.filter((p) => p.in === location);
      if (!group.length) return `${location}?: never;`;
      const fields = group.map(
        (p) =>
          `${doc(p.description, p.schema.default)}${JSON.stringify(p.name)}${p.required ? "" : "?"}: ${typeOf(p.schema)};`,
      );
      return `${location}${group.some((p) => p.required) ? "" : "?"}: {${fields.join("")}};`;
    })
    .join("");
}

/** Map each media type to the body it carries. */
function content(media) {
  return Object.entries(media)
    .map(([name, item]) => {
      checkKeys(item, "schema examples");
      for (const example of Object.values(item.examples ?? {}))
        checkKeys(example, "summary description value");
      return `${JSON.stringify(name)}: ${typeOf(item.schema)};`;
    })
    .join("");
}

/** Describe a request and its responses, keyed by HTTP status. */
function operation(op) {
  checkKeys(
    op,
    "description operationId responses summary tags x-chai-access parameters requestBody x-chai-mcp security",
  );
  const body = op.requestBody;
  if (body) checkKeys(body, "content required");
  const responses = Object.entries(op.responses).map(([status, r]) => {
    checkKeys(r, "description content");
    return `${doc(r.description)}${status}: {headers: Record<string, unknown>; ${r.content ? `content: {${content(r.content)}}` : "content?: never"}};`;
  });
  return `${JSON.stringify(op.operationId)}: {
    parameters: {${parameters(op.parameters)}};
    requestBody${body?.required ? "" : "?"}: ${body ? `{content:{${content(body.content)}}}` : "never"};
    responses: {${responses.join("")}};
  };`;
}

checkKeys(schema, "openapi info components paths security tags");
checkKeys(schema.info, "description title version");
checkKeys(schema.components, "schemas securitySchemes");
for (const tag of schema.tags) checkKeys(tag, "name description");
for (const scheme of Object.values(schema.components.securitySchemes))
  checkKeys(scheme, "type description in name scheme");
if (schema.openapi !== "3.1.0")
  throw new Error(`Unsupported OpenAPI version: ${schema.openapi}`);

const models = Object.entries(schema.components.schemas).map(
  ([name, s]) => `${doc(s.description)}${JSON.stringify(name)}: ${typeOf(s)};`,
);
const operations = [];
const paths = Object.entries(schema.paths).map(([path, item]) => {
  const verbs = "get put post delete options head patch trace";
  checkKeys(item, verbs);
  const methods = verbs.split(" ").map((method) => {
    const op = item[method];
    if (!op) return `${method}?: never;`;
    operations.push(operation(op));
    return `${doc(op.summary + "\n" + op.description)}${method}: operations[${JSON.stringify(op.operationId)}];`;
  });
  return `${JSON.stringify(path)}: {parameters: {${parameters()}}; ${methods.join("")}};`;
});
const header =
  "// Generated from the backend's OpenAPI document by `npm run api:gen`.\n" +
  "// Do not edit: change the backend models and run `npm run api:gen` again.\n\n";
const types = await prettier.format(
  header +
    `
export interface paths { ${paths.join("")} }
export type webhooks = Record<string, never>;
export interface components {
  schemas: { ${models.join("")} };
  responses: never;
  parameters: never;
  requestBodies: never;
  headers: never;
  pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations { ${operations.join("")} }
`,
  { parser: "typescript", filepath: fileURLToPath(target) },
);

if (!check) {
  writeFileSync(target, types);
  console.log(`Wrote ${fileURLToPath(target)}.`);
} else if (!existsSync(target) || readFileSync(target, "utf8") !== types) {
  console.error(
    "src/api/schema.d.ts differs from the backend's OpenAPI document. " +
      "Run `npm --prefix frontend run api:gen` and commit the result.",
  );
  process.exit(1);
} else {
  console.log("src/api/schema.d.ts matches the backend's OpenAPI document.");
}
