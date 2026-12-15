import { useEffect, useState } from "react";
import { api, getToken, setToken } from "../lib/api";
import { useRoute } from "../lib/router";
import type { User } from "../lib/types";
import { AuthScreen } from "../features/auth/AuthScreen";
import { JobDrawer } from "../features/jobs/JobDrawer";
import { JobsPage } from "../features/jobs/JobsPage";
import { NewJobModal } from "../features/jobs/NewJobModal";
import { Overview } from "../features/overview/Overview";
import { SchedulesPage } from "../features/schedules/SchedulesPage";
import { RelayProvider } from "../state/RelayProvider";
import { Toasts } from "../ui/Toasts";
import { Shell } from "./Shell";

function Routes() {
  const [route, go] = useRoute();
  return (
    <Shell route={route} go={go}>
      {route === "overview" && <Overview />}
      {route === "jobs" && <JobsPage />}
      {route === "schedules" && <SchedulesPage />}
    </Shell>
  );
}

export default function App() {
  const [token, setTok] = useState<string | null>(getToken());
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(!!getToken());

  useEffect(() => {
    if (!token) { setChecking(false); return; }
    api.me().then(setUser).catch(() => { setToken(null); setTok(null); }).finally(() => setChecking(false));
  }, [token]);

  const logout = () => { setToken(null); setTok(null); setUser(null); };
  if (checking) return <div className="boot"><i /></div>;
  if (!token || !user) return <AuthScreen onAuth={(t, u) => { setTok(t); setUser(u); }} />;
  return (
    <RelayProvider token={token} user={user} logout={logout}>
      <Routes />
      <JobDrawer />
      <NewJobModal />
      <Toasts />
    </RelayProvider>
  );
}
