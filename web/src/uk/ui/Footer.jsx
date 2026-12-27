import React from "react";

// The five links of the PolicyEngine UK site footer, as on the Autumn
// Budget dashboard's SiteFooter.
export const FOOTER_LINKS = Object.freeze([
  { label: "About us", href: "https://policyengine.org/uk/team" },
  { label: "Donate", href: "https://policyengine.org/uk/donate" },
  { label: "Developer tools", href: "https://policyengine.org/uk/dev-tools" },
  { label: "Privacy policy", href: "https://policyengine.org/uk/privacy" },
  { label: "Terms and conditions", href: "https://policyengine.org/uk/terms" },
]);

/**
 * Compact one-row site footer for the UK view (the US view keeps the
 * ui-kit footer). The white wordmark is a CSS background in uk.css, so no
 * SVG is imported in JS.
 */
export function UkFooter() {
  return (
    <footer className="uk-footer">
      <div className="uk-footer-inner">
        <a className="uk-footer-logo" href="https://policyengine.org/uk" aria-label="PolicyEngine UK home">
          <span className="uk-footer-logo-img" aria-hidden="true" />
        </a>
        <nav className="uk-footer-links" aria-label="PolicyEngine site footer">
          {FOOTER_LINKS.map((l) => (
            <a key={l.label} href={l.href}>
              {l.label}
            </a>
          ))}
        </nav>
        <p className="uk-footer-copy">© {new Date().getFullYear()} PolicyEngine</p>
      </div>
    </footer>
  );
}
