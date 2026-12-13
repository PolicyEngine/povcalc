import React, { Suspense, lazy } from "react";
import App from "./App.jsx";
import { countryFromSearch } from "./lib/country.js";

// The UK workbench is a separate chunk: the US page never downloads its
// code or data. Without ?country=uk the page renders App exactly as
// main.jsx did before.
const UkEntry = lazy(() => import("./uk/index.jsx"));

function currentSearch() {
  return typeof window === "undefined" ? "" : window.location?.search || "";
}

function UkLoading() {
  return (
    <div className="pov-shell">
      <div className="pov-loading-screen" role="status" aria-live="polite">
        <div className="pov-spinner lg" />
        <div>Loading the UK poverty workbench…</div>
      </div>
    </div>
  );
}

export default function Root() {
  if (countryFromSearch(currentSearch()) === "uk") {
    return (
      <Suspense fallback={<UkLoading />}>
        <UkEntry />
      </Suspense>
    );
  }
  return <App />;
}
