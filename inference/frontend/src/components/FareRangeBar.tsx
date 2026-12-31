type FareRangeBarProps = {
  predictedFare: number;
  fareLow?: number | null;
  fareHigh?: number | null;
  confidenceLevel?: number | null;
  className?: string;
};

export function FareRangeBar({
  predictedFare,
  fareLow,
  fareHigh,
  confidenceLevel,
  className = "",
}: FareRangeBarProps) {
  if (fareLow == null || fareHigh == null) {
    return (
      <div className={`cqr-block cqr-empty ${className}`}>
        <span className="cqr-label">Point estimate only</span>
        <span className="cqr-note">CQR quantiles unavailable</span>
      </div>
    );
  }

  const pctLabel = Math.round((confidenceLevel ?? 0.8) * 100);
  const spread = fareHigh - fareLow;

  if (spread <= 0.01) {
    return (
      <div className={`cqr-block ${className}`}>
        <div className="cqr-header">
          <span className="cqr-label">{pctLabel}% CQR interval</span>
          <span className="cqr-flat-badge">
            Flat-rate locked · ${fareLow.toFixed(2)}
          </span>
        </div>
        <div className="cqr-track" aria-hidden="true">
          <div className="cqr-fill" style={{ left: "20%", width: "60%" }} />
          <div className="cqr-marker" style={{ left: "50%" }} />
        </div>
      </div>
    );
  }

  const pad = Math.max(spread * 0.25, 0.75);
  const minVal = Math.max(0, Math.min(fareLow, predictedFare) - pad);
  const maxVal = Math.max(fareHigh, predictedFare) + pad;
  const domain = Math.max(maxVal - minVal, 1);

  const lowPct = ((fareLow - minVal) / domain) * 100;
  const highPct = ((fareHigh - minVal) / domain) * 100;
  const midPct = Math.min(
    98,
    Math.max(2, ((predictedFare - minVal) / domain) * 100),
  );

  return (
    <div className={`cqr-block ${className}`}>
      <div className="cqr-header">
        <span className="cqr-label">{pctLabel}% CQR range</span>
        <span className="cqr-range-value tabular">
          ${fareLow.toFixed(2)} – ${fareHigh.toFixed(2)}
        </span>
      </div>
      <div
        className="cqr-track"
        role="img"
        aria-label={`Predicted fare $${predictedFare.toFixed(2)} within ${pctLabel}% interval $${fareLow.toFixed(2)} to $${fareHigh.toFixed(2)}`}
      >
        <div
          className="cqr-fill"
          style={{
            left: `${lowPct}%`,
            width: `${Math.max(highPct - lowPct, 4)}%`,
          }}
        />
        <div className="cqr-marker" style={{ left: `${midPct}%` }} />
      </div>
      <div className="cqr-ticks tabular">
        <span>p10 ${fareLow.toFixed(2)}</span>
        <span>p90 ${fareHigh.toFixed(2)}</span>
      </div>
    </div>
  );
}
