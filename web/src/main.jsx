import React from "react";
import { createRoot } from "react-dom/client";
import "@policyengine/ui-kit/styles.css";
import Root from "./Root.jsx";
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
);
