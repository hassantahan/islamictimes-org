import { defaultLocation, rememberCity, setupLocation } from "./shared/location.js";
import { getPreferences, updatePreferences } from "./shared/preferences.js";
import { formatTime } from "./shared/timetable.js";


"use strict";

const data = JSON.parse(document.getElementById("forecast-data").textContent);
const year = 2027;
const dayMs = 86400000;
const monthName = new Intl.DateTimeFormat("en-CA", { month: "long", timeZone: "UTC" });
const shortDate = new Intl.DateTimeFormat("en-CA", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
const longDate = new Intl.DateTimeFormat("en-CA", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" });
const today = new Date();
const initialDay = today.getFullYear() === year
  ? new Date(Date.UTC(year, today.getMonth(), today.getDate()))
  : new Date(Date.UTC(year, 0, 1));
const shortHijri = ["Muḥ.", "Ṣaf.", "Rab. I", "Rab. II", "Jum. I", "Jum. II",
  "Rajab", "Shaʿ.", "Ram.", "Shaww.", "Dhū Q.", "Dhū Ḥ."];

const rules = {
  sistani: {
    label: "Sīstānī", summary: "The forecast uses local evening naked-eye visibility as a proxy for his shared-horizon rule.",
    source: "https://www.sistani.org/english/book/48/2297/",
  },
  khamenei: {
    label: "Khāmeneʾī", summary: "The forecast uses local naked-eye and direct optical-aid classes. Daytime sightings and stronger instruments are outside this evening model.",
    source: "https://www.youtube.com/watch?v=N0c8aRu1cPw&t=1440s",
  },
  fadlallah: {
    label: "Faḍlallāh", summary: "The forecast uses calculated naked-eye or aided visibility in a region with an overlapping night. The grid spacing is 1°. The overlap uses sunset and the library’s Jaʿfarī dawn, including its local dawn estimate when needed.",
    source: "https://www.bayynat.org.lb/article/news/57327/tuesday-is-the-first-day-of-jumada-ll-1448-ah/en",
  },
};

const byId = id => document.getElementById(id);
const utc = (m, d) => new Date(Date.UTC(year, m, d));
const iso = date => date.toISOString().slice(0, 10);
const fromIso = value => new Date(value + "T00:00:00Z");
const shift = (date, days) => new Date(date.getTime() + days * dayMs);
const distance = (from, to) => Math.round((to.getTime() - from.getTime()) / dayMs);
const firstOfYear = utc(0, 1);
const nextYear = utc(12, 1);
const gregorianMonths = Array.from({ length: 12 }, (_, i) => ({
  startDate: utc(i, 1), nextDate: utc(i + 1, 1), monthName: monthName.format(utc(i, 1)), year,
}));

function el(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function href(text, target) {
  const anchor = el("a", "", text);
  anchor.href = target;
  anchor.target = "_blank";
  anchor.rel = "noopener";
  return anchor;
}

function icon() {
  const warning = el("span", "uncertainty", "⚠\uFE0E");
  warning.title = "An earlier date is possible";
  warning.setAttribute("aria-hidden", "true");
  return warning;
}

const scholars = ["sistani", "khamenei", "fadlallah"];
const savedView = getPreferences().observances;
const state = {
  scholar: scholars.includes(savedView?.scholar) ? savedView.scholar : "sistani",
  basis: savedView?.basis === "hijri" ? "hijri" : "gregorian",
  view: savedView?.view === "year" ? "year" : "month",
  anchor: initialDay, place: defaultLocation,
};

function rememberView() {
  const { scholar, basis, view } = state;
  updatePreferences({ observances: { scholar, basis, view } });
}

const modelNames = ["Odeh", "Yallop", "Shaukat"];
const gridIndex = (lat, lon) => Math.min(179, Math.floor(lat + 90)) * 360 + (Math.floor(lon + 180) % 360);
const ranges = {};
const occurrences = {};

let locationForecast;
let calendarRequest = 0;
let liveCell = gridIndex(defaultLocation.lat, defaultLocation.lon);
let liveEtag = null;

function loadRegion(snapshot) {
  locationForecast = snapshot;
  for (const [scholar, entries] of Object.entries(locationForecast.forecasts)) {
    ranges[scholar] = entries.flatMap((row, index) => {
      if (!row.start) return [];
      const startDate = fromIso(row.start);
      const next = entries[index + 1]?.start;
      if (index === entries.length - 1) return [];
      return [{
        ...row, startDate,
        monthName: data.hijriMonths[row.month - 1],
        nextDate: next ? fromIso(next) : shift(startDate, 29),
        lastDayKnown: Boolean(next),
      }];
    });
    occurrences[scholar] = snapshot.occurrences[scholar].map(event => ({
      ...event, start: fromIso(event.start), last: fromIso(event.last), nominal: fromIso(event.nominal),
    }));
  }
}

async function refreshRegion(place = state.place) {
  const request = ++calendarRequest;
  const cell = gridIndex(place.lat, place.lon);
  const headers = place === state.place && liveCell === cell && liveEtag ? { "If-None-Match": liveEtag } : {};
  try {
    const response = await fetch("/api/islamic-calendar/" + year + "/" + cell, { headers });
    if (response.status === 304) return true;
    if (!response.ok) return false;
    const snapshot = await response.json();
    if (request !== calendarRequest) return false;
    const previous = visibleMonth();
    if (place !== state.place) highlight = null;
    state.place = place;
    liveCell = cell;
    liveEtag = response.headers.get("ETag");
    loadRegion(snapshot);
    preserveHijriMonth(previous);
    render();
    return true;
  } catch {
    return false;
  }
}

function subscriptionUrl() {
  const cell = gridIndex(state.place.lat, state.place.lon);
  return new URL("/calendar/" + year + "/" + state.scholar + "/" + cell + ".ics", location.href);
}

function hijriOn(date) {
  const row = ranges[state.scholar].find(entry => date >= entry.startDate && entry.nextDate && date < entry.nextDate);
  return row && { ...row, day: distance(row.startDate, date) + 1 };
}

function availableMonths() {
  if (state.basis === "gregorian") return gregorianMonths;
  return ranges[state.scholar].filter(month => {
    const length = distance(month.startDate, month.nextDate);
    return month.lastDayKnown && (length === 29 || length === 30) &&
      month.nextDate > firstOfYear && month.startDate < nextYear;
  });
}

function visibleMonth(months = availableMonths()) {
  return months.find(month => state.anchor < month.nextDate) ?? months.at(-1);
}

function preserveHijriMonth(previous) {
  if (state.basis !== "hijri" || !previous) return;
  const month = availableMonths().find(month => month.month === previous.month && month.year === previous.year);
  if (month && (state.anchor < month.startDate || state.anchor >= month.nextDate)) {
    state.anchor = month.startDate;
  }
}

function monthEvents({ startDate, nextDate }) {
  return occurrences[state.scholar].filter(event => event.last >= startDate && event.start < nextDate);
}

function dateText(date, label = shortDate.format(date)) {
  const time = el("time", "", label);
  time.setAttribute("datetime", iso(date));
  return time;
}


const note = byId("date-note");
const notableMenu = byId("notable-menu");
const monthPicker = byId("month-picker");
const menuList = [notableMenu, monthPicker];
const shortMonthName = new Intl.DateTimeFormat("en-CA", { month: "short", timeZone: "UTC" });
const shortWeekday = new Intl.DateTimeFormat("en-CA", { weekday: "short", timeZone: "UTC" });
const dateWithoutWeekday = new Intl.DateTimeFormat("en-CA", { month: "short", day: "numeric", timeZone: "UTC" });
const civilDateRange = new Intl.DateTimeFormat("en-CA", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const narrowLayout = window.matchMedia("(max-width: 600px)");
let noteAnchor = null;
let highlight = null;

function closeNote(restoreFocus = false) {
  if (note.hidden) return;
  const anchor = noteAnchor;
  note.hidden = true;
  anchor?.setAttribute("aria-expanded", "false");
  noteAnchor = null;
  if (restoreFocus && anchor?.isConnected) anchor.focus();
}

function positionNote() {
  if (!noteAnchor?.isConnected) {
    closeNote();
    return;
  }
  if (narrowLayout.matches) {
    note.style.removeProperty("left");
    note.style.removeProperty("top");
    return;
  }
  const margin = 12;
  const anchor = noteAnchor.getBoundingClientRect();
  if (anchor.bottom < 0 || anchor.top > window.innerHeight) {
    closeNote();
    return;
  }
  const box = note.getBoundingClientRect();
  const left = Math.max(margin, Math.min(anchor.left, window.innerWidth - box.width - margin));
  const below = anchor.bottom + 8;
  const above = anchor.top - box.height - 8;
  const top = below + box.height <= window.innerHeight - margin || above < margin ? below : above;
  note.style.left = left + "px";
  note.style.top = Math.max(margin, Math.min(top, window.innerHeight - box.height - margin)) + "px";
}

function openNote(anchor, title, subtitle, content, mode) {
  if (noteAnchor === anchor) {
    closeNote(true);
    return;
  }
  closeNote();
  menuList.forEach(menu => { menu.open = false; });
  note.classList.toggle("forecast-note", mode === "forecast");
  note.classList.toggle("prayer-note", mode === "prayer");
  byId("note-title").textContent = title;
  const subtitleNode = byId("note-subtitle");
  subtitleNode.textContent = subtitle;
  subtitleNode.hidden = !subtitle;
  byId("note-content").replaceChildren(content);
  noteAnchor = anchor;
  note.hidden = false;
  noteAnchor.setAttribute("aria-expanded", "true");
  positionNote();
  if (!note.hidden) note.focus({ preventScroll: true });
}

function noteButton(text, className, label, handler) {
  const button = el("button", className, text);
  button.type = "button";
  button.setAttribute("aria-controls", "date-note");
  button.setAttribute("aria-expanded", "false");
  if (label) button.setAttribute("aria-label", label);
  button.addEventListener("click", () => handler(button));
  return button;
}

function openEvent(anchor, event) {
  const content = document.createDocumentFragment();
  if (event.note) content.append(el("p", "note-explanation", event.note));
  if (event.url) content.append(href("Source", event.url));
  openNote(anchor, event.title, "", content, "event");
}

function warningRule() {
  const descriptions = {
    sistani: "Sīstānī requires naked-eye visibility. This forecast uses local visibility as a proxy for a shared horizon.",
    khamenei: "Khāmeneʾī accepts direct optical aid. This forecast checks local evening visibility.",
    fadlallah: "Faḍlallāh accepts calculated visibility, including with optical aid, in a place that shares part of the selected location’s night.",
  };
  return descriptions[state.scholar];
}

function forecastReason(models) {
  const qualified = models.filter(model => model.qualifies);
  if (!qualified.length) {
    return "At least one model suggests the crescent might be seen unaided, but none puts it in the clear naked-eye class used for this preview.";
  }
  const join = new Intl.ListFormat("en-CA", { style: "long", type: "conjunction" });
  const yes = join.format(qualified.map(model => model.model));
  const remaining = models.filter(model => !model.qualifies);
  const no = join.format(remaining.map(model => model.model));
  const disagreement = no + (remaining.length === 1 ? " does" : " do") + " not.";
  if (state.scholar === "fadlallah") {
    return yes + (qualified.length === 1 ? " finds" : " find") + " qualifying visibility in the shared-night search. " + disagreement;
  }
  return yes + (qualified.length === 1 ? " predicts" : " predict") + " qualifying local visibility. " + disagreement;
}

function modelReading(model) {
  if (state.scholar === "fadlallah") {
    if (!model.remote) return "No qualifying location found";
    return model.remote.category === "A" ? "Qualifying region · naked eye" : "Qualifying region · optical aid";
  }
  if (!model.category) return model.description;
  if (model.category === "A") return "Clear naked-eye visibility";
  if (model.category === "B") return model.model === "Odeh" ? "Unaided visibility possible" : "Unaided under ideal conditions";
  if (state.scholar === "sistani" && model.category === "C") {
    return model.model === "Odeh" ? "Optical aid only" : "Optical aid may be needed";
  }
  if (model.qualifies) return "Optical aid can help";
  return "Below this model’s visibility cutoff";
}

function forecastDates(lunar) {
  const dates = el("div", "date-comparison");
  const alternative = lunar.later || lunar.earlier;
  const candidates = [["Shown in calendar", lunar.startDate, "chosen"],
    [lunar.later ? "Later possibility" : "Earlier possibility", fromIso(alternative), "alternative"]];
  for (const [label, date, className] of candidates) {
    const option = el("div", "forecast-date " + className);
    option.append(el("span", "", label), dateText(date));
    dates.append(option);
  }
  return dates;
}

function modelTable(models) {
  const table = el("table", "forecast-models");
  table.setAttribute("aria-label", "Visibility by model");
  const header = table.createTHead().insertRow();
  for (const label of ["Model", "Result"]) {
    const cell = el("th", "", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const model of models) {
    const row = body.insertRow();
    const result = el("td", "", modelReading(model));
    if (model.qualifies || (state.scholar === "sistani" && model.category === "B")) {
      result.className = "qualifying";
    }
    row.append(el("th", "", model.model), result);
    row.firstElementChild.scope = "row";
  }
  return table;
}

function openForecast(anchor, lunar) {
  const content = document.createDocumentFragment();
  const rule = el("p", "forecast-rule", warningRule());
  const priority = ["Yallop", "Odeh", "Shaukat"];
  const models = [...lunar.models].sort((first, second) => priority.indexOf(first.model) - priority.indexOf(second.model));
  const reasoning = lunar.later
    ? "Yallop predicts clear naked-eye visibility. The other models disagree, so the start could be a day later."
    : forecastReason(models) + " The calendar shows the later date.";
  const reason = el("p", "forecast-reason", reasoning);
  const previous = data.hijriMonths[(lunar.month + 10) % 12];
  const timing = el("p", "forecast-timing",
    "Night checked · " + shortDate.format(fromIso(lunar.evening)) + ". " +
    previous + " lasts 29 days with the earlier start and 30 days with the later start.");
  if (lunar.estimatedDawn) {
    timing.append(" The calculation used the library’s estimated dawn for this location.");
  }
  const details = el("details", "forecast-details");
  const summary = el("summary");
  summary.append(el("span", "control-label", "Model details"));
  details.append(summary, reason, modelTable(models), timing, href("Moon-sighting ruling", rules[state.scholar].source));
  details.addEventListener("toggle", () => {
    if (note.contains(details) && !note.hidden) positionNote();
  });
  content.append(forecastDates(lunar), rule, details);
  openNote(anchor, "1 " + lunar.monthName, rules[state.scholar].label + " · Uncertain forecast", content, "forecast");
}

function render() {
  closeNote();
  for (const button of document.querySelectorAll("[data-scholar]")) {
    button.setAttribute("aria-pressed", String(button.dataset.scholar === state.scholar));
  }
  for (const button of document.querySelectorAll("[data-view]")) {
    button.setAttribute("aria-pressed", String(button.dataset.view === state.view));
  }
  for (const button of document.querySelectorAll("[data-basis]")) {
    button.setAttribute("aria-pressed", String(button.dataset.basis === state.basis));
  }
  const basis = byId("calendar-basis");
  const basisSlot = byId(state.view + "-basis-slot");
  if (basis.parentElement !== basisSlot) basisSlot.append(basis);
  byId("month-view").hidden = state.view !== "month";
  byId("month-view").dataset.basis = state.basis;
  byId("year-view").hidden = state.view !== "year";
  byId("year-view").dataset.basis = state.basis;
  const label = state.place.label;
  calendarContent.hidden = false;
  byId("location-notice").hidden = state.place !== defaultLocation && !state.place.savedFallback && !state.place.notice;
  if (state.place.notice) {
    byId("location-notice").textContent = state.place.notice;
  } else if (state.place === defaultLocation) {
    byId("location-notice").textContent = "Showing Toronto as an example. Choose a location for local dates.";
  } else if (state.place.savedFallback) {
    byId("location-notice").textContent = "Device location unavailable. Using your saved city.";
  }
  byId("location-name").textContent = label;
  byId("open-location").setAttribute("aria-label", "Change location, " + label);
  byId("ruling-status").textContent = "Showing the " + rules[state.scholar].label + " forecast for " + label + ".";
  const months = availableMonths();
  const month = visibleMonth(months);
  const first = state.view === "year" ? firstOfYear : (month?.startDate ?? firstOfYear);
  const end = state.view === "year" ? nextYear : (month?.nextDate ?? nextYear);
  const datesMissing = date => state.basis === "hijri"
    ? !months.some(entry => entry.startDate <= date && date < entry.nextDate)
    : !hijriOn(date);
  const someDatesUnavailable = Array.from({ length: distance(first, end) }, (_, days) => shift(first, days))
    .some(datesMissing);
  const notice = byId("coverage-note");
  const missingMonth = state.view === "month" && !month;
  notice.hidden = !missingMonth && !someDatesUnavailable;
  notice.textContent = missingMonth ? "No complete Hijrī months could be calculated for this location."
    : someDatesUnavailable ? "This forecast could not establish one or more Hijrī month starts for this location." : "";
  byId("subscribe-button").hidden = liveCell !== gridIndex(state.place.lat, state.place.lon);
  if (byId("subscribe-dialog").open) updateSubscription();
  renderNotable();
  if (state.view === "month") renderMonth(month, months);
  else renderYear(months);
}

function selectMonth(month, day = null) {
  if (!month) return;
  state.anchor = day ?? shift(month.startDate, Math.floor(distance(month.startDate, month.nextDate) / 2));
  state.view = "month";
  highlight = day ? iso(day) : null;
  monthPicker.open = false;
  render();
}

function jumpToDate(date) {
  notableMenu.open = false;
  const containsDate = month => date >= month.startDate && date < month.nextDate;
  let month = availableMonths().find(containsDate);
  if (!month && state.basis === "hijri") {
    month = gregorianMonths.find(containsDate);
    if (month) state.basis = "gregorian";
  }
  if (!month) return;
  selectMonth(month, date);
  const tile = byId("calendar-grid").querySelector('[data-day="' + iso(date) + '"]');
  highlight = null;
  tile.focus({ preventScroll: true });
  tile.scrollIntoView({ block: "nearest" });
  setTimeout(() => tile.classList.remove("highlighted-day"), 1750);
}

function renderNotable() {
  const primary = occurrences[state.scholar].filter(event => event.key && event.nominal >= firstOfYear && event.nominal < nextYear)
    .map(event => ({
      title: event.key === "ramadan" ? "1 Ramaḍān" : event.title,
      date: event.nominal,
    }));
  const muharram = ranges[state.scholar].find(row => row.month === 1 && row.startDate >= firstOfYear && row.startDate < nextYear);
  if (muharram) primary.push({ title: "1 Muḥarram", date: muharram.startDate });
  primary.sort((a, b) => a.date - b.date);
  const list = byId("notable-dates");
  list.replaceChildren();
  for (const event of primary) {
    const item = el("li");
    const button = el("button", "notable-date");
    button.type = "button";
    const day = hijriOn(event.date);
    const details = el("span", "notable-event");
    const lunarDate = day.day + " " + day.monthName;
    details.append(el("strong", "", event.title));
    if (lunarDate !== event.title) details.append(el("span", "notable-meta", lunarDate));
    const date = dateText(event.date, "");
    date.className = "notable-stamp";
    date.append(el("span", "", shortWeekday.format(event.date).replace(".", "")),
      el("strong", "", dateWithoutWeekday.format(event.date).replace(".", "")));
    button.append(date, details);
    button.addEventListener("click", () => jumpToDate(event.date));
    item.append(button);
    list.append(item);
  }
}

function renderDay(date, current, first) {
  const hijriPrimary = state.basis === "hijri";
  const lunar = hijriOn(date);
  const covered = current.filter(event => event.start <= date && event.last >= date);
  const eventsToday = covered.filter(event => +event.start === +date ||
    (+date === +first && event.key !== "ramadan"));
  const startsMonth = lunar?.day === 1;
  const inMourning = covered.some(event => event.month === 1 && event.day === 1);
  const jumped = highlight === iso(date);
  const cell = el("div", "day" + (inMourning ? " in-mourning" : "") + (jumped ? " highlighted-day" : ""));
  if (eventsToday.length) cell.classList.add("has-events");
  cell.dataset.day = iso(date);
  cell.tabIndex = -1;
  const lunarDate = lunar ? lunar.day + " " + lunar.monthName : "Hijrī date unavailable";
  cell.setAttribute("aria-label", longDate.format(date) + ", " + lunarDate);
  const numbers = el("div", "day-number");
  const solarFigure = dateText(date, "");
  solarFigure.className = "day-figure gregorian-day";
  solarFigure.title = longDate.format(date);
  solarFigure.append(el("span", "day-counter", date.getUTCDate()));
  if (hijriPrimary && (startsMonth || date.getUTCDate() === 1)) {
    solarFigure.append(el("span", "day-abbreviation", shortMonthName.format(date).replace(".", "")));
  }
  const lunarFigure = el("span", "day-figure hijri-date hijri-day");
  lunarFigure.title = lunarDate;
  lunarFigure.append(el("span", "day-counter", lunar?.day ?? "—"));
  if (startsMonth && !hijriPrimary) lunarFigure.append(el("span", "day-abbreviation", shortHijri[lunar.month - 1]));
  let lunarLabel = lunarFigure;
  if (startsMonth && lunar.confirmed) {
    const trigger = noteButton("", "warning-button confirmed-button", "Confirmation for 1 " + lunar.monthName,
      button => openNote(button, "1 " + lunar.monthName, "Confirmed for this location",
        href("Month-start announcement", lunar.confirmationSource), "confirmation"));
    trigger.title = "Confirmed for this location";
    const mark = el("span", "", "✓");
    mark.setAttribute("aria-hidden", "true");
    trigger.append(mark, lunarFigure);
    lunarLabel = trigger;
  } else if (startsMonth && (lunar.earlier || lunar.later)) {
    const trigger = noteButton("", "warning-button", "Why 1 " + lunar.monthName + " is uncertain",
      button => openForecast(button, lunar));
    trigger.title = "Why 1 " + lunar.monthName + " is uncertain";
    trigger.append(icon(), lunarFigure);
    lunarLabel = trigger;
  }
  numbers.append(...(hijriPrimary ? [lunarLabel, solarFigure] : [solarFigure, lunarLabel]));
  numbers.append(prayerTimeButton(date));
  cell.append(numbers);
  const eventStack = el("div", "day-events");
  for (const event of eventsToday) {
    const eventClass = "activity-tag " + event.type;
    const label = event.key === "ramadan" ? "Ramaḍān begins" : (event.short || event.title);
    const tag = event.note || event.url
      ? noteButton(label, eventClass, event.title, button => openEvent(button, event))
      : el("span", eventClass, label);
    if (event.evening && +event.start === +date) {
      const label = event.eveLabel ? event.hijriLabel : "After sunset";
      tag.append(el("span", "event-evening", label));
      if (event.eveLabel) tag.title = "Begins after sunset";
      if (tag.tagName === "BUTTON") tag.setAttribute("aria-label", event.title + " · " + label);
    }
    eventStack.append(tag);
  }
  if (eventsToday.length) cell.append(eventStack);
  return cell;
}

function renderHijriHeading(active) {
  const heading = byId("secondary-dates");
  heading.replaceChildren();
  if (!active.length) {
    heading.textContent = "Hijrī dates unavailable";
    return;
  }
  const years = new Map();
  for (const row of active) {
    if (!years.has(row.year)) years.set(row.year, []);
    years.get(row.year).push(row);
  }
  for (const [year, months] of years) {
    if (heading.childNodes.length) heading.append(" – ");
    for (const [index, month] of months.entries()) {
      if (index) heading.append(" – ");
      if (month.startDate < firstOfYear || month.startDate >= nextYear) {
        heading.append(el("span", "hijri-month-name", month.monthName));
        continue;
      }
      const jump = el("button", "hijri-month-link", month.monthName);
      jump.type = "button";
      jump.title = "Starts " + shortDate.format(month.startDate);
      jump.setAttribute("aria-label", "Go to 1 " + month.monthName + " " + year + " AH");
      jump.addEventListener("click", () => jumpToDate(month.startDate));
      heading.append(jump);
    }
    heading.append(" ", el("span", "hijri-heading-year", year + " AH"));
  }
}

function renderMonthPicker(month, months) {
  const index = months.indexOf(month);
  byId("previous-month").disabled = index <= 0;
  byId("next-month").disabled = index < 0 || index === months.length - 1;
  const title = byId("primary-month");
  const picker = byId("month-choices");
  title.textContent = month?.monthName ?? "Hijrī calendar";
  picker.replaceChildren();
  picker.parentElement.hidden = !month;
  if (!month) {
    monthPicker.open = false;
    byId("month-title").removeAttribute("aria-label");
    byId("month-status").textContent = "Hijrī months unavailable";
    return;
  }
  const hijriPrimary = state.basis === "hijri";
  const yearLabel = month.year + (hijriPrimary ? " AH" : "");
  if (hijriPrimary) title.append(" ", el("span", "hijri-heading-year", yearLabel));
  const monthLabel = month.monthName + " " + yearLabel;
  byId("month-title").setAttribute("aria-label", monthLabel + ", jump to month");
  const status = byId("month-status");
  if (status.textContent !== monthLabel) status.textContent = monthLabel;
  let list = picker;
  let previousYear;
  for (const choice of months) {
    if (hijriPrimary && choice.year !== previousYear) {
      list = el("div", "month-choice-group");
      picker.append(el("p", "month-choice-year", choice.year + " AH"), list);
      previousYear = choice.year;
    }
    const label = hijriPrimary ? choice.monthName : shortMonthName.format(choice.startDate).replace(".", "");
    const button = el("button", "month-choice");
    button.append(el("span", "control-label", label));
    button.type = "button";
    button.setAttribute("aria-label", choice.monthName + " " + choice.year + (hijriPrimary ? " AH" : ""));
    if (choice === month) button.setAttribute("aria-current", "date");
    button.addEventListener("click", () => {
      selectMonth(choice);
      byId("month-title").focus({ preventScroll: true });
    });
    list.append(button);
  }
}

function renderMonth(month, months) {
  renderMonthPicker(month, months);
  const calendar = byId("calendar-grid");
  const secondary = byId("secondary-dates");
  calendar.hidden = secondary.hidden = byId("month-agenda").hidden = !month;
  calendar.replaceChildren();
  if (!month) return;
  const { startDate: first, nextDate: end } = month;
  const length = distance(first, end);
  const hijriPrimary = state.basis === "hijri";
  if (hijriPrimary) {
    secondary.textContent = civilDateRange.formatRange(first, shift(end, -1));
  } else {
    renderHijriHeading(ranges[state.scholar].filter(row => row.nextDate > first && row.startDate < end));
  }
  for (const weekday of ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]) {
    calendar.append(el("div", "weekday", weekday));
  }
  const current = monthEvents(month);
  byId("month-agenda-events").replaceChildren(agendaEvents(current, month));
  const offsetFirst = first.getUTCDay();
  const slots = 7 * Math.ceil((offsetFirst + length) / 7);
  for (let slot = 0; slot < slots; slot += 1) {
    const offset = slot - offsetFirst;
    const date = shift(first, offset);
    if (offset < 0 || offset >= length) {
      const blank = el("div", "empty-day");
      blank.setAttribute("aria-hidden", "true");
      if (hijriPrimary) blank.textContent = hijriOn(date)?.day ?? "";
      else blank.append(dateText(date, date.getUTCDate()));
      calendar.append(blank);
    } else {
      calendar.append(renderDay(date, current, first));
    }
  }
}

function agendaDates(event, month) {
  const start = event.start >= month.startDate ? event.start : month.startDate;
  const end = event.last < month.nextDate ? event.last : shift(month.nextDate, -1);
  const evening = event.evening && +start === +event.start ? " eve" : "";
  const text = iso(start) === iso(end)
    ? shortDate.format(start) + evening
    : evening ? dateWithoutWeekday.format(start) + evening + " – " + dateWithoutWeekday.format(end)
      : dateWithoutWeekday.formatRange(start, end);
  let hijri = event.hijriLabel;
  if (event.end && (start > event.start || end < event.last)) {
    const firstDay = event.hijriDay + Math.max(0, distance(event.nominal, start));
    const lastDay = event.hijriDay + distance(event.nominal, end);
    hijri = firstDay + (firstDay === lastDay ? "" : "–" + lastDay) + " " + data.hijriMonths[event.month - 1];
  }
  return { gregorian: dateText(start, text), hijri };
}

function agendaEvents(events, month) {
  if (!events.length) return el("p", "agenda-empty", "No listed observances.");
  const rows = el("ul", "agenda-items");
  for (const event of events) {
    const row = el("li", "agenda-row " + event.type);
    const displayTitle = event.key === "ramadan" && event.start < month.startDate ? "Ramaḍān continues" : event.title;
    const label = event.note || event.url
      ? noteButton(event.title, "agenda-event", event.eveLabel ? event.title + " · " + event.hijriLabel : null,
        button => openEvent(button, event))
      : el("span", "agenda-event", displayTitle);
    const dates = agendaDates(event, month);
    const hijri = el("span", "agenda-hijri", dates.hijri);
    row.append(...(state.basis === "hijri" ? [hijri, label, dates.gregorian] : [dates.gregorian, label, hijri]));
    rows.append(row);
  }
  return rows;
}

function renderYear(months) {
  const hijriPrimary = state.basis === "hijri";
  const container = byId("year-grid");
  const navigation = byId("year-navigation");
  navigation.replaceChildren();
  navigation.hidden = !months.length;
  if (!months.length) {
    container.replaceChildren();
    return;
  }
  const yearRange = { startDate: firstOfYear, nextDate: nextYear };
  const eventsThisYear = monthEvents(yearRange);
  const keys = el("div", "agenda-columns");
  keys.setAttribute("aria-hidden", "true");
  const columns = hijriPrimary ? ["Hijrī", "Observance", "Gregorian"] : ["Gregorian", "Observance", "Hijrī"];
  for (const title of columns) keys.append(el("span", "", title));
  container.replaceChildren(keys);
  for (const [i, month] of months.entries()) {
    const monthLabel = month.monthName + (hijriPrimary ? " " + month.year + " AH" : "");
    const group = el("section", "agenda-month");
    group.id = "agenda-month-" + i;
    const heading = el("h2", "agenda-month-heading");
    const monthButton = el("button", "agenda-jump");
    const headingText = el("span", "control-label", month.monthName);
    if (hijriPrimary) headingText.append(" ", el("span", "hijri-heading-year", month.year + " AH"));
    monthButton.append(headingText);
    monthButton.type = "button";
    monthButton.setAttribute("aria-label", "Open " + monthLabel + " in month view");
    monthButton.addEventListener("click", () => {
      selectMonth(month);
      byId("month-title").focus();
    });
    heading.append(monthButton);
    const listed = hijriPrimary
      ? eventsThisYear.filter(event => month.startDate <= event.nominal && event.nominal < month.nextDate)
      : monthEvents(month);
    group.append(heading, agendaEvents(listed, hijriPrimary ? yearRange : month));
    container.append(group);

    const jump = el("button", "year-jump");
    const monthShort = hijriPrimary ? shortHijri[month.month - 1] : shortMonthName.format(month.startDate).replace(".", "");
    jump.append(el("span", "control-label", monthShort));
    if (hijriPrimary) jump.append(el("span", "year-jump-year", month.year));
    jump.type = "button";
    jump.setAttribute("aria-label", "Jump to " + monthLabel);
    jump.addEventListener("click", () => {
      group.scrollIntoView();
      monthButton.focus({ preventScroll: true });
    });
    navigation.append(jump);
  }
}

function openAbout() {
  const about = byId("about-content");
  const rule = rules[state.scholar];
  const seed = locationForecast.seeds[state.scholar];
  const setting = {
    sistani: "Sīstānī requires a crescent sighting with the naked eye. The forecast checks the evening sky near your selected location.",
    khamenei: "Khāmeneʾī accepts sightings with the naked eye or an optical aid such as a telescope. The forecast checks the evening sky near your selected location.",
    fadlallah: "Faḍlallāh accepts calculations showing the crescent could be seen, even with a telescope, somewhere whose night overlaps with yours.",
  };
  const steps = el("ol", "about-steps");
  for (const [heading, text] of [
    ["Count 29 days", "A Hijrī month lasts 29 or 30 days. If a qualifying crescent establishes the new month on the evening of day 29, the following day appears as day 1. Otherwise, day 30 completes the current month."],
    ["Estimate what could be seen", "The Islamic Times library uses the positions of the Sun and Moon to estimate whether the thin crescent could be seen after sunset. We calculate those estimates in advance and use your location to pick the nearby results."],
    ["Apply your selected rule", setting[state.scholar]],
  ]) {
    const item = el("li");
    item.append(el("strong", "", heading), el("p", "", text));
    steps.append(item);
  }
  const technical = el("details", "about-technical");
  const method = el("p", "", rule.summary + " ");
  method.append(href("Read the ruling", rule.source));
  const start = el("p", "", "November 2026 starting date. " + seed.note + " ");
  if (seed.url) start.append(href("Starting date source", seed.url));
  technical.append(el("summary", "", "Sources and calculation details"),
    el("p", "", state.scholar === "sistani" && locationForecast.yallop
      ? "Yallop leads the Sīstānī forecast here. The calendar uses the earlier date when Yallop predicts clear naked-eye visibility. Odeh and Shaukat help flag disagreements."
      : "The forecast compares Yallop, Odeh, and Shaukat. It uses the earlier start when all three meet the selected rule."),
    el("p", "", "Visibility results are stored in one-degree areas."),
    method, start, el("p", "", "Prayer times use the Jaʿfarī calculation method and appear in the selected location’s local time."));
  about.replaceChildren(
    steps,
    el("p", "about-caution", "The calendar projects dates in advance. A moon-sighting announcement for your area can confirm or change a date. A warning beside the first day shows when the date may be a day earlier or later."),
    technical,
  );
  closeNote();
  byId("about-dialog").showModal();
}

for (const [id, direction] of [["previous-month", -1], ["next-month", 1]]) {
  const button = byId(id);
  button.addEventListener("click", () => {
    const months = availableMonths();
    selectMonth(months[months.indexOf(visibleMonth(months)) + direction]);
    if (button.disabled) byId("month-title").focus({ preventScroll: true });
  });
}
for (const button of document.querySelectorAll("[data-scholar]")) {
  button.addEventListener("click", () => {
    const previous = visibleMonth();
    state.scholar = button.dataset.scholar;
    rememberView();
    preserveHijriMonth(previous);
    render();
  });
}
for (const button of document.querySelectorAll("[data-basis]")) {
  button.addEventListener("click", () => {
    state.basis = button.dataset.basis;
    rememberView();
    highlight = null;
    monthPicker.open = false;
    render();
  });
}
for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    state.view = button.dataset.view;
    rememberView();
    render();
  });
}
document.addEventListener("click", event => {
  if (!note.hidden && !note.contains(event.target) && !noteAnchor?.contains(event.target)) closeNote();
  for (const menu of menuList) {
    if (menu.open && !menu.contains(event.target)) menu.open = false;
  }
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  if (!note.hidden) {
    closeNote(true);
    return;
  }
  const menu = menuList.find(item => item.open);
  if (menu) {
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
window.addEventListener("resize", () => { if (!note.hidden) positionNote(); });
window.addEventListener("scroll", () => { if (!note.hidden) positionNote(); }, { passive: true });
byId("close-note").addEventListener("click", () => closeNote(true));
byId("about-dialog").querySelector(".dialog-close").addEventListener("click", () => byId("about-dialog").close());
byId("about-button").addEventListener("click", openAbout);
function updateSubscription() {
  const url = subscriptionUrl();
  byId("subscribe-scope").textContent = rules[state.scholar].label + " · " + state.place.label;
  byId("subscribe-url").value = url.href;
  url.searchParams.set("download", "");
  byId("download-subscription").href = url.href;
  byId("copy-status").textContent = "";
}
byId("subscribe-button").addEventListener("click", () => {
  updateSubscription();
  byId("subscribe-dialog").showModal();
});
byId("subscribe-dialog").querySelector(".dialog-close").addEventListener("click", () => byId("subscribe-dialog").close());
byId("copy-subscription").addEventListener("click", async () => {
  const input = byId("subscribe-url");
  try {
    await navigator.clipboard.writeText(input.value);
    byId("copy-status").textContent = "Link copied.";
  } catch {
    input.focus();
    input.select();
    byId("copy-status").textContent = "Link selected. Use your device’s copy command.";
  }
});
const prayerNames = [
  ["fajr", "Fajr"],
  ["sunrise", "Sunrise"],
  ["zuhr", "Ẓuhr"],
  ["asr", "ʿAṣr"],
  ["sunset", "Sunset"],
  ["maghrib", "Maghrib"],
  ["isha", "ʿIshāʾ"],
  ["midnight", "Islamic midnight"],
];

function prayerTimeButton(date) {
  const button = noteButton("", "prayer-button", "Prayer times for " + longDate.format(date),
    anchor => openPrayerTimes(anchor, date));
  button.title = "Prayer times";
  const icon = el("span", "prayer-clock-icon");
  icon.setAttribute("aria-hidden", "true");
  button.append(icon);
  return button;
}

async function prayerTimesFor(date, place) {
  const response = await fetch("/prayer_times", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lat: place.lat, lon: place.lon, date: iso(date) }),
  });
  if (!response.ok) throw new Error("Prayer times are unavailable for this location and date.");
  const timings = await response.json();
  return prayerNames.map(([key]) => [timings[key].time, timings[key].caution]);
}

async function openPrayerTimes(anchor, date) {
  const place = state.place;
  const content = el("div", "prayer-content");
  const status = el("p", "prayer-status", "Loading prayer times…");
  status.setAttribute("role", "status");
  content.append(status);
  openNote(anchor, "Prayer times", "", content, "prayer");
  if (noteAnchor !== anchor) return;
  try {
    const times = await prayerTimesFor(date, place);
    if (!content.isConnected || note.hidden) return;
    const table = el("dl", "prayer-list");
    let estimated = false;
    for (const [i, [, name]] of prayerNames.entries()) {
      const [value, caution] = times[i];
      const row = el("div");
      const term = el("dt", "", name);
      const reading = el("dd");
      const clock = /^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2})/.exec(value);
      if (clock) {
        const time = el("time", "", formatTime(value));
        time.dateTime = value;
        if (caution?.kind === "estimated") {
          estimated = true;
          reading.append("≈ ");
        }
        reading.append(time);
        if (value.slice(0, 10) > iso(date)) {
          const nextDay = el("small", "prayer-next-day", "+1");
          nextDay.title = "Next calendar day";
          reading.append(nextDay);
        }
      } else {
        reading.textContent = "Unavailable";
      }
      if (caution?.detail) reading.title = caution.detail;
      row.append(term, reading);
      table.append(row);
    }
    content.replaceChildren(table);
    if (estimated) content.append(el("p", "prayer-status", "≈ Estimated time"));
    positionNote();
  } catch (error) {
    if (!content.isConnected || note.hidden) return;
    status.textContent = error instanceof TypeError ? "Prayer times couldn’t load. Try again." : error.message;
    positionNote();
  }
}

