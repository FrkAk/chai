// The small pixel pictures inside controls. Most take the ink of the text beside
// them, so they are drawn here and not files of public/assets/art.

/** The pictures over the places in the dock. */
const PLACES = {
  street:
    "M6 0h2v1h-2zM5 1h4v1h-4zM4 2h6v1h-6zM3 3h8v1h-8zM2 4h10v1h-10zM1 5h12v1h-12zM2 6h10v1h-10zM2 7h2v1h-2zM6 7h2v1h-2zM10 7h2v1h-2zM2 8h2v1h-2zM6 8h2v1h-2zM10 8h2v1h-2zM2 9h6v1h-6zM10 9h2v1h-2zM2 10h6v1h-6zM10 10h2v1h-2zM2 11h6v1h-6zM10 11h2v1h-2z",
  jobs: "M0 0h12v1h-12zM0 1h1v1h-1zM11 1h1v1h-1zM0 2h1v1h-1zM2 2h8v1h-8zM11 2h3v1h-3zM0 3h1v1h-1zM11 3h1v1h-1zM13 3h1v1h-1zM0 4h1v1h-1zM2 4h4v1h-4zM7 4h3v1h-3zM11 4h1v1h-1zM13 4h1v1h-1zM0 5h1v1h-1zM2 5h1v1h-1zM5 5h1v1h-1zM11 5h1v1h-1zM13 5h1v1h-1zM0 6h1v1h-1zM2 6h1v1h-1zM5 6h1v1h-1zM7 6h3v1h-3zM11 6h1v1h-1zM13 6h1v1h-1zM0 7h1v1h-1zM2 7h4v1h-4zM11 7h1v1h-1zM13 7h1v1h-1zM0 8h1v1h-1zM7 8h3v1h-3zM11 8h1v1h-1zM13 8h1v1h-1zM0 9h1v1h-1zM2 9h4v1h-4zM11 9h1v1h-1zM13 9h1v1h-1zM0 10h1v1h-1zM11 10h1v1h-1zM13 10h1v1h-1zM0 11h14v1h-14z",
  desk: "M5 0h4v1h-4zM4 1h6v1h-6zM4 2h6v1h-6zM5 3h4v1h-4zM6 4h2v1h-2zM6 5h2v1h-2zM5 6h4v1h-4zM2 7h10v1h-10zM2 8h10v1h-10zM2 9h10v1h-10zM1 11h12v1h-12z",
  cv: "M2 0h8v1h-8zM2 1h1v1h-1zM9 1h2v1h-2zM2 2h1v1h-1zM4 2h2v1h-2zM9 2h3v1h-3zM2 3h1v1h-1zM4 3h2v1h-2zM11 3h1v1h-1zM2 4h1v1h-1zM11 4h1v1h-1zM2 5h1v1h-1zM4 5h6v1h-6zM11 5h1v1h-1zM2 6h1v1h-1zM11 6h1v1h-1zM2 7h1v1h-1zM4 7h6v1h-6zM11 7h1v1h-1zM2 8h1v1h-1zM11 8h1v1h-1zM2 9h1v1h-1zM4 9h4v1h-4zM11 9h1v1h-1zM2 10h1v1h-1zM11 10h1v1h-1zM2 11h10v1h-10z",
  more: "M1 1h12v1h-12zM1 2h12v1h-12zM1 5h12v1h-12zM1 6h12v1h-12zM1 9h12v1h-12zM1 10h12v1h-12z",
};
export type PlaceIcon = keyof typeof PLACES;

/** The picture of a place in the dock, 14 by 12 art pixels at 2x. */
export function DockIcon({ name }: { name: PlaceIcon }) {
  return (
    <svg
      aria-hidden="true"
      width="28"
      height="24"
      viewBox="0 0 14 12"
      shapeRendering="crispEdges"
    >
      <path fill="currentColor" d={PLACES[name]} />
    </svg>
  );
}

/** The red pen that circles an ad. */
export function PenIcon() {
  return (
    <svg
      aria-hidden="true"
      width="22"
      height="22"
      viewBox="0 0 12 12"
      shapeRendering="crispEdges"
    >
      <path
        fill="currentColor"
        d="M8 0h2v1h1v1h1v2h-1v1h-1v1H9v1H8v1H7v1H6v1H5v1H3v1H0V9h1V7h1V6h1V5h1V4h1V3h1V2h1V1h1z"
      />
      <path
        className="pen-red"
        d="M8 2h1v1h1v1H9v1H8v1H7v1H6v1H5v1H4V8H3V7h1V6h1V5h1V4h1V3h1z"
      />
    </svg>
  );
}

/** The sun or the moon, as chai is now: 12 by 12 art pixels at 3x. */
export function SkyIcon({ dark }: { dark: boolean }) {
  return (
    <svg
      aria-hidden="true"
      width="36"
      height="36"
      viewBox="0 0 12 12"
      shapeRendering="crispEdges"
    >
      {/* The rays, or the shaded side of the moon, lie under the disc. */}
      <path
        d={
          dark
            ? "M4 0h5v1H7v1H6v1H5v3h1v1h1v1h3V7h1v1h-1v2H9v1H8v1H4v-1H2v-1H1V8H0V4h1V2h1V1h2z"
            : "M5 0h2v2H5zM5 10h2v2H5zM0 5h2v2H0zM10 5h2v2h-2zM1 1h1v1h1v1H2V2H1zM10 1h1v1h-1v1H9V2h1zM2 9h1v1H2v1H1v-1h1zM9 9h1v1h1v1h-1v-1H9z"
        }
      />
      <path
        className="disc"
        d={
          dark
            ? "M4 0h4v1H6v1H5v1H4v3h1v1h1v1h1v1h2v1H8v1H6v1H4v-1H2v-1H1V8H0V4h1V2h1V1h2z"
            : "M4 3h4v1h1v4H8v1H4V8H3V4h1z"
        }
      />
    </svg>
  );
}

/** What a stamp says. */
export type Stamp = "applied" | "interview" | "offer" | "closed";

/** A stamp whose pad has the color of what it says. */
export function StampIcon({ name }: { name: Stamp }) {
  return (
    <svg
      aria-hidden="true"
      width="20"
      height="20"
      viewBox="0 0 13 13"
      shapeRendering="crispEdges"
    >
      <path
        fill="currentColor"
        d="M4 0h5v1h1v4H9v2h3v3h1v3H0v-3h1V7h3V5H3V1h1z"
      />
      <path className="stamp-wood" d="M4 1h5v4H8v3h3v2H2V8h3V5H4z" />
      <path className={`stamp-${name}`} d="M1 11h11v1H1z" />
    </svg>
  );
}
