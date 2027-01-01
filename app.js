const daysContainer = document.querySelector("#days");
const statusMessage = document.querySelector("#status");
const weekdayHeaders = document.querySelectorAll(".weekday");
let displayedMonth = new Date();
let events = [];
let birthdays = [];
let binDayTypes = [];
let calendarRequestId = 0;
let refreshRateMinutes = 0;
let calendarLocale = "";
let showWeekNumbers = true;
let kioskScaleFactor = 1;

function binDaysForDate(date) {
  const weekday = (date.getDay() + 6) % 7;
  const weekNumber = isoWeekNumber(date);
  return binDayTypes.filter((binDay) => (
    binDay.weekday === weekday
    && (binDay.frequency === "weekly"
      || binDay.frequency === (weekNumber % 2 === 0 ? "evens" : "odds"))
  ));
}

function updateVisibleWeeks() {
  const root = document.documentElement;
  const weeks = [...daysContainer.querySelectorAll(".week")];
  if (weeks.length === 0) return;

  for (let visibleCount = weeks.length; visibleCount > 0; visibleCount -= 1) {
    root.classList.toggle("show-three-weeks", visibleCount <= 3);
    root.classList.toggle("show-two-weeks", visibleCount <= 2);
    root.classList.toggle("show-one-week", visibleCount <= 1);
    const visibleWeeks = weeks.filter(
      (week) => getComputedStyle(week).display !== "none",
    );
    const eventBarsFit = visibleWeeks.every((week) => {
      const bounds = week.getBoundingClientRect();
      const timedEventsFit = [
        ...week.querySelectorAll(".timed-events"),
      ].every((group) => {
        const groupBounds = group.getBoundingClientRect();
        return [...group.querySelectorAll(".event")].every((event) => {
          const eventBounds = event.getBoundingClientRect();
          return eventBounds.top >= groupBounds.top
            && eventBounds.bottom <= groupBounds.bottom;
        });
      });
      const eventBars = [
        ...week.querySelectorAll(".event-bar-layer > .event"),
        ...week.querySelectorAll(".timed-events > .event"),
      ].map((event) => event.getBoundingClientRect());
      return timedEventsFit && eventBars.every((bar, index) => (
        bar.top >= bounds.top
        && bar.bottom <= bounds.bottom
        && !eventBars.slice(index + 1).some((other) => (
          bar.left < other.right
          && bar.right > other.left
          && bar.top < other.bottom
          && bar.bottom > other.top
        ))
      ));
    });
    if (eventBarsFit || visibleCount === 1) {
      return;
    }
  }
}

function capitalizeName(name) {
  const locale = calendarLocale || undefined;
  const [firstCharacter, ...remainingCharacters] = Array.from(name);
  return `${firstCharacter.toLocaleUpperCase(locale)}${remainingCharacters.join("")}`;
}

function renderWeekdayHeaders() {
  weekdayHeaders.forEach((header, index) => {
    const date = new Date(Date.UTC(2023, 0, 2 + index));
    const locale = calendarLocale || undefined;
    const fullName = capitalizeName(date.toLocaleDateString(locale, {
      weekday: "long",
      timeZone: "UTC",
    }));
    const shortName = capitalizeName(date.toLocaleDateString(locale, {
      weekday: "short",
      timeZone: "UTC",
    }));
    header.textContent = fullName;
    if (header.scrollWidth > header.clientWidth) {
      header.textContent = shortName.endsWith(".") ? shortName : `${shortName}.`;
    }
  });
}

