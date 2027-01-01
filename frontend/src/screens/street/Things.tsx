import { lazy, Suspense, useState } from "react";
import { loaded } from "../../shell/Broken";
import { Button, TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { inDays } from "../../ui/days";
import { dayName } from "../../ui/format";
import type { SlipName } from "../applications/Asking";
import { useChanges } from "../applications/changes";
import { nameOf, type ApplicationRow } from "../applications/words";
import type { Thing } from "./model";

const AppSlip = lazy(async () => ({
  default: (await loaded(() => import("../applications/Slips"))).AppSlip,
}));

/** Keep the application the question was about, even if a refresh moves it. */
export default function Things({ things }: { things: Thing[] }) {
  const [open, setOpen] = useState<{
    name: SlipName;
    app: ApplicationRow;
  } | null>(null);
  const { one, refuse, busy } = useChanges(
    things.flatMap((thing) => thing.apps),
  );
  /** Pause just the weekly question, leaving the quiet days alone. */
  function wait(app: ApplicationRow) {
    const news_on = inDays(7);
    void one(
      app,
      { news_on },
      `Ask about ${nameOf(app)} again on ${dayName(news_on)}.`,
    ).catch(refuse);
  }
  return (
    <>
      {!!things.length && (
        <div className="ch-rows things">
          {things.map(({ title, text, action, href, news }, index) => (
            <div key={href} className="ch-row">
              <div className="grow">
                <strong>{title}</strong>
                <br />
                {text}
              </div>
              <a
                className={cx("ch-btn", !index && "main")}
                href={href}
                aria-label={`${action}: ${title}`}
              >
                {action}
              </a>
              {news && (
                <div className="stack s">
                  {news.reminder && (
                    <div>
                      <strong>Any news from {nameOf(news)}?</strong>
                      <div className="any">{String(news.job.title || "")}</div>
                    </div>
                  )}
                  <div className="ch-acts">
                    <Button
                      disabled={busy}
                      onClick={() => setOpen({ name: "invited", app: news })}
                    >
                      They want to talk
                    </Button>
                    <Button
                      disabled={busy}
                      onClick={() => setOpen({ name: "refused", app: news })}
                    >
                      They said no
                    </Button>
                    <TextButton disabled={busy} onClick={() => wait(news)}>
                      Nothing yet
                    </TextButton>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {open && (
        <Suspense fallback={null}>
          <AppSlip
            key={open.name}
            open={open.name}
            app={open.app}
            change={(patch, text, version = open.app.version) =>
              one({ ...open.app, version }, patch, text)
            }
            onOpen={(name) => setOpen({ name, app: open.app })}
            onClose={() => setOpen(null)}
          />
        </Suspense>
      )}
    </>
  );
}
