import React from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/hedvig-letters-serif/400.css";
import "@fontsource-variable/geist";
import "./index.css";
import { App } from "./App";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
