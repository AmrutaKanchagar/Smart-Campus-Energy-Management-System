const DASHBOARD_URL = "/api/dashboard/overview";

export async function fetchDashboardOverview(signal) {
  const response = await fetch(DASHBOARD_URL, { signal });
  let result;

  try {
    result = await response.json();
  } catch {
    throw new Error("The dashboard API returned an invalid response.");
  }

  if (!response.ok || result?.status !== "ok") {
    throw new Error(
      result?.message || `Unable to load dashboard data (HTTP ${response.status}).`,
    );
  }

  return result;
}
