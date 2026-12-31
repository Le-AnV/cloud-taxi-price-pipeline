import { useState, type ChangeEvent } from "react";
import {
  ArrowUpDown,
  Clock,
  Loader2,
  MapPin,
  Navigation,
  PanelLeftClose,
  PanelLeftOpen,
  RotateCcw,
  Route as RouteIcon,
  ShieldCheck,
} from "lucide-react";
import { FareRangeBar } from "./components/FareRangeBar";
import { TripMap } from "./components/TripMap";
import {
  PRESET_ROUTES,
  RATE_CODE_OPTIONS,
  TIME_PRESETS,
  VENDOR_OPTIONS,
  matchLocationLabel,
} from "./constants/nyc";
import { useTaxiPredictor } from "./hooks/useTaxiPredictor";

function TaxiBadgeMark() {
  return (
    <span className="medallion-mark" aria-hidden="true">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
        <rect x="3" y="10" width="18" height="8" rx="2.5" fill="#0B0F19" />
        <path d="M7 10L9 6H15L17 10H7Z" fill="#0B0F19" />
        <rect x="9.5" y="4" width="5" height="2" rx="1" fill="#0B0F19" />
        <circle cx="8" cy="18.5" r="2" fill="#F5B800" />
        <circle cx="16" cy="18.5" r="2" fill="#F5B800" />
      </svg>
    </span>
  );
}

