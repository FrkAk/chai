import { useState, type FormEvent } from "react";
import { onDevice } from "../../api/client";
import { useShell } from "../../shell/context";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { PickOne } from "../../ui/Choice";
import { useChoice } from "../../ui/look";
import { Over } from "../../ui/Over";
import { Password } from "../../ui/Password";
import { useSlip } from "../../ui/Slip";
import { NotDone } from "../../ui/Trouble";
import { Walkers } from "../../ui/Walkers";
import { Devices } from "./Devices";
import { useChangePassword, useTokens } from "./queries";
import { Row } from "./Row";

/** The shortest password that the server takes. */
const SHORTEST = 10;

/** A new password, typed twice. Then every browser and device signs in again. */
function ChangePassword({ onClose }: { onClose: () => void }) {
  const { say } = useSlip();
  const change = useChangePassword();
  const [typed, setTyped] = useState({ now: "", next: "", again: "" });
  const [sent, setSent] = useState(false);
  const wrong = {
    now: !typed.now && "This is missing.",
    next: typed.next.length < SHORTEST && "Too short.",
    again: typed.again !== typed.next && "This is not the same.",
  };
  const field = (name: keyof typeof typed, label: string, hint?: string) => (
    <Password
      label={label}
      hint={hint}
      error={sent && wrong[name]}
      autoComplete={name === "now" ? "current-password" : "new-password"}
      data-focus={name === "now" ? "" : undefined}
      value={typed[name]}
      onChange={({ target }) => setTyped({ ...typed, [name]: target.value })}
    />
  );
  /** Send it once everything is right. */
  function save(event: FormEvent) {
    event.preventDefault();
    setSent(true);
    if (change.isPending || Object.values(wrong).some(Boolean)) return;
    change.mutate(
      { current_password: typed.now, password: typed.next },
      {
        onSuccess: () => {
          say({ text: "Your password is changed. Sign in with the new one." });
          window.dispatchEvent(new Event("chai:unauthorized"));
        },
      },
    );
  }
  return (
    <Over title="Change password" size="slim" onClose={onClose}>
      <form className="stack" noValidate onSubmit={save}>
        {field("now", "Your password now")}
        {field(
          "next",
          "New password",
          `At least ${SHORTEST} letters or numbers.`,
        )}
        {field("again", "The new one again")}
        <p>You sign in again in every browser and on every device.</p>
        {change.isError && (
          <NotDone
            error={change.error}
            what="Your password is not changed."
            unsure="It may be changed already. Try the new one when you sign in next."
          >
            {change.error.message}
          </NotDone>
        )}
        <div className="foot">
          <TextButton onClick={onClose}>Cancel</TextButton>
          <Button main type="submit" busy={change.isPending && "Changing it"}>
            Change it
          </Button>
        </div>
      </form>
    </Over>
  );
}

/** The password, how chai looks in this browser, and signing out. */
export default function Look() {
  const { demo, signOut } = useShell();
  const keys = useTokens(!onDevice).data;
  const [look, setLook] = useChoice("look");
  const [street, setStreet] = useChoice("street");
  const [motion, setMotion] = useChoice("motion");
  const [password, setPassword] = useState(false);
  return (
    <>
      <div className="ch-rows">
        {!onDevice && (
          <Row
            wrap
            title="Password"
            control={
              <Button onClick={() => setPassword(true)}>Change it</Button>
            }
          >
            {keys?.some(({ state }) => state === "active") &&
              "The keys of your agents and scripts go on working"}
          </Row>
        )}
        <Row
          wrap
          title="Light or dark"
          control={
            <PickOne
              label="Light or dark"
              value={look}
              onChange={setLook}
              options={[
                { value: "computer", label: "Like my device" },
                { value: "light", label: "Light" },
                { value: "dark", label: "Dark" },
              ]}
            />
          }
        >
          Only in this browser
        </Row>
        <Row
          wrap
          title="The street"
          control={
            <PickOne
              label="Street light"
              value={street}
              onChange={setStreet}
              options={[
                { value: "clock", label: "By the clock" },
                { value: "dawn", label: "Dawn" },
                { value: "day", label: "Day" },
              ]}
            />
          }
        >
          Dawn in the morning and evening, day in between
        </Row>
        <Row wrap title="Who walks your street?" control={<Walkers />}>
          Only in this browser
        </Row>
        <Row
          wrap
          title="Moving pictures"
          control={
            <PickOne
              label="Moving pictures"
              value={motion}
              onChange={setMotion}
              options={[
                { value: "moving", label: "Moving" },
                { value: "still", label: "Still" },
              ]}
            />
          }
        >
          Snow, trams, flags and the cats. They stop while you type
        </Row>
        <Row
          wrap
          title="First steps"
          control={
            <a className="ch-btn" href={href("setup")}>
              Open it
            </a>
          }
        >
          Go through the set-up again
        </Row>
        <Row
          wrap
          title="Sign out"
          control={<Button onClick={signOut}>Sign out</Button>}
        >
          {onDevice
            ? "Only on this device"
            : "In every browser where you used your password"}
        </Row>
      </div>
      {!onDevice && !demo && <Devices />}
      {password && <ChangePassword onClose={() => setPassword(false)} />}
    </>
  );
}
