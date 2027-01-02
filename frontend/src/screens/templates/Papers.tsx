// How my papers look: every look with a real page made with it.
import { useEffect, useState, type ReactNode } from "react";
import {
  useTemplateFiles,
  useTemplates,
  type Template,
} from "../../query/templates";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href, navigate, useRoute } from "../../shell/router";
import { Button } from "../../ui/Button";
import { TRY_AGAIN } from "../../ui/computer";
import { cx } from "../../ui/cx";
import { Menu, type MenuItem } from "../../ui/Menu";
import { Over } from "../../ui/Over";
import { Trouble, Waiting } from "../../ui/Trouble";
import { showsPdf } from "../../ui/files";
import { useAddFiles, useLook, useNewLook } from "./actions";
import { changedText, inOrder, kindLabel, sampleOf } from "./model";
import { EXAMPLE_CV, EXAMPLE_LETTER } from "./starters";
import "./templates.css";
import { useChooser } from "../../ui/Field";

/** Looks beside each other on a wide page. */
const COLUMNS = 3;

export default function Papers() {
  const { query } = useRoute();
  const list = useTemplates();
  const looks = inOrder(list.data?.items ?? []);
  const fresh = useNewLook();
  // An older address names a look, or a part of the code of the first one.
  const asked = query.get("template") ?? (query.has("tab") && looks[0]?.id);
  useEffect(() => {
    if (asked) navigate(href("look", { id: asked }), { replace: true });
  }, [asked]);

  const ways: MenuItem[] = [
    { label: "Start with the example CV", run: () => fresh.start(EXAMPLE_CV) },
    {
      label: "Start with the example letter",
      run: () => fresh.start(EXAMPLE_LETTER),
    },
    { label: "Choose a .tex file", run: fresh.chooser.open },
  ];
  return (
    <>
      <OldData reads={[list]} />
      <Main>
        <div className="stack l">
          <div>
            <a className="ch-link" href={href("profile")}>
              Back to Profile
            </a>
          </div>
          <div className="ch-row wrap">
            <h1 className="ch-sign-page">How my papers look</h1>
            {looks.length > 0 && <Menu items={ways}>Add a look</Menu>}
          </div>
          <p>
            Chai puts every CV together in its own look. Agents that write for
            you use the others.
          </p>
          {fresh.chooser.field}
          <div className="job-cards">
            <Own />
            {looks.map((look, index) => (
              <Card
                key={look.id}
                look={look}
                names={looks.map(({ name }) => name)}
                edge={(index + 1) % COLUMNS === 0}
              />
            ))}
          </div>
          {list.isError && !list.data ? (
            <Trouble
              page
              title="Chai could not read your looks"
              onRetry={() => void list.refetch()}
              trying={list.isFetching}
            >
              Nothing is lost. {TRY_AGAIN}
            </Trouble>
          ) : !list.data ? (
            <Waiting>Reading your looks</Waiting>
          ) : looks.length ? (
            <div className="ch-row wrap tp-experts">
              <span className="grow">
                <strong>For experts.</strong> The looks for agents are LaTeX
                files. You can edit the code, add fonts and set limits.
              </span>
              <a className="ch-link" href={href("look", { id: looks[0].id })}>
                Open the code
              </a>
            </div>
          ) : (
            <div className="stack">
              <p className="ch-lead">There is no look for agents yet.</p>
              <p>
                A look says how a CV or a letter is set: its fonts, its order
                and its margins. Start with an example and change it later.
              </p>
              <div className="ch-acts">
                <Button
                  main
                  busy={fresh.busy && "Adding"}
                  onClick={() => fresh.start(EXAMPLE_CV)}
                >
                  Start with the example CV
                </Button>
                <Menu name="Other ways to add a look" items={ways.slice(1)}>
                  Another way
                </Menu>
              </div>
            </div>
          )}
        </div>
      </Main>
    </>
  );
}

/** The address of a PDF, to be seen in the page. */
const pdfAt = (id: string) =>
  `/api/v1/files/${encodeURIComponent(id)}/content?inline=true`;

/** The upper part of a page, or the words in its place. */
function Page({
  name,
  src,
  children,
}: {
  name: string;
  src?: string;
  children?: ReactNode;
}) {
  return (
    <div className="ch-paper tp-paper" aria-hidden={!!src && showsPdf()}>
      {src && !showsPdf() ? (
        <p>This browser cannot show the page here. Press “See it large”.</p>
      ) : src ? (
        <iframe
          inert
          tabIndex={-1}
          title={`A page of ${name}`}
          loading="lazy"
          src={`${src}#toolbar=0&navpanes=0&view=FitH`}
          referrerPolicy="no-referrer"
        />
      ) : (
        children
      )}
    </div>
  );
}