export default function App() {
  const [panelOpen, setPanelOpen] = useState(true);
  const {
    pickup,
    dropoff,
    activePoint,
    setActivePoint,
    vendorName,
    setVendorName,
    rateCodeName,
    setRateCodeName,
    timePresetId,
    setTimePresetId,
    route,
    prediction,
    health,
    healthError,
    loading,
    error,
    canPredict,
    handleMapClick,
    applyPreset,
    swapLocations,
    clearLocations,
    handlePredict,
  } = useTaxiPredictor();

  const isLive = health?.model_source === "s3";
  const cqrReady = Boolean(health?.fare_quantiles_loaded);

  const statusContent = health ? (
    <>
      <ShieldCheck size={13} aria-hidden="true" />
      <span>
        Fare {health.model_version} · ETA {health.eta_model_version ?? "off"}
        {cqrReady ? " · 80% CQR" : ""} · {health.model_source.toUpperCase()}
      </span>
    </>
  ) : healthError ? (
    <span>API offline</span>
  ) : (
    <span>Connecting to model registry…</span>
  );

  const statusDotClass = `status-dot ${isLive ? "is-live" : healthError ? "is-offline" : "is-local"}`;

  return (
    <div className={`app-shell ${panelOpen ? "" : "is-panel-collapsed"}`}>
      <div className="map-layer">
        <TripMap
          pickup={pickup}
          dropoff={dropoff}
          route={route}
          onPick={handleMapClick}
          panelOpen={panelOpen}
        />
      </div>

      <button
        type="button"
        className={`panel-reopen-pill ${panelOpen ? "" : "is-visible"}`}
        onClick={() => setPanelOpen(true)}
        aria-label="Show estimator panel"
        aria-expanded={!panelOpen ? false : true}
        aria-hidden={panelOpen}
        tabIndex={panelOpen ? -1 : 0}
        title="Show estimator panel"
      >
        <TaxiBadgeMark />
        <span className="reopen-label tabular">
          {prediction
            ? `$${prediction.predicted_fare.toFixed(2)}${
                prediction.predicted_duration_minutes != null
                  ? ` · ${prediction.predicted_duration_minutes.toFixed(1)} min`
                  : ""
              }`
            : "Fare & ETA"}
        </span>
        <PanelLeftOpen size={16} aria-hidden="true" />
      </button>

      <aside
        className={`floating-panel ${panelOpen ? "" : "is-collapsed"}`}
        aria-label="Taxi fare estimator"
        aria-hidden={!panelOpen}
      >
        <div className="medallion-stripe" aria-hidden="true" />
        <div className="panel-inner">
          <header className="panel-header">
            <div className="brand">
              <TaxiBadgeMark />
              <div>
                <h1 className="brand-title">NYC Taxi</h1>
                <p className="brand-sub">Fare &amp; ETA Predictor</p>
              </div>
            </div>
            <div className="header-actions">
              {pickup || dropoff ? (
                <button
                  type="button"
                  className="icon-btn"
                  onClick={clearLocations}
                  title="Reset route"
                  aria-label="Reset route"
                >
                  <RotateCcw size={15} aria-hidden="true" />
                </button>
              ) : null}
              <button
                type="button"
                className="icon-btn"
                onClick={() => setPanelOpen(false)}
                title="Hide panel"
                aria-label="Hide estimator panel"
                aria-expanded={panelOpen}
              >
                <PanelLeftClose size={16} aria-hidden="true" />
              </button>
            </div>
          </header>

          <div className="endpoints">
            <button
              type="button"
              className={`point-btn ${activePoint === "pickup" ? "is-active" : ""}`}
              onClick={() => setActivePoint("pickup")}
            >
              <span className="point-dot is-pickup" aria-hidden="true" />
              <span className="point-meta">
                <span className="point-kicker">Pickup</span>
                <span
                  className={`point-value ${pickup ? "tabular" : "is-placeholder"}`}
                >
                  {pickup ? matchLocationLabel(pickup) : "Click map to set"}
                </span>
              </span>
              {activePoint === "pickup" ? (
                <MapPin size={14} className="pin-hint" aria-hidden="true" />
              ) : null}
            </button>

            <button
              type="button"
              className="swap-btn"
              onClick={swapLocations}
              disabled={!pickup && !dropoff}
              aria-label="Swap pickup and dropoff"
              title="Swap pickup and dropoff"
            >
              <ArrowUpDown size={14} aria-hidden="true" />
            </button>

            <button
              type="button"
              className={`point-btn ${activePoint === "dropoff" ? "is-active" : ""}`}
              onClick={() => setActivePoint("dropoff")}
            >
              <span className="point-dot is-dropoff" aria-hidden="true" />
              <span className="point-meta">
                <span className="point-kicker">Dropoff</span>
                <span
                  className={`point-value ${dropoff ? "tabular" : "is-placeholder"}`}
                >
                  {dropoff ? matchLocationLabel(dropoff) : "Click map to set"}
                </span>
              </span>
              {activePoint === "dropoff" ? (
                <MapPin size={14} className="pin-hint" aria-hidden="true" />
              ) : null}
            </button>
          </div>

          <div className="presets" aria-label="Popular NYC routes">
            {PRESET_ROUTES.map((preset) => {
              const selected =
                pickup?.[0] === preset.pickup[0] &&
                pickup?.[1] === preset.pickup[1] &&
                dropoff?.[0] === preset.dropoff[0] &&
                dropoff?.[1] === preset.dropoff[1];
              return (
                <button
                  key={preset.id}
                  type="button"
                  className={`preset-pill ${selected ? "is-selected" : ""}`}
                  onClick={() => applyPreset(preset)}
                >
                  {preset.shortLabel}
                </button>
              );
            })}
          </div>

          <div className="controls-grid">
            <label className="field">
              <span>Rate code</span>
              <select
                value={rateCodeName}
                onChange={(e: ChangeEvent<HTMLSelectElement>) =>
                  setRateCodeName(e.target.value)
                }
              >
                {RATE_CODE_OPTIONS.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Departure</span>
              <select
                value={timePresetId}
                onChange={(e: ChangeEvent<HTMLSelectElement>) =>
                  setTimePresetId(e.target.value)
                }
              >
                {TIME_PRESETS.map((opt) => (
                  <option key={opt.id} value={opt.id}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <label className="field">
            <span>Vendor</span>
            <select
              value={vendorName}
              onChange={(e: ChangeEvent<HTMLSelectElement>) =>
                setVendorName(e.target.value)
              }
            >
              {VENDOR_OPTIONS.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </label>

          <button
            type="button"
            className="cta-btn"
            disabled={!canPredict || loading}
            onClick={handlePredict}
          >
            {loading ? (
              <>
                <Loader2 size={16} className="spin" aria-hidden="true" />
                <span>Calculating route &amp; fare…</span>
              </>
            ) : (
              <>
                <Navigation size={16} aria-hidden="true" />
                <span>Estimate Fare &amp; ETA</span>
              </>
            )}
          </button>

          {error ? (
            <div className="alert-error" role="alert">
              {error}
            </div>
          ) : null}

          <section className="result-card" aria-live="polite">
            <div className="fare-row">
              <div>
                <div className="result-kicker">Estimated fare</div>
                <div className="fare-value tabular">
                  {prediction ? `$${prediction.predicted_fare.toFixed(2)}` : "—"}
                </div>
              </div>
              <div className="submetrics">
                <div className="mini-stat">
                  <Clock size={13} aria-hidden="true" />
                  <span className="tabular">
                    {prediction?.predicted_duration_minutes != null
                      ? `${prediction.predicted_duration_minutes.toFixed(1)} min`
                      : "—"}
                  </span>
                </div>
                <div className="mini-stat">
                  <RouteIcon size={13} aria-hidden="true" />
                  <span className="tabular">
                    {prediction
                      ? `${prediction.trip_distance_miles.toFixed(2)} mi`
                      : "—"}
                  </span>
                </div>
              </div>
            </div>

            {prediction ? (
              <FareRangeBar
                predictedFare={prediction.predicted_fare}
                fareLow={prediction.fare_low}
                fareHigh={prediction.fare_high}
                confidenceLevel={prediction.confidence_level}
              />
            ) : (
              <p className="empty-hint">
                Pick two points on the map or tap a popular NYC route to view
                fare, 80% CQR range, and ETA.
              </p>
            )}
          </section>

          <div className="status-inline" aria-live="polite">
            <span className={statusDotClass} aria-hidden="true" />
            <span className="status-text">{statusContent}</span>
          </div>
        </div>
      </aside>

      <div className="status-dock" aria-live="polite">
        <span className={statusDotClass} aria-hidden="true" />
        <span className="status-text">{statusContent}</span>
      </div>
    </div>
  );
}