function dateKey(year, month, day) {
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function eventDateKey(value, allDay) {
  if (allDay) return value;
  const date = new Date(value);
  return dateKey(date.getFullYear(), date.getMonth(), date.getDate());
}

function shiftDateKey(key, days) {
  const date = new Date(`${key}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function timedEventsForDay(key) {
  return events.filter((event) => {
    const start = eventDateKey(event.start, event.all_day);
    const end = eventDateKey(event.end, event.all_day);
    return !event.all_day && !isMultiDayEvent(event) && key >= start && key <= end;
  }).sort(compareEventPriority);
}

function isMultiDayEvent(event) {
  const start = eventDateKey(event.start, event.all_day);
  const end = eventDateKey(event.end, event.all_day);
  const duration = Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`);
  return duration > (event.all_day ? 86400000 : 0);
}

function compareEventPriority(first, second) {
  const durationPriority = Number(isMultiDayEvent(second)) - Number(isMultiDayEvent(first));
  if (durationPriority !== 0) return durationPriority;
  return first.start.localeCompare(second.start);
}

function compareEventBarPriority(first, second) {
  const firstDay = eventDateKey(first.start, first.all_day);
  const secondDay = eventDateKey(second.start, second.all_day);
  const dayOrder = firstDay.localeCompare(secondDay);
  if (dayOrder !== 0) return dayOrder;

  const timeOfDay = (event) => {
    if (event.all_day) return 0;
    const start = new Date(event.start);
    return (
      start.getHours() * 3600000
      + start.getMinutes() * 60000
      + start.getSeconds() * 1000
      + start.getMilliseconds()
    );
  };
  return timeOfDay(first) - timeOfDay(second)
    || Number(second.all_day) - Number(first.all_day);
}

function formatEventTime(value) {
  const date = new Date(value);
  return `${String(date.getHours()).padStart(2, "0")}:${String(
    date.getMinutes(),
  ).padStart(2, "0")}`;
}

function eventLabelName(event) {
  const name = document.createElement("span");
  name.className = "event-name";
  name.textContent = event.summary;
  return name;
}

function setEventColor(element, event) {
  if (Array.isArray(event.colors) && event.colors.length > 1) {
    const stripes = event.colors
      .map((color, index) => {
        const start = index * 8;
        const end = start + 8;
        return `color-mix(in srgb, ${color} 28%, var(--event-mix-base)) ${start}px ${end}px`;
      })
      .join(", ");
    element.style.backgroundImage = `repeating-linear-gradient(135deg, ${stripes})`;
    element.style.setProperty("--event-color", event.colors[0]);
    return;
  }
  const color = event.color || event.colors?.[0];
  if (color) element.style.setProperty("--event-color", color);
}

function setEventLabel(element, event, key, todayKey) {
  const label = document.createElement("div");
  label.className = "event-label";
  label.append(eventLabelName(event));
  if (!event.all_day && key >= todayKey) {
    const times = document.createElement("div");
    times.className = "event-times";
    const start = document.createElement("span");
    const end = document.createElement("span");
    start.textContent = formatEventTime(event.start);
    end.textContent = formatEventTime(event.end);
    times.append(start, end);
    label.append(times);
  }
  element.append(label);
}

function setMultiDayEventLabel(
  element,
  event,
  startColumn,
  endColumn,
  weekDays,
  todayKey,
) {
  const label = document.createElement("div");
  label.className = "event-label";
  const start = eventDateKey(event.start, event.all_day);
  const end = eventDateKey(event.end, event.all_day);
  const lastEventDay = event.all_day ? shiftDateKey(end, -1) : end;
  const startVisible = start >= weekDays[startColumn] && start <= weekDays[endColumn];
  const endVisible = lastEventDay >= weekDays[startColumn]
    && lastEventDay <= weekDays[endColumn];
  const titleLine = document.createElement("div");
  titleLine.className = "event-title-line";
  if (start < weekDays[startColumn]) {
    const continuation = document.createElement("span");
    continuation.className = "event-continuation";
    continuation.textContent = "‹";
    titleLine.append(continuation);
  }
  titleLine.append(eventLabelName(event));
  if (lastEventDay > weekDays[endColumn]) {
    const continuation = document.createElement("span");
    continuation.className = "event-continuation";
    continuation.textContent = "›";
    titleLine.append(continuation);
  }
  label.append(titleLine);

  const hasStartTime = !event.all_day && startVisible && start >= todayKey;
  const hasEndTime = !event.all_day && endVisible && end >= todayKey;
  if (hasStartTime || hasEndTime) {
    const times = document.createElement("div");
    times.className = "event-times multiday-event-times";
    const columnCount = endColumn - startColumn + 1;
    times.style.gridTemplateColumns = `repeat(${columnCount}, minmax(0, 1fr))`;
    if (hasStartTime) {
      const startTime = document.createElement("span");
      startTime.className = "event-time-start";
      startTime.textContent = formatEventTime(event.start);
      times.append(startTime);
    }
    if (hasEndTime) {
      const endTime = document.createElement("span");
      endTime.className = "event-time-end";
      endTime.textContent = formatEventTime(event.end);
      times.append(endTime);
    }
    label.append(times);
  }
  element.append(label);
}

function visibleRangeStart(date) {
  const start = new Date(date);
  start.setDate(date.getDate() - ((date.getDay() + 6) % 7) - 7);
  return start;
}

function visibleCalendarRange(date) {
  const start = visibleRangeStart(date);
  const end = new Date(start);
  end.setDate(start.getDate() + 28);
  return {
    start: dateKey(start.getFullYear(), start.getMonth(), start.getDate()),
    end: dateKey(end.getFullYear(), end.getMonth(), end.getDate()),
  };
}

function isoWeekNumber(date) {
  const thursday = new Date(
    Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()),
  );
  const weekday = thursday.getUTCDay() || 7;
  thursday.setUTCDate(thursday.getUTCDate() + 4 - weekday);
  const yearStart = new Date(Date.UTC(thursday.getUTCFullYear(), 0, 1));
  return Math.ceil(((thursday - yearStart) / 86400000 + 1) / 7);
}

