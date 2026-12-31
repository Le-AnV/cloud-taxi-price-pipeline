import axios from "axios";
import type { HealthResponse, PredictRequest, PredictResponse } from "../types";

export const BACKEND_BASE_URL =
  import.meta.env.VITE_BACKEND_BASE_URL ?? "http://localhost:8000/api/v1";

export async function fetchHealth(
  signal?: AbortSignal,
): Promise<HealthResponse> {
  const response = await axios.get<HealthResponse>(
    `${BACKEND_BASE_URL}/health`,
    {
      signal,
      timeout: 5000,
    },
  );
  return response.data;
}

export async function predictTrip(
  payload: PredictRequest,
): Promise<PredictResponse> {
  try {
    const response = await axios.post<PredictResponse>(
      `${BACKEND_BASE_URL}/predict`,
      payload,
      { timeout: 15000 },
    );
    return response.data;
  } catch (err: unknown) {
    if (axios.isAxiosError(err)) {
      const detail = err.response?.data?.detail;
      if (typeof detail === "string" && detail.trim()) {
        throw new Error(detail);
      }
      if (err.code === "ECONNABORTED") {
        throw new Error("Prediction request timed out. Please try again.");
      }
    }
    throw new Error("Unable to predict fare right now.");
  }
}
