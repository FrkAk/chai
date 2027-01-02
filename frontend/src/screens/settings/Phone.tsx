import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { Button } from "../../ui/Button";
import { Switch } from "../../ui/Choice";
import { useOffline } from "../../ui/Frame";
import { NotDone } from "../../ui/Trouble";
import { Row } from "./Row";

/** How often the networks are read while chai is open for a phone. */
const LOOK_MS = 5000;

/** The switch and the networks this computer is in now, each network once. */
async function look({ signal }: { signal: AbortSignal }) {
  const status = await call(api.GET("/api/v1/phone", { signal }));
  const { networks } = status;
  const names = networks.map(({ network }) => network);
  return {
    ...status,
    networks: networks.filter(
      ({ network }, index) => names.indexOf(network) === index,
    ),
  };
}

/** Where chai is open for a phone now. */
export const usePhone = () =>
  useQuery({
    queryKey: ["phone"],
    queryFn: look,
    staleTime: 0,
    refetchInterval: ({ state }) => (state.data?.on ? LOOK_MS : false),
  });

/** What a person can know a network by. */
const nameOf = ({ interface: name, address }: Schema<"PhoneNetwork">) =>
  name ? `${name}, ${address}` : `This network, ${address}`;

/** Explains a connection that has no router to know it by. */
const VPN = "A direct connection, for example Tailscale or another VPN. ";

/** The line below the switch. */
function lineOf({ data, error }: ReturnType<typeof usePhone>) {
  if (error)
    return error instanceof ApiError
      ? error.message
      : "Could not check. Reload the page.";
  if (!data) return "Looking at the network";
  if (data.problem) return data.problem;
  const [network] = data.networks;
  if (data.on)
    return network
      ? "In another network chai stays closed until you open it there."
      : "This computer is in no private network now. Chai opens again when it is back in one you opened it in.";
  return network
    ? `${nameOf(network)}. ${network.interface ? VPN : ""}Turn it on only if you trust this network. Your phone needs no app.`
    : "This computer is in no private network. Connect it to your Wi-Fi first.";
}

/** The switch that opens chai for a phone, and each network where it is still closed. */
export function Phone({ onOpen }: { onOpen: () => void }) {
  const offline = useOffline();
  const phone = usePhone();
  const choose = useApiMutation({
    touches: ["phone"],
    mutationFn: (network: string | null) =>
      call(api.PATCH("/api/v1/phone", { body: { network } })),
    onSuccess: ({ networks }, chosen) => {
      if (networks.some(({ network, url }) => url && network === chosen))
        onOpen();
    },
  });
  const shown = phone.isError ? undefined : phone.data;
  const on = !!shown?.on;
  const networks = shown?.networks ?? [];
  return (
    <>
      <div className="ch-rows">
        <Row
          title={<span id="phone">Open chai on my phone</span>}
          control={
            (on || networks[0]) && (
              <Switch
                labelledBy="phone"
                on={on}
                disabled={offline}
                busy={choose.isPending}
                onChange={(on) =>
                  choose.mutate(on ? networks[0].network : null)
                }
              />
            )
          }
        >
          <span role="status">{lineOf(phone)}</span>
        </Row>
        {(on ? networks : [])
          .filter(({ url }) => !url)
          .map((one) => (
            <Row
              key={one.network}
              wrap
              title={nameOf(one)}
              control={
                !one.confirmed && (
                  <Button
                    disabled={offline}
                    busy={choose.isPending && "Opening it"}
                    onClick={() => choose.mutate(one.network)}
                  >
                    Open it here too
                  </Button>
                )
              }
            >
              {one.interface && VPN}
              {one.problem ??
                "Chai is closed here. Open it only if you trust this network."}
            </Row>
          ))}
      </div>
      {choose.isError && (
        <NotDone
          error={choose.error}
          what="Nothing has changed."
          unsure="Reload the page to see where chai is open."
        >
          {choose.error.message}
        </NotDone>
      )}
    </>
  );
}

/** The code as a picture for the camera, and what the phone shows before chai opens. */
export function Scan({
  url,
  code,
  picture,
}: {
  url: string;
  code: string;
  picture: string;
}) {
  const { hostname, port } = new URL(url);
  return (
    <div className="scan" role="status">
      <img src={picture} alt="QR code that signs your phone in" />
      <div className="stack">
        <p>
          Point the camera of your phone at it. Or open{" "}
          <strong className="any">{url}</strong> there and type{" "}
          <strong>{code}</strong>. It works once, for two minutes.
        </p>
        <p>
          <strong>Your phone shows a warning first.</strong> That is expected
          here, and the connection is still encrypted. Go on only if the warning
          names {hostname}.
        </p>
        <ul>
          <li>
            <strong>iPhone:</strong> Show Details, then visit this website, then
            Visit Website.
          </li>
          <li>
            <strong>Android:</strong> Advanced, then Proceed to {hostname}.
            Chrome asks again after about a week. You stay signed in.
          </li>
        </ul>
        <p>
          Then your phone appears in the list on this page. If it does not,
          close the page on the phone. Where you type the code, the phone also
          shows this computer’s name. None of this proves that this computer
          answered, so use it only in a network you trust.
        </p>
        <p>
          The phone does not open it? It must be in the same network, not in the
          Wi-Fi for guests, and the firewall of this computer must let port{" "}
          {port} in.
        </p>
      </div>
    </div>
  );
}
