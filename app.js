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

function eventsForDay(key) {
  return events.filter((event) => {
    const start = eventDateKey(event.start, event.all_day);
    const end = eventDateKey(event.end, event.all_day);
    return event.all_day ? key >= start && key < end : key >= start && key <= end;
  });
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

  for (let index = 0; index < 42; index += 1) {
    const date = new Date(firstCell);
    date.setDate(firstCell.getDate() + index);
    const key = dateKey(date.getFullYear(), date.getMonth(), date.getDate());
    const cell = document.createElement("div");
    cell.className = "day";
    cell.setAttribute("role", "gridcell");
    if (date.getMonth() !== month) cell.classList.add("outside-month");
    if (date.toDateString() === today.toDateString()) cell.classList.add("today");

    const number = document.createElement("div");
    number.className = "day-number";
    number.textContent = String(date.getDate());
    cell.append(number);

    const dayEvents = eventsForDay(key);
    dayEvents.slice(0, 3).forEach((event) => {
      const item = document.createElement("div");
      item.className = "event";
      item.textContent = eventLabel(event);
      item.title = event.summary;
      cell.append(item);
    });
    if (dayEvents.length > 3) {
      const more = document.createElement("p");
      more.className = "more-events";
      more.textContent = `+${dayEvents.length - 3} more`;
      cell.append(more);
    }
    daysContainer.append(cell);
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
    statusMessage.textContent = `${events.length} events loaded.`;
    renderCalendar();
  } catch (error) {
    if (requestId !== calendarRequestId) return;
    events = [];
    statusMessage.textContent = error.message || "Could not load calendar.";
    statusMessage.classList.add("error");
    renderCalendar();
  }
}

document.querySelector("#previous-month").addEventListener("click", () => {
  displayedMonth = new Date(displayedMonth.getFullYear(), displayedMonth.getMonth() - 1, 1);
  loadCalendar();
});

document.querySelector("#next-month").addEventListener("click", () => {
  displayedMonth = new Date(displayedMonth.getFullYear(), displayedMonth.getMonth() + 1, 1);
  loadCalendar();
});

document.querySelector("#today").addEventListener("click", () => {
  displayedMonth = new Date();
  loadCalendar();
});

renderCalendar();
loadCalendar();