const locationDialog = byId("location-dialog");
const locationForm = byId("location-form");
const locationFields = setupLocation(locationForm);
const calendarContent = byId("calendar-content");
const locationError = byId("observance-location-error");
const locationApply = locationForm.querySelector('button[type="submit"]');
let loadingPlace;

byId("open-location").addEventListener("click", () => {
  if (!calendarContent.hidden) locationFields.setLocation(state.place);
  locationError.textContent = "";
  locationDialog.showModal();
});
byId("close-location").addEventListener("click", () => locationDialog.close());
locationForm.addEventListener("locationchange", ({ detail }) => {
  locationError.textContent = "";
  const { previous, place } = detail;
  if (!previous || (state.place !== previous && loadingPlace !== previous)) return;
  if (state.place === previous && gridIndex(place.lat, place.lon) === liveCell) {
    // The calendar is identical within a cell. Prayer popovers use the new coordinates.
    calendarRequest += 1;
    state.place = place;
    render();
  } else {
    loadLocation(place);
  }
});
locationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (locationApply.disabled) return;
  locationError.textContent = "";
  locationApply.disabled = true;
  try {
    const place = locationFields.read();
    if (!await refreshRegion(place)) throw new Error("The calendar couldn’t load for this location. Try again.");
    rememberCity(place);
    if (locationDialog.open) locationDialog.close();
  } catch (error) {
    locationError.textContent = error.message;
  } finally {
    locationApply.disabled = false;
  }
});

function refreshCurrentRegion() {
  if (!locationApply.disabled && !loadingPlace && !document.hidden && !calendarContent.hidden) void refreshRegion();
}

async function loadLocation(place) {
  if (place) {
    loadingPlace = place;
    if (calendarContent.hidden) byId("location-notice").textContent = "Loading local dates…";
    const loaded = await refreshRegion(place);
    if (loadingPlace !== place) return;
    loadingPlace = undefined;
    if (!loaded && calendarContent.hidden) render();
  } else {
    render();
    refreshCurrentRegion();
  }
}

loadRegion(data);
locationFields.initial.then(loadLocation);
window.addEventListener("focus", refreshCurrentRegion);
window.setInterval(refreshCurrentRegion, 60_000);
