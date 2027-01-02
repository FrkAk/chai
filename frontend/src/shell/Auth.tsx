import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, call } from "../api/client";
import { AWAKE, isHere, thisComputer } from "../ui/computer";
import { EnterCode } from "./EnterCode";
import { Quiet } from "../screens/setup/Quiet";
import { Button } from "../ui/Button";
import { Field, Input } from "../ui/Field";
import { plural } from "../ui/format";
import { Password } from "../ui/Password";
import { Trouble } from "../ui/Trouble";

/** The browser session: whether an owner exists and is signed in. */
export interface Session {
  configured: boolean;
  /** A new installation asks for the one-time code printed to its log. */
  setup_code?: boolean;
  authenticated: boolean;
  device?: boolean;
  csrf_token?: string;
  /** Which workspace is signed in, told apart from others at this address. */
  workspace?: string | null;
  /** A disposable demo workspace (`python -m chai demo`). */
  demo?: boolean;
}

/** The fields, and what is wrong with them. */
type Name = "setup_code" | "password" | "confirm";
type Wrong = Partial<Record<Name | "form" | "wait", string>>;

/** Why chai did not open, at the field it is about. */
function refused(error: unknown, link: boolean): Wrong {
  if (!(error instanceof ApiError))
    return {
      form: isHere()
        ? "Chai is not running. Start it, then try again."
        : `Chai cannot be reached. ${AWAKE}`,
    };
  switch (error.code) {
    case "login_failed":
      return { password: "That is not it." };
    case "setup_code":
      return {
        setup_code: link
          ? "This link is too old. Start chai again for a fresh one."
          : "This is not the code.",
      };
    case "login_rate":
    case "login_backoff": {
      const { retry_after_seconds: seconds = 60 } = (error.details ?? {}) as {
        retry_after_seconds?: number;
      };
      return {
        password: "These were too many tries.",
        wait: `Try again in ${plural(seconds, "second")}.`,
      };
    }
    case "already_configured":
      return { form: "Chai has a password already. Load this page again." };
    default:
      return { form: error.message };
  }
}

interface Props {
  configured: boolean;
  setupCode?: boolean;
  onSuccess: (session: Session) => void;
}

/** The way in: the password, or on another device a code from Settings. */
export default function Auth(props: Props) {
  const [code, setCode] = useState(() => props.configured && !isHere());
  return code ? (
    <EnterCode onSuccess={props.onSuccess} onPassword={() => setCode(false)} />
  ) : (
    <WithPassword {...props} />
  );
}

/** The password, or on a new chai the choice of one. */
function WithPassword({ configured, setupCode = false, onSuccess }: Props) {
  const [linkCode, setLinkCode] = useState(
    () => location.hash.match(/^#setup\?code=([A-Z2-9]{4}-[A-Z2-9]{4})$/)?.[1],
  );
  useEffect(() => {
    if (linkCode) history.replaceState(null, "", "#setup");
  }, [linkCode]);
  const [wrong, setWrong] = useState<Wrong>({});
  const [pending, setPending] = useState(false);
  const asksCode = !configured && setupCode && !linkCode;

  // The person goes on where something is wrong.
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    form.current?.querySelector<HTMLElement>("[aria-invalid='true']")?.focus();
  }, [wrong]);

  /** What can be seen without asking chai. */
  function missing(code: string, password: string, again: string): Wrong {
    if (configured) return password ? {} : { password: "Type your password." };
    return {
      ...(asksCode && !code && { setup_code: "The code is missing." }),
      ...(password.length < 10 && { password: "This is too short." }),
      ...(password !== again && {
        confirm: "The two passwords are not the same.",
      }),
    };
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const typed = new FormData(event.currentTarget);
    /** What stands in a field. */
    const text = (name: Name) => String(typed.get(name) ?? "");
    const code = linkCode ?? text("setup_code").trim();
    const password = text("password");
    const found = missing(code, password, text("confirm"));
    setWrong(found);
    if (Object.keys(found).length) return;
    setPending(true);
    try {
      const session = configured
        ? await call(api.POST("/api/v1/auth/login", { body: { password } }))
        : await call(
            api.POST("/api/v1/auth/setup", {
              body: { password, setup_code: code || null },
            }),
          );
      onSuccess(session as Session);
    } catch (error) {
      const why = refused(error, !!linkCode);
      if (why.setup_code) setLinkCode(undefined);
      setWrong(why);
    } finally {
      setPending(false);
    }
  }

  const title = configured ? "Welcome back" : "Come in";
  return (
    <Quiet door>
      <section className="ch-sheet window">
        <form ref={form} className="in" noValidate onSubmit={submit}>
          <h1 className="ch-sign-page">{title}</h1>
          {!configured && (
            <p className="lead">
              Everything is kept on {thisComputer()}. Nothing goes to an AI
              without your yes.
            </p>
          )}
          {asksCode && (
            <Field
              label="Setup code"
              error={wrong.setup_code}
              hint={
                isHere() ? (
                  <>
                    Type <code>uv run chai</code> again to open this page
                    without a code. With <code>uv run chai dashboard</code>, the
                    code is in the terminal.
                  </>
                ) : (
                  <>
                    On the computer chai runs on, type <code>uv run chai</code>{" "}
                    again: the page opens there without a code. If you started
                    chai with <code>uv run chai dashboard</code>, the code is in
                    that terminal.
                  </>
                )
              }
            >
              <Input
                name="setup_code"
                autoFocus
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                placeholder="XXXX-XXXX"
                maxLength={50}
              />
            </Field>
          )}
          <Password
            label={configured ? "Password" : "Choose a password"}
            error={wrong.password}
            hint={
              configured
                ? wrong.password && (wrong.wait ?? "Try again.")
                : "At least 10 letters or numbers. Write it down, nobody can send you a new one."
            }
            name="password"
            autoFocus={!asksCode}
            autoComplete={configured ? "current-password" : "new-password"}
          />
          {!configured && (
            <Password
              label="The same again"
              error={wrong.confirm}
              name="confirm"
              autoComplete="new-password"
            />
          )}
          {wrong.form && (
            <Trouble short="The door stays closed.">{wrong.form}</Trouble>
          )}
          <Button main type="submit" busy={pending && "Opening"}>
            Open the door
          </Button>
          {configured && (
            <p>
              Forgot it?{" "}
              <a
                href="https://github.com/FrkAk/chai/blob/main/docs/your-data.md#i-lost-my-password"
                target="_blank"
                rel="noreferrer"
              >
                Choose a new one and keep your data
              </a>
            </p>
          )}
        </form>
      </section>
    </Quiet>
  );
}
