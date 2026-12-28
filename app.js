const monthLabel = document.querySelector("#month-label");
const daysContainer = document.querySelector("#days");
const statusMessage = document.querySelector("#status");
let displayedMonth = new Date();
let events = [];
let calendarRequestId = 0;

function dateKey(year, month, day) {
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function eventDateKey(value, allDay) {
  if (allDay) return value;
  const date = new Date(value);
  return dateKey(date.getFullYear(), date.getMonth(), date.getDate());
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

function eventLabel(event) {
  if (event.all_day) return event.summary;
  const start = new Date(event.start);
  const time = start.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `${time} ${event.summary}`;
}

function visibleCalendarRange(monthDate) {
  const firstDay = new Date(
    monthDate.getFullYear(),
    monthDate.getMonth(),
    1,
  ).getDay();
  const firstCell = new Date(
    monthDate.getFullYear(),
    monthDate.getMonth(),
    1 - firstDay,
  );
  const start = new Date(firstCell);
  start.setDate(firstCell.getDate() - 1);
  const end = new Date(firstCell);
  end.setDate(firstCell.getDate() + 43);
  return {
    start: dateKey(start.getFullYear(), start.getMonth(), start.getDate()),
    end: dateKey(end.getFullYear(), end.getMonth(), end.getDate()),
  };
}

function renderCalendar() {
  const year = displayedMonth.getFullYear();
  const month = displayedMonth.getMonth();
  monthLabel.textContent = displayedMonth.toLocaleDateString([], {
    month: "long",
    year: "numeric",
  });

  const firstDay = new Date(year, month, 1).getDay();
  const firstCell = new Date(year, month, 1 - firstDay);
  const today = new Date();
  daysContainer.replaceChildren();

  for (let weekIndex = 0; weekIndex < 6; weekIndex += 1) {
    const week = document.createElement("div");
    week.className = "week";
    week.setAttribute("role", "row");
    const weekDays = [];
    const dayCells = [];
    const dayLaneCounts = Array(7).fill(0);

    for (let dayIndex = 0; dayIndex < 7; dayIndex += 1) {
      const date = new Date(firstCell);
      date.setDate(firstCell.getDate() + weekIndex * 7 + dayIndex);
      const key = dateKey(date.getFullYear(), date.getMonth(), date.getDate());
      const cell = document.createElement("div");
      cell.className = "day";
      cell.setAttribute("role", "gridcell");
      cell.style.gridColumn = String(dayIndex + 1);
      if (date.getMonth() !== month) cell.classList.add("outside-month");
      if (date.toDateString() === today.toDateString()) cell.classList.add("today");

      const number = document.createElement("div");
      number.className = "day-number";
      number.textContent = String(date.getDate());
      cell.append(number);
      week.append(cell);
      weekDays.push(key);
      dayCells.push(cell);
    }

    const laneEnds = [];
    const eventBarLayer = document.createElement("div");
    eventBarLayer.className = "event-bar-layer";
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
        for (let column = startColumn; column <= endColumn; column += 1) {
          dayLaneCounts[column] = Math.max(dayLaneCounts[column], lane + 1);
        }

        const bar = document.createElement("div");
        bar.className = event.all_day
          ? "event all-day-event"
          : "event timed-multiday-event";
        if (start < weekDays[0]) bar.classList.add("continued-event");
        if (event.all_day || start >= weekDays[0]) {
          bar.textContent = eventLabel(event);
        }
        bar.title = event.summary;
        bar.style.gridColumn = `${startColumn + 1} / ${endColumn + 2}`;
        bar.style.gridRow = String(lane + 1);
        eventBarLayer.append(bar);
      });

    weekDays.forEach((key, dayIndex) => {
      const cell = dayCells[dayIndex];
      cell.style.setProperty("--event-rows", String(dayLaneCounts[dayIndex]));
      const dayEvents = timedEventsForDay(key);
      if (dayEvents.length === 0) return;
      const timedEvents = document.createElement("div");
      timedEvents.className = "timed-events";
      timedEvents.style.gridRow = String(dayLaneCounts[dayIndex] + 2);
      dayEvents.forEach((event) => {
        const item = document.createElement("div");
        item.className = "event";
        item.textContent = eventLabel(event);
        item.title = event.summary;
        timedEvents.append(item);
      });
      cell.append(timedEvents);
    });

    week.append(eventBarLayer);
    daysContainer.append(week);
  }
}

async function loadCalendar() {
  const requestId = ++calendarRequestId;
  const range = visibleCalendarRange(displayedMonth);
  const query = new URLSearchParams(range);
  statusMessage.classList.remove("error");
  statusMessage.textContent = "Loading calendar…";
  events = [];
  renderCalendar();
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
    if (!response.ok) throw new Error(result.error || "Could not load calendar.");
    events = result.events;
    console.log(`${events.length} events loaded.`);
    statusMessage.textContent = "";
    renderCalendar();
  } catch (error) {
    if (requestId !== calendarRequestId) return;
    events = [];
    statusMessage.textContent = error.message || "Could not load calendar.";
    statusMessage.classList.add("error");
    renderCalendar();
  }
}

renderCalendar();
loadCalendar();
