import type { Schema } from "../../api/client";
import { Switch } from "../../ui/Choice";
import { useLookup } from "../ai/CompanySearch";
import { PROVIDERS } from "../ai/programs";
import { Held } from "./AiParts";
import { Row } from "./Row";

/** Whether reading a job marked Fits looks its company up. */
export default function Companies({
  programs,
}: {
  programs?: Schema<"AIPrograms">;
}) {
  const { data, write, trouble } = useLookup();
  if (!data) return trouble || null;
  const allowed =
    !programs || PROVIDERS.some((id) => programs[id].permission?.current);
  return (
    <Held>
      <Row
        title={<span id="companies">Look up companies</span>}
        control={
          <Switch
            labelledBy="companies"
            on={data.on}
            busy={write.isPending}
            onChange={(on) => write.mutate({ action: on ? "on" : "off" })}
          />
        }
      >
        {allowed ? "When" : "Once you allow a harness and"} a job marked Fits
        stays open for 5 seconds, chai searches the web for its company, for up
        to 10 companies in 24 hours ({data.remaining} left). Your harness gets
        the company name, the city and the careers address. Other sites may see
        the search words.
      </Row>
    </Held>
  );
}
