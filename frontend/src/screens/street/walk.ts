// The way along a street that is longer than the window.
import { isStill } from "../../ui/look";

/** How wide one place of the street is. */
export const lotWidth = (street: HTMLElement) =>
  street.querySelector("button")!.offsetWidth;

/**
 * Show the next stretch of the street. After its end comes the tea house again.
 * A press on the way counts from the nearest lot.
 */
export function walk(street: HTMLElement) {
  const lot = lotWidth(street);
  const step = Math.max(1, Math.floor(street.clientWidth / lot));
  const end = street.scrollWidth - street.clientWidth;
  const at = Math.round(street.scrollLeft / lot);
  const left = at * lot >= end - lot / 2 ? 0 : (at + step) * lot;
  const behavior = isStill() ? "instant" : "smooth";
  window.scrollTo({ top: 0, behavior });
  street.scrollTo({ left, behavior });
}

/** Bring a lot into the window, with the person before it, who stands wider. */
export function bring(street: HTMLElement, at: number, atOnce: boolean) {
  const lot = lotWidth(street);
  const behavior = atOnce || isStill() ? "instant" : "smooth";
  const end = Math.ceil((at + 1.15) * lot) - street.clientWidth;
  if (street.scrollLeft < end) street.scrollTo({ left: end, behavior });
  else if (street.scrollLeft > at * lot)
    street.scrollTo({ left: at * lot, behavior });
}
