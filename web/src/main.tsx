import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App.tsx";

// Dev only: add ?notch to the URL to fake the iPhone 13 Pro notch and home indicator.
if (import.meta.env.DEV && new URLSearchParams(location.search).has("notch")) {
  document.documentElement.classList.add("sim-notch");
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
