import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App.tsx";
import { WindowProvider } from "./components/windows";

// Dev only: add ?notch to the URL to fake the iPhone 13 Pro notch and home indicator.
if (import.meta.env.DEV && new URLSearchParams(location.search).has("notch")) {
  document.documentElement.classList.add("sim-notch");
}

// Service worker for Web Push (installed app on the iPhone).
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  });
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <WindowProvider>
      <App />
    </WindowProvider>
  </StrictMode>,
);
