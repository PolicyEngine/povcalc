import React from "react";

/**
 * The code drawer: a Python snippet using povcalc.uk for any spec, and a
 * Stata .do file against the UK Data Service HBAI dataset for the official
 * HBAI presets only (others show the refusal the engine gives).
 */
export function UkCodeExport({
  open,
  onClose,
  codeTab,
  onCodeTab,
  python,
  stata,
  copied,
  onCopy,
}) {
  if (!open) return null;
  const current = codeTab === "stata" ? stata : python;
  return (
    <div
      className="drawer uk-code-drawer"
      role="dialog"
      aria-modal="false"
      aria-labelledby="uk-code-title"
    >
      <div className="drawer-header">
        <h3 id="uk-code-title" className="uk-h3">
          Reproduce this measure
        </h3>
        <button type="button" className="text-btn" onClick={onClose}>
          Close
        </button>
      </div>
      <div className="segment" role="tablist" aria-label="Language">
        {[
          ["python", "Python (povcalc.uk)"],
          ["stata", "Stata (HBAI, SN 5828)"],
        ].map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={codeTab === id}
            className={codeTab === id ? "active" : ""}
            onClick={() => onCodeTab(id)}
          >
            {label}
          </button>
        ))}
      </div>
      {current?.refusal ? (
        <p className="pov-progress-banner" role="status">
          {current.refusal}
        </p>
      ) : current?.text ? (
        <>
          <pre className="code-box" aria-label={`${codeTab} code`}>
            <code>{current.text}</code>
          </pre>
          <button type="button" className="btn-outline" onClick={() => onCopy(current.text)}>
            {copied ? "Copied" : "Copy code"}
          </button>
        </>
      ) : (
        <p className="uk-muted">Code export is not available in this build.</p>
      )}
      {codeTab === "stata" && !current?.refusal && current?.text && (
        <p className="pov-pumf-note">
          Runs on the HBAI dataset from the UK Data Service for researchers
          with their own licence; povcalc does not distribute it.
        </p>
      )}
    </div>
  );
}
