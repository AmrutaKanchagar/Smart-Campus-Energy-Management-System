const FORECAST_URL = "/api/forecast/experimental";

export async function fetchExperimentalForecast(signal) {
  const response = await fetch(FORECAST_URL, { signal });
  let result;

  try {
    result = await response.json();
  } catch {
    throw new Error("The forecast API returned an invalid response.");
  }

  if (!response.ok || result?.status !== "ok") {
    throw new Error(
      result?.message || `Unable to load forecast (HTTP ${response.status}).`,
    );
  }

  return result;
}
