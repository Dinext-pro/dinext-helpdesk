import { __ } from "@helpdesk/shared/translation";

export { __, translationPlugin } from "@helpdesk/shared/translation";

export function interfaceLocale(language?: string): string {
  const locale = (language || document.documentElement.lang || "en").replaceAll("_", "-");
  try {
    return Intl.getCanonicalLocales(locale)[0] || "en";
  } catch {
    return "en";
  }
}

export function calendarWeekdays(locale = interfaceLocale()): string[] {
  const format = new Intl.DateTimeFormat(locale, {
    weekday: locale.startsWith("ru") ? "short" : "narrow",
    timeZone: "UTC",
  });
  // Both calendar grids start on Sunday, as did January 7, 2024.
  return Array.from({ length: 7 }, (_, day) =>
    format.format(new Date(Date.UTC(2024, 0, 7 + day)))
  );
}

// `translationPlugin` puts `__` on every component instance; type it for templates.
declare module "@vue/runtime-core" {
  interface ComponentCustomProperties {
    __: typeof __;
  }
}
