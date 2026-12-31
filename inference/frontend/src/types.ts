export type LatLng = [number, number];

export type ActivePoint = "pickup" | "dropoff";

export type ModelSource = "s3" | "local" | "none";

export type HealthResponse = {
  status: "ok";
  model_version: string;
  model_source: ModelSource;
  eta_model_version?: string;
  eta_model_source?: ModelSource;
  fare_quantiles_loaded?: boolean;
};

export type PredictRequest = {
  pickup_latitude: number;
  pickup_longitude: number;
  dropoff_latitude: number;
  dropoff_longitude: number;
  vendor_name: string;
  rate_code_name: string;
  pickup_datetime?: string;
};

export type PredictResponse = {
  predicted_fare: number;
  fare_low?: number | null;
  fare_high?: number | null;
  confidence_level?: number | null;
  predicted_duration_minutes?: number | null;
  trip_distance_miles: number;
  currency?: string;
  route_geometry: [number, number][];
};

export type PresetRoute = {
  id: string;
  label: string;
  shortLabel: string;
  pickupLabel: string;
  dropoffLabel: string;
  pickup: LatLng;
  dropoff: LatLng;
  rateCodeName: string;
  tag: string;
};

export type TimePreset = {
  id: string;
  label: string;
  shortLabel: string;
  value: string;
};