function createDayHeader(date, key, weekIndex, dayIndex) {
  const header = document.createElement("div");
  header.className = "day-header";
  if ((weekIndex === 0 && dayIndex === 0) || date.getDate() === 1) {
    header.classList.add("has-month");
  }

  const number = document.createElement("div");
  number.className = "day-number";
  number.textContent = header.classList.contains("has-month")
    ? `${date.getDate()}.`
    : String(date.getDate());
  header.append(number);

  if (header.classList.contains("has-month")) {
    const monthName = document.createElement("span");
    monthName.className = "month-name";
    monthName.textContent = capitalizeName(date.toLocaleDateString(
      calendarLocale || undefined,
      { month: "long" },
    ));
    header.append(monthName);
  }

  binDaysForDate(date).forEach((type) => {
    const indicator = document.createElement("span");
    indicator.className = "bin-day-icon";
    indicator.textContent = type.emoji;
    indicator.style.setProperty("--bin-color", type.color);
    indicator.title = `${type.name} bin day`;
    indicator.setAttribute("role", "img");
    indicator.setAttribute("aria-label", `${type.name} bin day`);
    header.append(indicator);
  });

  const birthdayGroups = new Map();
  birthdays
    .filter((birthday) => birthday.date === key)
    .forEach((birthday) => {
      const ageGroup = birthdayGroups.get(birthday.age) || [];
      ageGroup.push(birthday);
      birthdayGroups.set(birthday.age, ageGroup);
    });

  if (birthdayGroups.size > 0) header.classList.add("has-birthday");
  birthdayGroups.forEach((ageGroup, age) => {
    const indicator = document.createElement("span");
    indicator.className = "birthday-indicator";
    indicator.setAttribute("role", "img");
    const emojiGroup = document.createElement("span");
    emojiGroup.className = "birthday-emojis";
    emojiGroup.textContent = ageGroup.map((birthday) => birthday.emoji).join(" ");
    const ageLabel = document.createElement("span");
    ageLabel.className = "birthday-age";
    ageLabel.textContent = String(age);
    indicator.append(emojiGroup, ageLabel);
    const names = ageGroup.map((birthday) => birthday.name).join(", ");
    indicator.title = `Birthday: ${names}, turning ${age}`;
    indicator.setAttribute("aria-label", `Birthday: ${names}, turning ${age}`);
    header.append(indicator);
  });
  return header;
}

function renderTimedEvents(dayCells, weekDays, todayKey) {
  weekDays.forEach((key, dayIndex) => {
    const dayEvents = timedEventsForDay(key);
    if (dayEvents.length === 0) return;
    const timedEvents = document.createElement("div");
    timedEvents.className = "timed-events";
    timedEvents.style.gridRow = "3";
    dayEvents.forEach((event) => {
      const item = document.createElement("div");
      item.className = "event";
      setEventColor(item, event);
      setEventLabel(item, event, key, todayKey);
      item.title = event.summary;
      timedEvents.append(item);
    });
    dayCells[dayIndex].append(timedEvents);
  });
}

