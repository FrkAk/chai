import type { ReactNode } from "react";
import { Main } from "../../shell/Main";
import { film, person, plot } from "../../ui/art";
import { cx } from "../../ui/cx";
import { useChoice, useStreetLight } from "../../ui/look";
import { Air, Reel } from "../../ui/Reel";
import "./first.css";

/**
 * The street before anything stands on it, as a picture: nothing on it can be
 * pressed, and nothing is loaded for it. The sheet of the page lies over it.
 */
export function Quiet({
  door,
  children,
}: {
  door?: boolean;
  children: ReactNode;
}) {
  const light = useStreetLight();
  const [who] = useChoice("you");
  return (
    <>
      <div className={`str quiet ${light}`} aria-hidden="true">
        <Air light={light} />
        <div className="row">
          <span className="lot">
            <Reel src={film("teahouse-open", light)} />
          </span>
          <span className="lot">
            <img src={plot(light)} alt="" />
          </span>
          <img className="you" src={person(who, light)} alt="" />
        </div>
        <Reel className="tram" src={film("tram-munich", light)} />
        <Reel className="tram back" src={film("tram-istanbul", light)} />
      </div>
      <Main className={cx("ch-main snow first", light, door && "door")}>
        {children}
      </Main>
    </>
  );
}
