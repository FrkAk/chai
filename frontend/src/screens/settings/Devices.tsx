import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, call } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { useWorkspaceInfo } from "../../query/workspace";
import { Button, TextButton } from "../../ui/Button";
import { PickOne } from "../../ui/Choice";
import { isHere } from "../../ui/computer";
import { ago, isoDay } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { NotDone, Trouble } from "../../ui/Trouble";
import { Awake } from "./Awake";
import { Phone, Scan, usePhone } from "./Phone";
import { Row } from "./Row";

/** How often the list is read while a code waits for its device. */
const WAIT_MS = 3000;

/** The day of a moment, in words: "today", "3 days ago". */
const day = (moment: string) => ago(isoDay(new Date(moment)));

/** Opening chai on a phone, the devices signed in with a code, and a code for one more. */
export function Devices() {
  const { say } = useSlip();
  const origin = useWorkspaceInfo().data?.origin;
  const code = useApiMutation({
    touches: [],
    mutationFn: () => call(api.POST("/api/v1/devices/code")),
  });
  const devices = useQuery({
    queryKey: ["devices", "list"],
    refetchInterval: code.data ? WAIT_MS : false,
    queryFn: async ({ signal }) =>
      (await call(api.GET("/api/v1/devices", { signal }))).items,
  });
  const signOut = useApiMutation({
    touches: ["devices"],
    mutationFn: ({ id: device_id }: { id: string; name: string }) =>
      call(
        api.DELETE("/api/v1/devices/{device_id}", {
          params: { path: { device_id } },
        }),
      ),
    onSuccess: (_, { name }) => say({ text: `Signed out: ${name}.` }),
  });

  // The code is gone once a device has used it, or after its two minutes.
  const { data: made, reset } = code;
  const newest = devices.data?.[0];
  const [before, setBefore] = useState<string[]>([]);
  const used = made && newest && !before.includes(newest.id);
  useEffect(() => {
    if (!made) return;
    if (used) {
      say({ text: `Signed in: ${newest.name}.` });
      return reset();
    }
    const timer = setTimeout(reset, made.expires_in * 1000);
    return () => clearTimeout(timer);
  }, [made, used, newest, reset, say]);

  /** Make a code, and remember who is signed in before it is used. */
  function newCode() {
    if (!devices.data) return;
    setBefore(devices.data.map(({ id }) => id));
    code.mutate();
  }
  const open = (usePhone().data?.networks ?? []).flatMap(
    ({ url, interface: name, address }) =>
      url ? { value: url, label: name ?? address } : [],
  );
  const [picked, setPicked] = useState<string>();
  const url = (open.find(({ value }) => value === picked) ?? open[0])?.value;
  const picture = url && made?.qr_codes[url];
  // An address of its own, which CHAI_PUBLIC_URL gives.
  const own = origin && !isHere(new URL(origin).hostname);
  return (
    <section className="stack" aria-labelledby="devices">
      <h2 className="ch-sign" id="devices">
        Other devices
      </h2>
      <Phone onOpen={newCode} />
      <Awake />
      {(own || url || newest) && (
        <p>
          Sign in your phone with a code. It cannot delete jobs, applications,
          papers or chats for good, or change your password, keys, backups or
          harnesses. It stays signed in until 90 days after its last use.
        </p>
      )}
      {devices.isError ? (
        <Trouble
          title="Could not load your devices"
          onRetry={() => void devices.refetch()}
          trying={devices.isFetching}
        >
          Chai did not answer. They stay signed in.
        </Trouble>
      ) : (
        !!devices.data?.length && (
          <div className="ch-rows" role="list" aria-label="Devices">
            {devices.data.map((device) => (
              <div key={device.id} role="listitem">
                <Row
                  title={device.name}
                  control={
                    <TextButton
                      aria-label={`Sign out: ${device.name}`}
                      onClick={() => signOut.mutate(device)}
                    >
                      Sign out
                    </TextButton>
                  }
                >
                  Signed in {day(device.created_at)}, used{" "}
                  {day(device.last_used_at)}
                </Row>
              </div>
            ))}
          </div>
        )
      )}
      {signOut.isError && (
        <NotDone
          error={signOut.error}
          what="It is still signed in."
          unsure="Look at the list before you try again."
        >
          {signOut.error.message}
        </NotDone>
      )}
      {code.isError && (
        <Trouble short="There is no new code.">{code.error.message}</Trouble>
      )}
      {made && open.length > 1 && (
        <PickOne
          label="Network of the phone"
          value={url}
          onChange={setPicked}
          options={open}
        />
      )}
      {picture && <Scan url={url} code={made.code} picture={picture} />}
      {made && own && (
        <div className="stack" role="status">
          <p>
            Open <strong className="any">{origin}</strong> on the other device
            and type this code. It works once, for two minutes.
          </p>
          <p className="ch-sign-page">{made.code}</p>
        </div>
      )}
      {devices.data && (own || url) && (
        <div className="ch-acts">
          <Button busy={code.isPending && "Making it"} onClick={newCode}>
            New code
          </Button>
        </div>
      )}
    </section>
  );
}
