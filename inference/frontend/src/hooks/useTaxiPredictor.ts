import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchHealth, predictTrip } from "../api/client";
import {
  NYC_BOUNDARY,
  RATE_CODE_OPTIONS,
  TIME_PRESETS,
  VENDOR_OPTIONS,
  pointInPolygon,
} from "../constants/nyc";
import type {
  ActivePoint,
  HealthResponse,
  LatLng,
  PredictResponse,
  PresetRoute,
} from "../types";

export function useTaxiPredictor() {
  const [pickup, setPickup] = useState<LatLng | null>(null);
  const [dropoff, setDropoff] = useState<LatLng | null>(null);
  const [activePoint, setActivePoint] = useState<ActivePoint>("pickup");
  const [vendorName, setVendorName] = useState<string>(VENDOR_OPTIONS[1]);
  const [rateCodeName, setRateCodeName] = useState<string>(
    RATE_CODE_OPTIONS[0],
  );
  const [timePresetId, setTimePresetId] = useState<string>("now");
  const [route, setRoute] = useState<LatLng[]>([]);
  const [prediction, setPrediction] = useState<PredictResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const selectedTimePreset = useMemo(
    () =>
      TIME_PRESETS.find((item) => item.id === timePresetId) ?? TIME_PRESETS[0],
    [timePresetId],
  );

  const canPredict = useMemo(
    () => Boolean(pickup && dropoff && vendorName && rateCodeName),
    [pickup, dropoff, vendorName, rateCodeName],
  );

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((data) => {
        setHealth(data);
        setHealthError(false);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setHealthError(true);
        }
      });
    return () => controller.abort();
  }, []);

  const runPredict = useCallback(
    async (
      nextPickup: LatLng,
      nextDropoff: LatLng,
      nextVendor: string,
      nextRateCode: string,
      nextPickupDatetime: string,
    ) => {
      setLoading(true);
      setError("");
      try {
        const result = await predictTrip({
          pickup_latitude: nextPickup[0],
          pickup_longitude: nextPickup[1],
          dropoff_latitude: nextDropoff[0],
          dropoff_longitude: nextDropoff[1],
          vendor_name: nextVendor,
          rate_code_name: nextRateCode,
          ...(nextPickupDatetime
            ? { pickup_datetime: nextPickupDatetime }
            : {}),
        });
        setPrediction(result);
        setRoute(
          result.route_geometry.map(([longitude, latitude]) => [
            latitude,
            longitude,
          ]),
        );
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Prediction failed.");
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  const handleMapClick = useCallback(
    (latlng: LatLng) => {
      if (!pointInPolygon(latlng, NYC_BOUNDARY)) {
        setError("Location must be inside New York City bounds.");
        return;
      }
      setError("");
      setRoute([]);
      setPrediction(null);
      if (activePoint === "pickup") {
        setPickup(latlng);
        setActivePoint("dropoff");
      } else {
        setDropoff(latlng);
      }
    },
    [activePoint],
  );

  const applyPreset = useCallback(
    (preset: PresetRoute) => {
      setPickup(preset.pickup);
      setDropoff(preset.dropoff);
      setRateCodeName(preset.rateCodeName);
      setActivePoint("dropoff");
      setError("");
      void runPredict(
        preset.pickup,
        preset.dropoff,
        vendorName,
        preset.rateCodeName,
        selectedTimePreset.value,
      );
    },
    [runPredict, vendorName, selectedTimePreset.value],
  );

  const swapLocations = useCallback(() => {
    setPickup(dropoff);
    setDropoff(pickup);
    setPrediction(null);
    setRoute([]);
    setError("");
  }, [pickup, dropoff]);

  const clearLocations = useCallback(() => {
    setPickup(null);
    setDropoff(null);
    setRoute([]);
    setPrediction(null);
    setError("");
    setActivePoint("pickup");
  }, []);

  const handlePredict = useCallback(() => {
    if (!pickup || !dropoff) return;
    void runPredict(
      pickup,
      dropoff,
      vendorName,
      rateCodeName,
      selectedTimePreset.value,
    );
  }, [
    pickup,
    dropoff,
    vendorName,
    rateCodeName,
    selectedTimePreset.value,
    runPredict,
  ]);

  return {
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
  };
}
