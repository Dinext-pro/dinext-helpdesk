// Localize the pinned Frappe UI controls inside the Helpdesk build.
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

const ratingLabels = [
  ["`${index} of ${starCount}`", "translateControl('{0} out of {1}', index, starCount)"],
  ["`No rating, out of ${max} stars`", "translateControl('No rating')"],
  ["`${display} of ${max} stars`", "translateControl('{0} out of {1}', display, max)"],
];

export default function localizeControls() {
  return {
    name: "helpdesk-controls-localization",
    enforce: "pre",
    transform(source, id) {
      const file = id.match(/\/frappe-ui\/src\/components\/DatePicker\/(CalendarPanel|DatePicker|DateRangePicker|DateTimePicker)\.vue$/)?.[1];
      const rating = id.endsWith("/frappe-ui/src/components/Rating/Rating.vue");
      const listBanner = id.endsWith("/frappe-ui/experimental/ListView/ListSelectBanner.vue");
      if (!file && !rating && !listBanner) return;

      const panel = file === "CalendarPanel";
      const replacements = listBanner
        ? [["\n              Select all\n", "\n              {{ translateControl('Select all') }}\n"]]
        : rating ? ratingLabels : panel ? panelLabels : [attribute("aria-label", "Shortcuts")];
      let code = source;
      for (const [original, localized] of replacements) {
        code = code.replaceAll(original, localized);
      }
      if (code === source) return;
      const translate = rating || listBanner ? "__ as translateControl" : "__ as translateCalendar";
      const imports = panel ? translate + ", calendarWeekdays, interfaceLocale" : translate;
      const script = listBanner ? "<script setup>" : '<script setup lang="ts">';
      return {
        code: code.replace(script,
          `${script}\nimport { ${imports} } from "@/translation";\n${panel ? calendarFormat : ""}`),
        map: null,
      };
    },
  };
}
