import React from "react";

const pct = (v) => `${v.toFixed(1)}%`;

function Sources({ ids, sources }) {
  const cited = [...new Set(ids)].filter((id) => sources[id]);
  if (!cited.length) return null;
  return (
    <div className="trend-notes-sources">
      <strong>Sources</strong>
      <ul>
        {cited.map((id) => (
          <li key={id}>
            <a href={sources[id].url} target="_blank" rel="noopener noreferrer">
              {sources[id].title}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * The note under the trend chart: ``leads``, which stay in view, why a line
 * starts late or misses a year, what each lettered gap marks, and, one tap
 * away, the full notes.
 */
export function TrendNotes({
  leads = [],
  startNote = null,
  missingNote = null,
  breaks,
  cautions,
  measureNote = null,
  provenance = null,
  sources,
  open,
  onToggle,
}) {
  const hasMore = breaks.length > 0 || cautions.length > 0 || measureNote || provenance;
  if (!leads.length && !startNote && !missingNote && !hasMore) return null;
  return (
    <div className="trend-notes">
      {leads.map((lead) => <p key={lead}>{lead}</p>)}
      {startNote && <p>{startNote}</p>}
      {missingNote && <p>{missingNote}</p>}
      {breaks.length > 0 && (
        <>
          <p>
            Each gap marks a change in the survey or the method. Don&apos;t compare rates
            across it.
          </p>
          <ul className="trend-notes-key">
            {breaks.map((b) => (
              <li key={b.letter}>
                <span className="trend-notes-letter">{b.letter}</span>
                <span>
                  <strong>{b.from}–{b.to}</strong> {b.label}
                  {b.only && ` (${b.only} only)`}
                  {b.effect && (
                    <span className="trend-notes-effect">
                      Census&apos;s {b.effect.year} {b.effect.measure.toUpperCase()} rate:{" "}
                      {pct(b.effect.old_pct)} the old way, {pct(b.effect.new_pct)} the new way
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {hasMore && (
        <button
          type="button"
          className="text-btn trend-notes-toggle"
          aria-expanded={open}
          onClick={onToggle}
        >
          {open ? "Hide notes on these years −" : "All notes on these years +"}
        </button>
      )}
      {hasMore && open && (
        <div className="trend-notes-full">
          {breaks.map((b) => (
            <p key={b.letter}>
              <strong>{b.letter}. {b.from}–{b.to}: {b.label}.</strong>{" "}
              {b.notes.join(" ")}
            </p>
          ))}
          {cautions.map((c) => (
            <p key={c.id}>
              <strong>{c.when}{c.label ? `: ${c.label}` : ""}.</strong>{" "}
              {c.note}
            </p>
          ))}
          {measureNote && (
            <p>
              <strong>{measureNote.label}.</strong> {measureNote.note}
            </p>
          )}
          {provenance && <p>{provenance}</p>}
          <Sources
            ids={[...breaks, ...cautions].flatMap((entry) => entry.sources ?? [])}
            sources={sources}
          />
        </div>
      )}
    </div>
  );
}