/** Show a page in a sheet, or on its own where a sheet cannot. */
const showLarge = (src: string, open: () => void) =>
  showsPdf() ? open() : window.open(src, "_blank", "noopener");

/** The whole page in a sheet. */
function Large({
  name,
  src,
  onClose,
}: {
  name: string;
  src: string;
  onClose: () => void;
}) {
  return (
    <Over title={name} size="wide" onClose={onClose}>
      <iframe
        className="tp-large"
        title={`A page of ${name}, large`}
        src={`${src}#toolbar=0&view=FitH`}
        referrerPolicy="no-referrer"
      />
      <div className="foot">
        <a className="ch-link" href={src} target="_blank" rel="noreferrer">
          Open it in a new tab
        </a>
      </div>
    </Over>
  );
}

/** An invented person's CV as chai prints it (scripts/demo_papers.py). */
const OWN_CV = "/assets/chai-cv.pdf";

/** The look of every CV that chai puts together. Nothing in it can change. */
function Own() {
  const [large, setLarge] = useState(false);
  return (
    <article className="job-card edge" aria-labelledby="own">
      <Page name="Chai’s own look" src={OWN_CV} />
      <h2 id="own">Chai’s own look</h2>
      <div>CV. This is how yours looks when chai puts it together.</div>
      <div className="row">
        <Button
          aria-label="See it large: Chai’s own look"
          onClick={() => showLarge(OWN_CV, () => setLarge(true))}
        >
          See it large
        </Button>
      </div>
      {large && (
        <Large
          name="Chai’s own look"
          src={OWN_CV}
          onClose={() => setLarge(false)}
        />
      )}
    </article>
  );
}

/** One look: a page made with it, and what can be done. */
function Card({
  look,
  names,
  edge,
}: {
  look: Template;
  names: string[];
  edge: boolean;
}) {
  const files = useTemplateFiles(look.id);
  const sample = sampleOf(files.data?.items ?? []);
  const [large, setLarge] = useState(false);
  const { add, busy } = useAddFiles(look);
  const chooser = useChooser((files) => add(files), {
    accept: ".pdf,application/pdf",
  });
  const does = useLook(look, names, () => undefined);
  const src = sample && pdfAt(sample.id);
  const see = {
    label: "See it large",
    run: () => showLarge(src!, () => setLarge(true)),
  };
  const items: MenuItem[] = [
    ...(sample && !look.is_default ? [see] : []),
    ...(!sample && !look.is_default
      ? [
          {
            label: "Add a PDF made with it",
            run: chooser.open,
          },
        ]
      : []),
    { label: "Copy it", disabled: does.copying, run: does.copy },
    { label: "Rename", run: does.rename },
    {
      label: "Download",
      disabled: !does.download,
      run: () => does.download?.(),
    },
    {
      label: "Open the code",
      run: () => navigate(href("look", { id: look.id })),
    },
    { label: "Delete", last: true, atComputer: true, run: does.remove },
  ];
  return (
    <article
      className={cx("job-card", edge && "edge")}
      aria-labelledby={look.id}
    >
      <Page name={look.name} src={src}>
        {files.isSuccess && (
          <p>
            There is no page to show yet. Add a PDF that was made with this
            look.
          </p>
        )}
      </Page>
      <h2 id={look.id}>{look.name}</h2>
      <div>
        {kindLabel(look.kind)}
        {look.is_default && ". Agents use this one"}.{" "}
        {changedText(look.updated_at)}
      </div>
      <div className="row">
        {!look.is_default ? (
          <Button
            aria-label={`Use this one: ${look.name}`}
            busy={does.using && "Keeping"}
            onClick={does.use}
          >
            Use this one
          </Button>
        ) : sample ? (
          <Button aria-label={`See ${look.name} large`} onClick={see.run}>
            See it large
          </Button>
        ) : (
          <Button busy={busy && "Adding"} onClick={chooser.open}>
            Add a PDF
          </Button>
        )}
        <Menu name={`More for ${look.name}`} items={items} />
      </div>
      {chooser.field}
      {does.sheet}
      {large && src && (
        <Large name={look.name} src={src} onClose={() => setLarge(false)} />
      )}
    </article>
  );
}
