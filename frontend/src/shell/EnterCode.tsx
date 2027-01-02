import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError, call } from "../api/client";
import { Quiet } from "../screens/setup/Quiet";
import { Button, TextButton } from "../ui/Button";
import { AWAKE } from "../ui/computer";
import { Field, Input } from "../ui/Field";
import type { Session } from "./Auth";

/** The session, which also names the computer chai runs on. */
const readSession = async () =>
  (await call(api.GET("/api/v1/auth/session"))) as Session & {
    computer?: string | null;
  };

/**
 * Signing in another device with a code from Settings. The address can carry the
 * code after `#code=`: a browser keeps that part to itself.
 */
export function EnterCode({
  onSuccess,
  onPassword,
}: {
  onSuccess: (session: Session) => void;
  onPassword: () => void;
}) {
  const [computer, setComputer] = useState<string | null>();
  const [wrong, setWrong] = useState("");
  const [pending, setPending] = useState(false);

  const enter = useCallback(
    async (code: string) => {
      setWrong("");
      setPending(true);
      try {
        await call(api.POST("/api/v1/auth/device", { body: { code } }));
        onSuccess(await readSession());
      } catch (error) {
        setWrong(
          error instanceof ApiError
            ? error.message
            : `Chai cannot be reached. ${AWAKE}`,
        );
      } finally {
        setPending(false);
      }
    },
    [onSuccess],
  );
  useEffect(() => {
    readSession().then(
      (session) => setComputer(session.computer),
      () => {
        // The name is not needed to sign in.
      },
    );
    const linked = location.hash.match(/^#code=([\w-]+)$/)?.[1];
    if (!linked) return;
    history.replaceState(null, "", location.pathname);
    void enter(linked);
  }, [enter]);

  /** Send what was typed. */
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code")).trim();
    if (!code) setWrong("Type the code.");
    else if (!pending) void enter(code);
  }

  return (
    <Quiet door>
      <section className="ch-sheet window">
        <form className="in" noValidate onSubmit={submit}>
          <h1 className="ch-sign-page any">
            {computer ? `Chai on ${computer}` : "Chai"}
          </h1>
          <Field
            label="Code"
            error={wrong}
            hint="On that computer, open Settings, then Password and look, and press New code."
          >
            <Input
              name="code"
              autoFocus
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="XXXX-XXXX"
              maxLength={50}
            />
          </Field>
          <Button main type="submit" busy={pending && "Opening"}>
            Open the door
          </Button>
          <p>
            <TextButton onClick={onPassword}>Use your password</TextButton>
          </p>
        </form>
      </section>
    </Quiet>
  );
}
