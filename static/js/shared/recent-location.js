// Keep device readings out of durable preferences. A cache hit never renews the age.
const KEY = "islamic-times.recent-location.v1";
const REFRESH_AFTER = 5 * 60_000;
const MAX_AGE = 7 * 24 * 60 * 60_000;
let expiryTimer;

export function clearRecentLocation() {
  clearTimeout(expiryTimer);
  try { localStorage.removeItem(KEY); } catch { /* Storage is unavailable. */ }
}

function currentReading() {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const { lat, lon, timestamp } = JSON.parse(raw);
    const age = Date.now() - timestamp;
    if (Number.isFinite(timestamp) && age >= 0 && age < MAX_AGE &&
        Number.isFinite(lat) && Math.abs(lat) <= 90 && lat === Number(lat.toFixed(2)) &&
        Number.isFinite(lon) && Math.abs(lon) <= 180 && lon === Number(lon.toFixed(2))) {
      // Recheck the timestamp at expiry in case another tab has refreshed it.
      clearTimeout(expiryTimer);
      expiryTimer = setTimeout(currentReading, MAX_AGE - age);
      return { lat, lon, timestamp, needsRefresh: age >= REFRESH_AFTER };
    }
  } catch { /* Ignore invalid or inaccessible data. */ }
  clearRecentLocation();
  return null;
}

export function saveRecentLocation({ coords, timestamp }) {
  if (!navigator.permissions?.query || !Number.isFinite(timestamp)) return;
  const lat = Number(coords.latitude.toFixed(2));
  const lon = Number(coords.longitude.toFixed(2));
  // Rounding across a degree boundary could change the calendar subscription cell.
  if (Math.floor(lat) !== Math.floor(coords.latitude) || Math.floor(lon) !== Math.floor(coords.longitude)) {
    clearRecentLocation();
    return;
  }
  try {
    localStorage.setItem(KEY, JSON.stringify({ lat, lon, timestamp: Math.floor(timestamp) }));
    currentReading();
  } catch { /* A failed cache write must not interrupt a live lookup. */ }
}

export async function recentLocation() {
  try {
    if (!localStorage.getItem(KEY)) return null;
    const permission = await navigator.permissions.query({ name: "geolocation" });
    if (permission.state === "granted") return currentReading();
  } catch { /* Without a permission check, use the normal browser lookup. */ }
  clearRecentLocation();
  return null;
}

// A closed browser cannot run the expiry timer. Clean up on the next visit too.
currentReading();
