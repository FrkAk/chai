import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call } from "../../api/client";
import { Main } from "../../shell/Main";
import { href, navigate } from "../../shell/router";
import { Trouble, Waiting } from "../../ui/Trouble";
import { refusal } from "../applications/words";
import { ClearDesk } from "./AllSent";
import { lastDesk } from "./last";
import { deskOf } from "./where";
import "./desk.css";

/**
 * The desk without a named application: the last one that was open here,
 * else the first to send or the most urgent open one, else a word about where to find jobs.
 */
export default function Desk() {
  const list = useQuery({
    queryKey: ["applications", "desk"],
    // The last desk changes without a request: ask again every time.
    gcTime: 0,
    queryFn: async ({ signal }) => {
      const last = lastDesk();
      const still =
        last &&
        (await call(
          api.GET("/api/v1/applications/{application_id}", {
            params: { path: { application_id: last } },
            signal,
          }),
        ).catch((error) => {
          if (error instanceof ApiError && error.status === 404) return null;
          throw error;
        }));
      if (still) return still.id;
      /** The first application of a list. */
      const first = async (query: {
        stage?: "ready";
        sort: "deadline" | "needs";
      }) =>
        (
          await call(
            api.GET("/api/v1/applications", {
              params: { query: { ...query, limit: 1 } },
              signal,
            }),
          )
        ).items[0];
      const app =
        (await first({ stage: "ready", sort: "deadline" })) ??
        (await first({ sort: "needs" }));
      return app && app.stage !== "closed" ? app.id : null;
    },
  });
  const id = list.data;
  useEffect(() => {
    if (id) navigate(deskOf(id), { replace: true });
  }, [id]);
  if (id === null)
    return (
      <Main className="ch-main desk">
        <ClearDesk>
          <h1 className="ch-sign-page">Your desk is empty</h1>
          <p>In Jobs, circle an ad you like. Its papers come here.</p>
          <div className="ch-acts">
            <a className="ch-btn main" href={href("jobs")}>
              Go to Jobs
            </a>
          </div>
        </ClearDesk>
      </Main>
    );
  return (
    <Main className="ch-main desk">
      <div className="ch-sheet window">
        <div className="in">
          {list.error ? (
            <Trouble
              page
              title="Chai could not open your desk"
              onRetry={() => void list.refetch()}
              trying={list.isFetching}
            >
              {refusal(list.error)}
            </Trouble>
          ) : (
            <Waiting>Opening the desk</Waiting>
          )}
        </div>
      </div>
    </Main>
  );
}
