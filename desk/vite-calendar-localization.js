// Localize the pinned Frappe UI calendar inside the Helpdesk build.
const attribute = (name, text, key = text) => [
  `${name}="${text}"`,
  `:${name}="translateCalendar('${key}')"`,
];

const panelLabels = [
  attribute("label", "previous", "Previous month"),
  attribute("label", "next", "Next month"),
  attribute("label", "cycle-calendar-view", "Select month and year"),
  attribute("aria-label", "Calendar dates"),
  attribute("aria-label", "Select month and year"),
  attribute("aria-label", "Select year"),
  attribute("aria-label", "Select month"),
  [':label="todayLabel"', ':label="translateCalendar(todayLabel)"'],
  ["{{ months[currentMonth] }}", "{{ calendarMonth(currentMonth) }}"],
  ["{{ m }}", "{{ calendarMonth(i) }}"],
  ["in WEEKDAYS", "in weekdayLabels"],
  ["' (Today)'", "` (${translateCalendar('Today')})`"],
];

const calendarFormat = `
const calendarLocale = interfaceLocale();
const monthFormat = new Intl.DateTimeFormat(calendarLocale, { month: "short", timeZone: "UTC" });
const weekdayLabels = calendarWeekdays(calendarLocale);
const calendarMonth = (index: number) => monthFormat.format(new Date(Date.UTC(2024, index, 1)));
`;

export default function localizeCalendar() {
  return {
    name: "helpdesk-calendar-localization",
    enforce: "pre",
    transform(source, id) {
      const file = id.match(/\/frappe-ui\/src\/components\/DatePicker\/(CalendarPanel|DatePicker|DateRangePicker|DateTimePicker)\.vue$/)?.[1];
      if (!file) return;

      const panel = file === "CalendarPanel";
      const replacements = panel ? panelLabels : [attribute("aria-label", "Shortcuts")];
      let code = source;
      for (const [original, localized] of replacements) {
        code = code.replaceAll(original, localized);
      }
      if (code === source) return;
      const imports = panel
        ? "__ as translateCalendar, calendarWeekdays, interfaceLocale"
        : "__ as translateCalendar";
      return {
        code: code.replace('<script setup lang="ts">',
          `<script setup lang="ts">\nimport { ${imports} } from "@/translation";\n${panel ? calendarFormat : ""}`),
        map: null,
      };
    },
  };
}
