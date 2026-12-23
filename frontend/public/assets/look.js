// Sets <html data-theme> and <html data-motion> before the first paint. It is
// a classic script for <head>: the Content-Security-Policy allows no inline
// script, and a module would run too late. src/ui/look.ts holds the choices
// and announces a new one with the event "chai-choice".
(() => {
  const root = document.documentElement;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  // The header's color, --bar in the tokens, for the frame of the browser.
  // The tag stands before this script: a stylesheet is not here yet to ask.
  const frame = document.querySelector('meta[name="theme-color"]');
  const BAR = { light: "#111d30", dark: "#060b15" };
  const chosen = {};
  let printing = false;

  /** Show the choices; any unknown value counts as the start value. */
  function show() {
    const system = dark.matches ? "dark" : "light";
    const look = ["light", "dark"].includes(chosen.look) ? chosen.look : system;
    root.dataset.theme = printing ? "light" : look;
    frame?.setAttribute("content", BAR[root.dataset.theme]);
    root.dataset.motion = chosen.motion === "still" ? "still" : "moving";
  }

  try {
    chosen.look = localStorage.getItem("chai-look");
    chosen.motion = localStorage.getItem("chai-motion");
  } catch {
    // Storage can be refused; the start values then hold.
  }
  show();
  dark.addEventListener("change", show);
  addEventListener("chai-choice", ({ detail }) => {
    chosen[detail.name] = detail.value;
    show();
  });
  // A picture that is not there leaves its place empty: no broken sign.
  for (const event of ["error", "load"])
    addEventListener(
      event,
      ({ target }) => {
        if (target.localName === "img")
          target.toggleAttribute("data-missing", event === "error");
      },
      true,
    );
  // Paper is white: printing is always light.
  addEventListener("beforeprint", () => {
    printing = true;
    show();
  });
  addEventListener("afterprint", () => {
    printing = false;
    show();
  });
})();
