import { onBackdropClick } from "./dialog.js";
import { clearRecentLocation } from "./recent-location.js";

const STORAGE_KEY = "islamic-times.preferences.v1";
const DEFAULTS = {
  theme: "traditional", clock: "24", showTimeline: true, locationPriority: "device",
  city: "", daily: null, calendar: null, observances: null, profiles: [],
};

function readSaved() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === null) return DEFAULTS;
    const data = JSON.parse(raw);
    if (data?.enabled === false) return null;
    return data?.version === 1 && data.values && typeof data.values === "object" ? data.values : null;
  } catch {
    return null;
  }
}

function normalize(values) {
  return {
    theme: ["traditional", "system", "light", "dark"].includes(values.theme) ? values.theme : DEFAULTS.theme,
    clock: values.clock === "12" ? "12" : "24",
    showTimeline: typeof values.showTimeline === "boolean" ? values.showTimeline : DEFAULTS.showTimeline,
    locationPriority: values.locationPriority === "city" ? "city" : DEFAULTS.locationPriority,
    city: typeof values.city === "string" || (values.city && typeof values.city === "object") ? values.city : "",
    daily: values.daily ?? null,
    calendar: values.calendar ?? null,
    observances: values.observances ?? null,
    profiles: Array.isArray(values.profiles) ? values.profiles : [],
  };
}

const saved = readSaved();
let enabled = saved !== null;
let preferences = normalize(saved ?? DEFAULTS);

export function getPreferences() {
  return preferences;
}

export function remembersPreferences() {
  return enabled;
}

function announceChange(keys) {
  document.documentElement.dataset.theme = preferences.theme;
  document.dispatchEvent(new CustomEvent("preferenceschange", { detail: { keys } }));
}

function writeSaved(values) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 1, values }));
}

export function updatePreferences(changes) {
  preferences = normalize({ ...preferences, ...changes });
  if (enabled) {
    const current = readSaved();
    try {
      if (current) writeSaved(normalize({ ...current, ...changes }));
      else enabled = false; // Another tab may already have withdrawn consent.
    } catch {
      enabled = false;
      clearRecentLocation();
      reportStorageError();
    }
  }
  announceChange(Object.keys(changes));
}

const dialog = document.getElementById("preferences");
const theme = document.getElementById("preference-theme");
const clock = document.getElementById("preference-clock");
const timeline = document.getElementById("preference-timeline");
const remember = document.getElementById("preferences-enabled");
const locationPriority = document.getElementById("preference-location-priority");
const status = document.getElementById("preference-status");
const clear = document.getElementById("clear-preferences");
let storageError = false;
let applySettings = () => true;

export function onSettingsApply(apply) {
  applySettings = apply;
}

function render() {
  theme.value = preferences.theme;
  clock.value = preferences.clock;
  if (timeline) timeline.checked = preferences.showTimeline;
  remember.checked = enabled;
  document.getElementById("location-priority-setting").hidden = !enabled;
  locationPriority.value = preferences.locationPriority;
  clear.hidden = !enabled;
}

function reportStorageError() {
  storageError = true;
  status.textContent = "Browser storage unavailable.";
}

function stopSaving(reset) {
  try {
    // Remember the opt-out without retaining any of the visitor's settings.
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 1, enabled: false }));
    clearRecentLocation();
  } catch {
    reportStorageError();
    render();
    return;
  }
  enabled = false;
  storageError = false;
  if (reset) preferences = normalize(DEFAULTS);
  status.textContent = "Saved settings cleared.";
  announceChange(reset ? Object.keys(DEFAULTS) : []);
  render();
}

// Discard the old unconditional theme setting when upgrading the site.
try { localStorage.removeItem("theme"); } catch { /* Storage is unavailable. */ }

document.getElementById("open-preferences").addEventListener("click", () => dialog.showModal());
onBackdropClick(dialog, async () => {
  if (!storageError && await applySettings() && !storageError && dialog.open) dialog.close();
});
document.addEventListener("preferenceschange", render);
theme.addEventListener("change", () => updatePreferences({ theme: theme.value }));
clock.addEventListener("change", () => updatePreferences({ clock: clock.value }));
timeline?.addEventListener("change", () => updatePreferences({ showTimeline: timeline.checked }));
locationPriority.addEventListener("change", () => updatePreferences({ locationPriority: locationPriority.value }));
remember.addEventListener("change", () => {
  if (!remember.checked) {
    stopSaving(false);
    return;
  }
  try {
    writeSaved(preferences);
    enabled = true;
    storageError = false;
    status.textContent = "";
  } catch {
    reportStorageError();
  }
  announceChange([]);
});
clear.addEventListener("click", () => stopSaving(true));

window.addEventListener("storage", (event) => {
  if (event.key !== STORAGE_KEY && event.key !== null) return;
  const latest = readSaved();
  enabled = latest !== null;
  const previous = preferences;
  preferences = normalize(latest ?? DEFAULTS);
  storageError = false;
  status.textContent = "";
  const changed = Object.keys(DEFAULTS).filter((key) => JSON.stringify(previous[key]) !== JSON.stringify(preferences[key]));
  announceChange(changed);
});

announceChange([]);
