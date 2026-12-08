import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { AppProvider } from "./store";
import { DEMO_MODE, installDemoTransport } from "./demo";
import "./index.css";

// In the static public-demo build the API transport is the precomputed
// fixture reader; no origin server, credential or model endpoint is involved.
if (DEMO_MODE) {
  installDemoTransport();
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppProvider>
      <App />
    </AppProvider>
  </React.StrictMode>,
);
