import "./lib/webviewPolyfills";
import React from "react";
import ReactDOM from "react-dom/client";
import "./appearance/fonts/misans.css";
import "./catalog.css";
import "./styles/tokens.css";
import "./ui/ui.css";
import { App } from "./App";
import "./appearance/appearance.css";
import "./styles/mobile-compact.css";
import "./appearance/daylight.css";
import "./appearance/wallpaper.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
