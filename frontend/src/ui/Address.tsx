import { cleanAddress, hostOf } from "./host";

/** An address before chai opens it, its host in bold, or as text if it has no clear one. */
export function Address({ url }: { url: string }) {
  const host = hostOf(url);
  if (!host) return <p className="any">{url}</p>;
  const { href, protocol } = new URL(cleanAddress(url));
  const start = protocol.length + 2;
  return (
    <>
      <p className="any">
        {href.slice(0, start)}
        <strong>{host}</strong>
        {href.slice(start + host.length)}
      </p>
      {host.includes("xn--") && (
        <p>
          “xn--” stands for letters outside a to z. They can look like others.
        </p>
      )}
    </>
  );
}
