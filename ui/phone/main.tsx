import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../src/styles.css"; // the same colour tokens and controls as the desktop app
import "./phone.css";
import { PhoneApp } from "./PhoneApp";

// The QR code opens <address>/#key=...; the fragment is never sent to a server. Read once, then removed.
const linked = new URLSearchParams(window.location.hash.slice(1)).get("key");
if (linked && /^[A-Za-z0-9_-]{16,128}$/.test(linked)) localStorage.setItem("momentum.phone.key", linked);
if (window.location.hash) history.replaceState(null, "", window.location.pathname);

// Lets the app open while the laptop is unreachable. Browsers only allow this over HTTPS.
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => undefined);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <div className="mom mom-phone">
      <PhoneApp />
    </div>
  </StrictMode>,
);
