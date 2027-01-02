import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS, untilRead } from "../../query/query";
import { Switch } from "../../ui/Choice";
import { useOffline } from "../../ui/Frame";
import { NotDone } from "../../ui/Trouble";
import { Row } from "./Row";

/** The switch that keeps this computer from falling asleep while it is plugged in. */
export function Awake() {
  const offline = useOffline();
  const { data, error } = useQuery({
    queryKey: ["awake"],
    queryFn: ({ signal }) => call(api.GET("/api/v1/awake", { signal })),
    staleTime: 0,
    refetchInterval: (query) =>
      query.state.data?.problem ? POLL_MS : untilRead(query),
  });
  const choose = useApiMutation({
    touches: ["awake"],
    mutationFn: (on: boolean) =>
      call(api.PATCH("/api/v1/awake", { body: { on } })),
  });
  const trouble =
    error instanceof ApiError
      ? error.message
      : error && "Could not check. Reload the page.";
  return (
    <>
      <div className="ch-rows">
        <Row
          title={<span id="awake">Keep this computer awake</span>}
          control={
            data &&
            !error && (
              <Switch
                labelledBy="awake"
                on={data.on}
                disabled={offline}
                busy={choose.isPending}
                onChange={(on) => choose.mutate(on)}
              />
            )
          }
        >
          <span role="status">
            {trouble ||
              data?.problem ||
              "It does not fall asleep while it is plugged in, so chai can check jobs and open on your phone. On battery it sleeps as before, and so does a closed laptop."}
          </span>
        </Row>
      </div>
      {choose.isError && (
        <NotDone
          error={choose.error}
          what="Nothing has changed."
          unsure="Reload the page to see how it is set."
        >
          {choose.error.message}
        </NotDone>
      )}
    </>
  );
}
