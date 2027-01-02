import { Switch } from "../../ui/Choice";
import { useLookup } from "../ai/CompanySearch";
import { Held } from "./AiParts";
import { Row } from "./Row";

/** Whether opening a job marked Fits looks its company up. */
export default function Companies() {
  const { data, write, trouble } = useLookup();
  if (!data) return trouble || null;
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
        When you open a job marked Fits, chai searches the web for its company,
        for up to 10 companies in 24 hours ({data.remaining} left). Your harness
        gets the company name, the city and the careers address. Other sites may
        see the search words.
      </Row>
    </Held>
  );
}
