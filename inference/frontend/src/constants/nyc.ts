import type { LatLng, PresetRoute, TimePreset } from "../types";

export const NYC_BOUNDARY: LatLng[] = [
  [40.917577, -74.25909],
  [40.917577, -73.700272],
  [40.477399, -73.700272],
  [40.477399, -74.25909],
];

export const DEFAULT_CENTER: LatLng = [40.742, -73.982];

// Restrict map strictly to North America / NYC Tri-State region.
export const MAP_MAX_BOUNDS: [LatLng, LatLng] = [
  [39.8, -75.4],
  [41.6, -72.8],
];
export const MAP_DEFAULT_ZOOM = 12;
export const MAP_MIN_ZOOM = 10;
export const MAP_MAX_ZOOM = 17;

export const VENDOR_OPTIONS = [
  "Creative Mobile Technologies",
  "VeriFone Inc",
] as const;

export const RATE_CODE_OPTIONS = [
  "Standard Rate",
  "JFK",
  "Newark",
  "Negotiated Fare",
  "Group Ride",
] as const;

export const PRESET_ROUTES: PresetRoute[] = [
  {
    id: "midtown-soho",
    label: "Midtown to SoHo",
    shortLabel: "Midtown → SoHo",
    pickupLabel: "Times Square",
    dropoffLabel: "SoHo",
    pickup: [40.758, -73.9855],
    dropoff: [40.7233, -74.003],
    rateCodeName: "Standard Rate",
    tag: "Manhattan",
  },
  {
    id: "times-jfk",
    label: "Times Square to JFK Airport",
    shortLabel: "Times Sq → JFK",
    pickupLabel: "Times Square",
    dropoffLabel: "JFK Airport",
    pickup: [40.758, -73.9855],
    dropoff: [40.6413, -73.7781],
    rateCodeName: "JFK",
    tag: "Flat Rate",
  },
  {
    id: "central-wall",
    label: "Central Park to Wall Street",
    shortLabel: "Central Pk → Wall St",
    pickupLabel: "Columbus Circle",
    dropoffLabel: "Wall Street",
    pickup: [40.7681, -73.9819],
    dropoff: [40.7074, -74.0113],
    rateCodeName: "Standard Rate",
    tag: "Downtown",
  },
  {
    id: "brooklyn-lga",
    label: "Brooklyn Bridge to LaGuardia",
    shortLabel: "Bklyn Br. → LGA",
    pickupLabel: "Brooklyn Bridge",
    dropoffLabel: "LaGuardia (LGA)",
    pickup: [40.7061, -73.9969],
    dropoff: [40.7769, -73.874],
    rateCodeName: "Standard Rate",
    tag: "Airport",
  },
];

export const TIME_PRESETS: TimePreset[] = [
  {
    id: "now",
    label: "Now (NYC)",
    shortLabel: "Now",
    value: "",
  },
  {
    id: "rush",
    label: "Rush · 5:30 PM",
    shortLabel: "Rush Hour",
    value: "2016-03-07T17:30:00",
  },
  {
    id: "midday",
    label: "Midday · 1 PM",
    shortLabel: "Midday",
    value: "2016-03-07T13:00:00",
  },
  {
    id: "night",
    label: "Night · 2 AM",
    shortLabel: "Late Night",
    value: "2016-03-06T02:00:00",
  },
];

const LANDMARK_INDEX: { label: string; point: LatLng }[] = [
  { label: "Times Square", point: [40.758, -73.9855] },
  { label: "SoHo", point: [40.7233, -74.003] },
  { label: "JFK Airport", point: [40.6413, -73.7781] },
  { label: "Columbus Circle", point: [40.7681, -73.9819] },
  { label: "Wall Street", point: [40.7074, -74.0113] },
  { label: "Brooklyn Bridge", point: [40.7061, -73.9969] },
  { label: "LaGuardia (LGA)", point: [40.7769, -73.874] },
];

export function pointInPolygon(point: LatLng, polygon: LatLng[]): boolean {
  const [x, y] = point;
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, yi] = polygon[i];
    const [xj, yj] = polygon[j];
    const intersect =
      yi > y !== yj > y &&
      x < ((xj - xi) * (y - yi)) / (yj - yi + 0.0000001) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

export function formatCoord(point: LatLng): string {
  return `${point[0].toFixed(4)}, ${point[1].toFixed(4)}`;
}

export function matchLocationLabel(point: LatLng): string {
  for (const item of LANDMARK_INDEX) {
    if (
      Math.abs(item.point[0] - point[0]) < 0.0006 &&
      Math.abs(item.point[1] - point[1]) < 0.0006
    ) {
      return item.label;
    }
  }
  return formatCoord(point);
}
