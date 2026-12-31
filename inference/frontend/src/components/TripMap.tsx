import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { LocateFixed, Minus, Plus } from "lucide-react";
import {
  MapContainer,
  Marker,
  Polygon,
  Polyline,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import {
  DEFAULT_CENTER,
  MAP_DEFAULT_ZOOM,
  MAP_MAX_BOUNDS,
  MAP_MAX_ZOOM,
  MAP_MIN_ZOOM,
  NYC_BOUNDARY,
} from "../constants/nyc";
import type { LatLng } from "../types";

const OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

function createPinIcon(fill: string, label: string) {
  return L.divIcon({
    className: "taxi-pin-icon",
    html: `<div style="display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:999px;background:${fill};border:3px solid #FFFFFF;box-shadow:0 6px 18px rgba(11,15,25,0.28);color:#0B0F19;font-size:11px;font-weight:800;font-family:'Plus Jakarta Sans',sans-serif;letter-spacing:0.02em;">${label}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
}

function formatScaleLabel(lat: number, zoom: number): string {
  // Ground resolution in meters/pixel for Web Mercator at given latitude & zoom.
  const metersPerPx =
    (156543.03392 * Math.cos((lat * Math.PI) / 180)) / Math.pow(2, zoom);
  const metersForBar = metersPerPx * 64;
  const miles = metersForBar / 1609.344;
  if (miles >= 1) {
    return `${miles.toFixed(miles >= 10 ? 0 : 1)} mi`;
  }
  const feet = metersForBar * 3.28084;
  return `${Math.round(feet / 100) * 100} ft`;
}

function BoundaryClickHandler({
  onPick,
}: {
  onPick: (latlng: LatLng) => void;
}) {
  useMapEvents({
    click(event: { latlng: { lat: number; lng: number } }) {
      onPick([event.latlng.lat, event.latlng.lng]);
    },
  });
  return null;
}

function MapViewportController({
  route,
  panelOpen,
}: {
  route: LatLng[];
  panelOpen: boolean;
}) {
  const map = useMap();

  useEffect(() => {
    const timer = window.setTimeout(() => {
      map.invalidateSize({ animate: false });
    }, 460);
    return () => window.clearTimeout(timer);
  }, [map, panelOpen]);

  useEffect(() => {
    if (route.length < 2) return;

    const isWide = typeof window !== "undefined" && window.innerWidth >= 901;
    const paddingTopLeft: [number, number] =
      panelOpen && isWide ? [456, 64] : [64, 64];
    const paddingBottomRight: [number, number] = isWide ? [88, 84] : [36, 48];

    const bounds = L.latLngBounds(route);
    map.fitBounds(bounds, {
      paddingTopLeft,
      paddingBottomRight,
      maxZoom: 15,
      animate: true,
      duration: 0.45,
    });
  }, [map, route, panelOpen]);

  return null;
}

function MapZoomControls() {
  const map = useMap();
  const controlRef = useRef<HTMLDivElement | null>(null);
  const [zoom, setZoom] = useState<number>(() => map.getZoom());
  const [centerLat, setCenterLat] = useState<number>(() => map.getCenter().lat);

  useEffect(() => {
    const el = controlRef.current;
    if (!el) return;
    L.DomEvent.disableClickPropagation(el);
    L.DomEvent.disableScrollPropagation(el);
  }, []);

  useMapEvents({
    zoom() {
      setZoom(map.getZoom());
    },
    zoomend() {
      setZoom(map.getZoom());
      setCenterLat(map.getCenter().lat);
    },
    moveend() {
      setCenterLat(map.getCenter().lat);
    },
  });

  const scaleLabel = formatScaleLabel(centerLat, zoom);

  return (
    <div
      ref={controlRef}
      className="map-zoom-dock"
      role="group"
      aria-label="Map zoom controls"
    >
      <button
        type="button"
        className="zoom-btn"
        onClick={() => map.zoomIn(0.5)}
        disabled={zoom >= MAP_MAX_ZOOM}
        aria-label="Zoom in"
        title="Zoom in"
      >
        <Plus size={16} aria-hidden="true" />
      </button>

      <div className="zoom-readout" aria-live="polite">
        <span className="zoom-level tabular">Z {zoom.toFixed(1)}</span>
        <span className="zoom-scale tabular">{scaleLabel}</span>
      </div>

      <button
        type="button"
        className="zoom-btn"
        onClick={() => map.zoomOut(0.5)}
        disabled={zoom <= MAP_MIN_ZOOM}
        aria-label="Zoom out"
        title="Zoom out"
      >
        <Minus size={16} aria-hidden="true" />
      </button>

      <button
        type="button"
        className="zoom-btn zoom-reset-btn"
        onClick={() =>
          map.flyTo(DEFAULT_CENTER, MAP_DEFAULT_ZOOM, { duration: 0.45 })
        }
        aria-label="Reset NYC map view"
        title="Reset NYC view"
      >
        <LocateFixed size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

type TripMapProps = {
  pickup: LatLng | null;
  dropoff: LatLng | null;
  route: LatLng[];
  onPick: (latlng: LatLng) => void;
  panelOpen?: boolean;
};

export function TripMap({
  pickup,
  dropoff,
  route,
  onPick,
  panelOpen = true,
}: TripMapProps) {
  const pickupIcon = useMemo(() => createPinIcon("#10B981", "P"), []);
  const dropoffIcon = useMemo(() => createPinIcon("#F5B800", "D"), []);

  return (
    <MapContainer
      center={DEFAULT_CENTER}
      zoom={MAP_DEFAULT_ZOOM}
      minZoom={MAP_MIN_ZOOM}
      maxZoom={MAP_MAX_ZOOM}
      maxBounds={MAP_MAX_BOUNDS}
      maxBoundsViscosity={1.0}
      worldCopyJump={false}
      zoomControl={false}
      scrollWheelZoom
      zoomSnap={0.25}
      zoomDelta={0.5}
      wheelPxPerZoomLevel={160}
      wheelDebounceTime={40}
      zoomAnimation
      fadeAnimation
      markerZoomAnimation
      inertia
      inertiaDeceleration={2600}
      easeLinearity={0.22}
      className="trip-map"
    >
      <TileLayer
        attribution={OSM_ATTRIBUTION}
        url={OSM_TILE_URL}
        noWrap
        bounds={MAP_MAX_BOUNDS}
        keepBuffer={4}
        className="map-tiles-clean"
      />
      <Polygon
        positions={NYC_BOUNDARY}
        pathOptions={{
          color: "#B45309",
          weight: 1.5,
          dashArray: "6 6",
          fillOpacity: 0.02,
          interactive: false,
        }}
      />
      {route.length >= 2 ? (
        <>
          <Polyline
            positions={route}
            pathOptions={{
              color: "#F5B800",
              weight: 9,
              opacity: 0.72,
              lineCap: "round",
              lineJoin: "round",
            }}
          />
          <Polyline
            positions={route}
            pathOptions={{
              color: "#0B0F19",
              weight: 4,
              opacity: 0.96,
              lineCap: "round",
              lineJoin: "round",
            }}
          />
        </>
      ) : null}
      {pickup ? <Marker position={pickup} icon={pickupIcon} /> : null}
      {dropoff ? <Marker position={dropoff} icon={dropoffIcon} /> : null}
      <BoundaryClickHandler onPick={onPick} />
      <MapViewportController route={route} panelOpen={panelOpen} />
      <MapZoomControls />
    </MapContainer>
  );
}
