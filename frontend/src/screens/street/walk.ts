// The way along a street that is longer than the window.
import { isStill } from "../../ui/look";

/** Which lots stand whole in the window: the first one, and the one after the last. */
export function inSight(street: HTMLElement) {
  const lot = street.querySelector("button")!.offsetWidth;
  // A scroll can stop a part of a pixel before a lot.
  const spare = 0.05;
  return {
    lot,
    from: Math.ceil(street.scrollLeft / lot - spare),
    to: Math.floor((street.scrollLeft + street.clientWidth) / lot + spare),
  };
}

/**
 * Show the next stretch of the street, or with -1 the one before it. After its
 * end comes the tea house again. A press on the way counts from the nearest lot.
 */
export function walk(street: HTMLElement, way: 1 | -1 = 1) {
  const { lot } = inSight(street);
  const step = Math.max(1, Math.floor(street.clientWidth / lot));
  const end = street.scrollWidth - street.clientWidth;
  const at = Math.round(street.scrollLeft / lot);
  const over = way > 0 ? at * lot >= end - lot / 2 : at === 0;
  const left = over ? (way > 0 ? 0 : end) : (at + way * step) * lot;
  const behavior = isStill() ? "instant" : "smooth";
  window.scrollTo({ top: 0, behavior });
  street.scrollTo({ left, behavior });
}

/** Bring a lot into the window, with the person before it, who stands wider. */
export function bring(street: HTMLElement, at: number, atOnce: boolean) {
  const { lot } = inSight(street);
  const behavior = atOnce || isStill() ? "instant" : "smooth";
  const end = Math.ceil((at + 1.15) * lot) - street.clientWidth;
  if (street.scrollLeft < end) street.scrollTo({ left: end, behavior });
  else if (street.scrollLeft > at * lot)
    street.scrollTo({ left: at * lot, behavior });
}
