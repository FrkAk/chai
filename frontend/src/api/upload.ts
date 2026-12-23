// Files on their way into chai: reserve a grant for one, then send its bytes.
import { api, call, transfer, type Schema } from "./client";

/** The media type a file declares: TeX sources whatever the browser says. */
function mediaTypeOf({ name, type }: File) {
  if (/\.(tex|ltx|cls|sty)$/i.test(name)) return "application/x-tex";
  if (/\.pdf$/i.test(name)) return "application/pdf";
  return type || "application/octet-stream";
}

/** Only in a secure context; elsewhere the server names the hash itself. */
export async function sha256(file: File) {
  if (!globalThis.crypto?.subtle) return undefined;
  const digest = await crypto.subtle.digest(
    "SHA-256",
    await file.arrayBuffer(),
  );
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

/** Reserve the transfer separately when the destination must be rechecked before sending bytes. */
export async function reserveUpload(
  owner_type: "template" | "document" | "career",
  owner_id: string,
  file: File,
  source_sha256?: string | null,
) {
  return call(
    api.POST("/api/v1/files/uploads", {
      body: {
        owner_type,
        owner_id,
        name: file.name,
        size: file.size,
        sha256: await sha256(file),
        media_type: mediaTypeOf(file),
        ...(source_sha256 && { source_sha256 }),
      },
    }),
  );
}

/** Add a file to its owner. A PDF can name the source it was made from. */
export async function upload(
  owner_type: "template" | "document" | "career",
  owner_id: string,
  file: File,
  source_sha256?: string | null,
): Promise<Schema<"WorkspaceFile">> {
  const grant = await reserveUpload(owner_type, owner_id, file, source_sha256);
  return (await transfer(grant, file)).json();
}
