import { useEffect, useState } from "react";

export type Route = "overview" | "jobs" | "schedules";
const ROUTES: Route[] = ["overview", "jobs", "schedules"];

function read(): Route {
  const h = location.hash.replace(/^#\/?/, "") as Route;
  return ROUTES.includes(h) ? h : "overview";
}

/** A 15-line hash router: enough for three pages, no dependency, works when served from any static host. */
export function useRoute(): [Route, (r: Route) => void] {
  const [route, setRoute] = useState<Route>(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [route, (r) => { location.hash = `/${r}`; }];
}
