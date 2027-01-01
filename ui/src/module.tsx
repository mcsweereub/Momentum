// The whole app as one component: main.tsx renders it, in the desktop window and in the hub's frame.
import "@fontsource-variable/inter";
import "./styles.css";
import { useMemo } from "react";
import { App } from "./App";
import { ApiContext, createApi } from "./api";

export interface HubModuleProps {
  /** Base URL of this app's backend, e.g. http://127.0.0.1:51234 ("" = same origin). */
  apiBase: string;
  /** Session token the backend was started with (sent as X-Hub-Token). */
  token?: string;
  /** "light" | "dark"; follows the OS when omitted. */
  theme?: "light" | "dark";
  /** Lets the hub open another app's view, e.g. navigate("finigan", "/overview"). */
  navigate?: (appId: string, path: string) => void;
  /** View to open first, e.g. "progress" (unknown names are ignored). */
  initialView?: string;
}

export function MomentumModule({ apiBase, token, theme, navigate, initialView }: HubModuleProps) {
  const api = useMemo(() => createApi(apiBase, token), [apiBase, token]);
  return (
    <ApiContext.Provider value={api}>
      {/* All styles are scoped under .mom. */}
      <div className="mom" data-theme={theme}>
        <App navigate={navigate} initialView={initialView} />
      </div>
    </ApiContext.Provider>
  );
}