function renderEventBars(week, weekDays, todayKey) {
  const laneEnds = [];
  const eventBars = [];
  const eventBarLayer = document.createElement("div");
  eventBarLayer.className = "event-bar-layer";
  week.append(eventBarLayer);
  events.filter((event) => event.all_day || isMultiDayEvent(event))
    .sort(compareEventBarPriority)
    .forEach((event) => {
      const start = eventDateKey(event.start, event.all_day);
      const end = eventDateKey(event.end, event.all_day);
      const inEventRange = (key) => (
        event.all_day ? key >= start && key < end : key >= start && key <= end
      );
      const startColumn = weekDays.findIndex(inEventRange);
      if (startColumn === -1) return;
      let endColumn = startColumn;
      for (let column = startColumn + 1; column < weekDays.length; column += 1) {
        if (!inEventRange(weekDays[column])) break;
        endColumn = column;
      }
      let lane = laneEnds.findIndex((lastColumn) => lastColumn < startColumn);
      if (lane === -1) lane = laneEnds.length;
      laneEnds[lane] = endColumn;

      const bar = document.createElement("div");
      bar.className = event.all_day
        ? "event all-day-event"
        : "event timed-multiday-event";
      if (start < weekDays[startColumn]) bar.classList.add("continued-event");
      bar.title = event.summary;
      setEventColor(bar, event);
      bar.style.left = `calc(${(startColumn / 7) * 100}% + 1px)`;
      bar.style.width = `calc(${((endColumn - startColumn + 1) / 7) * 100}% - 2px)`;
      bar.style.top = "0px";
      setMultiDayEventLabel(bar, event, startColumn, endColumn, weekDays, todayKey);
      eventBarLayer.append(bar);
      eventBars.push({ bar, lane, startColumn, endColumn });
    });
  const dayBarHeights = Array(7).fill(0);
  const eventGap = Number.parseFloat(
    getComputedStyle(eventBarLayer).getPropertyValue("--event-gap"),
  );
  const placedBars = [];
  eventBars
    .sort((first, second) => first.lane - second.lane || first.startColumn - second.startColumn)
    .forEach(({ bar, startColumn, endColumn }) => {
      const height = bar.offsetHeight;
      const top = placedBars.reduce((lowestSafeTop, previous) => {
        const overlaps = startColumn <= previous.endColumn
          && endColumn >= previous.startColumn;
        return overlaps
          ? Math.max(lowestSafeTop, previous.top + previous.height + eventGap)
          : lowestSafeTop;
      }, 0);
      bar.style.top = `${top}px`;
      const bottom = top + height + eventGap;
      placedBars.push({ startColumn, endColumn, top, height });
      for (let column = startColumn; column <= endColumn; column += 1) {
        dayBarHeights[column] = Math.max(dayBarHeights[column], bottom);
      }
    });
  eventBarLayer.style.height = `${Math.max(...dayBarHeights)}px`;
  return dayBarHeights;
}

function renderCalendar() {
  document.documentElement.classList.remove(
    "show-three-weeks",
    "show-two-weeks",
    "show-one-week",
  );
  const firstCell = visibleRangeStart(displayedMonth);
  const month = displayedMonth.getMonth();
  const today = new Date();
  daysContainer.replaceChildren();

  for (let weekIndex = 0; weekIndex < 4; weekIndex += 1) {
    const week = document.createElement("div");
    week.className = "week";
    week.setAttribute("role", "row");
    if (showWeekNumbers) {
      const weekNumber = document.createElement("div");
      weekNumber.className = "week-number";
      weekNumber.setAttribute("role", "rowheader");
      const monday = new Date(firstCell);
      monday.setDate(firstCell.getDate() + weekIndex * 7);
      weekNumber.textContent = String(isoWeekNumber(monday));
      week.append(weekNumber);
    }
    const weekDays = [];
    const dayCells = [];
    const todayKey = dateKey(today.getFullYear(), today.getMonth(), today.getDate());

    for (let dayIndex = 0; dayIndex < 7; dayIndex += 1) {
      const date = new Date(firstCell);
      date.setDate(firstCell.getDate() + weekIndex * 7 + dayIndex);
      const key = dateKey(date.getFullYear(), date.getMonth(), date.getDate());
      const cell = document.createElement("div");
      cell.className = "day";
      cell.setAttribute("role", "gridcell");
      cell.style.gridColumn = String(dayIndex + (showWeekNumbers ? 2 : 1));
      if (date.getMonth() !== month) cell.classList.add("outside-month");
      if (date.toDateString() === today.toDateString()) cell.classList.add("today");
      cell.append(createDayHeader(date, key, weekIndex, dayIndex));
      week.append(cell);
      weekDays.push(key);
      dayCells.push(cell);
    }

    renderTimedEvents(dayCells, weekDays, todayKey);
    daysContainer.append(week);
    const dayBarHeights = renderEventBars(week, weekDays, todayKey);
    dayCells.forEach((cell, dayIndex) => {
      cell.style.setProperty("--event-bar-height", `${dayBarHeights[dayIndex]}px`);
    });
  }
  updateVisibleWeeks();
}

