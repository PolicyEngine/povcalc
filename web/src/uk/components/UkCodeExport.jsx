import React from "react";
import {
  Button,
  Callout,
  Card,
  EmptyState,
  IconBadge,
  IconBullets,
  IconButton,
  SubTabs,
  proseItems,
} from "../ui/index.js";

const LANGUAGES = [
  { id: "python", label: "Python", icon: "python", title: "Python (povcalc.uk)", caption: "povcalc.uk, for any measure", file: "povcalc_uk_measure.py", mime: "text/x-python" },
  { id: "stata", label: "Stata", icon: "stata", title: "Stata (HBAI, SN 5828)", caption: "HBAI, SN 5828, official HBAI presets only", file: "povcalc_uk_hbai.do", mime: "text/plain" },
];

// Saves the snippet as a local file. Runs only on click, in the browser.
function downloadText(text, filename, mime) {
  if (typeof document === "undefined" || typeof Blob === "undefined") return;
  const url = URL.createObjectURL(new Blob([text], { type: `${mime};charset=utf-8` }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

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
  const lang = LANGUAGES.find((l) => l.id === codeTab) || LANGUAGES[0];
  return (
    <Card
      className="drawer uk-code-drawer"
      role="dialog"
      aria-modal="false"
      aria-labelledby="uk-code-title"
    >
      <div className="uk-code-head">
        <IconBadge icon="codeExport" size="md" />
        <h3 id="uk-code-title" className="uk-h3 uk-code-title">
          Reproduce this measure
        </h3>
        <IconButton icon="close" label="Close" variant="ghost" onClick={onClose} />
      </div>

      <div className="uk-code-lang">
        <SubTabs
          ariaLabel="Language"
          size="sm"
          value={codeTab}
          onChange={onCodeTab}
          options={LANGUAGES.map(({ id, label, icon, title }) => ({ id, label, icon, title }))}
        />
        <span className="uk-code-caption">{lang.caption}</span>
      </div>

      {current?.refusal ? (
        <Callout
          tone="info"
          icon="info"
          role="status"
          title="No code for this measure in this language"
          items={proseItems(current.refusal, "info")}
        />
      ) : current?.text ? (
        <div className="uk-code-box-wrap">
          <div className="uk-code-actions">
            <Button
              size="sm"
              icon={copied ? "copied" : "copy"}
              onClick={() => onCopy(current.text)}
            >
              {copied ? "Copied" : "Copy code"}
            </Button>
            <IconButton
              icon="download"
              label={`Download ${lang.file}`}
              onClick={() => downloadText(current.text, lang.file, lang.mime)}
            />
          </div>
          <pre className="code-box uk-code-box" aria-label={`${codeTab} code`}>
            <code>{current.text}</code>
          </pre>
        </div>
      ) : (
        <EmptyState icon="codeExport" title="Code export: not available in this build" />
      )}

      {codeTab === "stata" && !current?.refusal && current?.text && (
        <IconBullets
          compact
          className="uk-code-notes"
          items={[
            { key: "data", icon: "dataSource", text: "Runs on the HBAI dataset from the UK Data Service" },
            { key: "licence", icon: "licence", text: "For researchers with their own licence" },
            { key: "withheld", icon: "withheld", text: "Not distributed by povcalc" },
          ]}
        />
      )}
    </Card>
  );
}
