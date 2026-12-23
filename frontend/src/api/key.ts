/** A key for something new, unique enough for one person: chai makes it only once. */
export const newKey = () =>
  crypto.getRandomValues(new Uint32Array(3)).join("-");