async function loadCalendar() {
  const requestId = ++calendarRequestId;
  const range = visibleCalendarRange(displayedMonth);
  const query = new URLSearchParams(range);
  statusMessage.classList.remove("error");
  statusMessage.textContent = "Loading calendar…";
  try {
    const response = await fetch(`/api/events?${query}`);
    if (requestId !== calendarRequestId) return;
    if (!response.headers.get("content-type")?.includes("application/json")) {
      throw new Error(
        "Calendar API unavailable. Start the Python server and open http://127.0.0.1:8000."
      );
    }
    const result = await response.json();
    if (requestId !== calendarRequestId) return;
    document.documentElement.classList.toggle("dark-mode", result.dark_mode === true);
    if (Number.isFinite(result.kiosk_scale_factor) && result.kiosk_scale_factor > 0) {
      const scaleChanged = kioskScaleFactor !== result.kiosk_scale_factor;
      kioskScaleFactor = result.kiosk_scale_factor;
      document.documentElement.style.zoom = String(kioskScaleFactor);
      document.documentElement.style.setProperty(
        "--kiosk-scale-factor",
        String(kioskScaleFactor),
      );
      if (scaleChanged) renderCalendar();
    }
    if (Number.isInteger(result.refresh_minutes) && result.refresh_minutes >= 0) {
      refreshRateMinutes = result.refresh_minutes;
    }
    const locale = typeof result.locale === "string" ? result.locale : calendarLocale;
    const localeChanged = locale !== calendarLocale;
    const weekNumbersChanged = showWeekNumbers !== (result.show_week_numbers !== false);
    showWeekNumbers = result.show_week_numbers !== false;
    document.documentElement.classList.toggle("show-week-numbers", showWeekNumbers);
    if (localeChanged) {
      calendarLocale = locale;
      document.documentElement.lang = locale || navigator.language || "en";
      renderWeekdayHeaders();
    }
    if (!response.ok) {
      if (localeChanged) renderCalendar();
      throw new Error(result.error || "Could not load calendar.");
    }
    const eventsChanged = JSON.stringify(events) !== JSON.stringify(result.events);
    const newBirthdays = Array.isArray(result.birthdays) ? result.birthdays : [];
    const birthdaysChanged = JSON.stringify(birthdays) !== JSON.stringify(newBirthdays);
    const newBinDayTypes = Array.isArray(result.bin_days) ? result.bin_days : [];
    const binDaysChanged = JSON.stringify(binDayTypes) !== JSON.stringify(newBinDayTypes);
    events = result.events;
    birthdays = newBirthdays;
    binDayTypes = newBinDayTypes;
    console.log(`${events.length} events loaded.`);
    statusMessage.textContent = "";
    if (eventsChanged || birthdaysChanged || binDaysChanged || localeChanged || weekNumbersChanged) {
      renderCalendar();
    }
  } catch (error) {
    if (requestId !== calendarRequestId) return;
    statusMessage.textContent = error.message || "Could not load calendar.";
    statusMessage.classList.add("error");
  }
  if (refreshRateMinutes > 0) {
    window.setTimeout(loadCalendar, refreshRateMinutes * 60 * 1000);
  }
}

document.documentElement.lang = navigator.language || "en";
document.documentElement.classList.toggle("show-week-numbers", showWeekNumbers);
renderWeekdayHeaders();
renderCalendar();
loadCalendar();

let resizeFrame = 0;
window.addEventListener("resize", () => {
  updateVisibleWeeks();
  cancelAnimationFrame(resizeFrame);
  resizeFrame = requestAnimationFrame(() => {
    renderWeekdayHeaders();
    renderCalendar();
  });
});
