// Translate the labels that the shared Frappe onboarding components hardcode.
// Keep their behavior and styling and apply this transform only in the Helpdesk build.
const translate = "translateOnboarding";
const label = (message) => `${translate}('${message}')`;
const attribute = (name, text, message = text) =>
  [`${name}="${text}"`, `:${name}="${label(message)}"`];

const replacements = {
  "GettingStartedBanner.vue": [
    attribute("aria-label", "Getting started", "Getting Started"),
    ['"Getting started"', label("Getting Started")],
    ['`${stepsCompleted}/${totalSteps} steps`', `${translate}('{0}/{1} steps', [stepsCompleted, totalSteps])`],
    ['"You are all set"', label("You are all set")],
    ['"All steps are completed successfully"', label("All steps are completed successfully")],
    ["'Start now'", label("Start now")],
    ["'Continue'", label("Continue")],
  ],
  "HelpModal.vue": [
    attribute("aria-label", "More options"),
    attribute("aria-label", "Close"),
    ["'Maximize'", label("Maximize")],
    ["'Minimize'", label("Minimize")],
    ['"Getting started"', label("Getting Started")],
    ['"Help center"', label("Help center")],
    ['"Help centre"', label("Help center")],
    ['"Reset onboarding steps"', label("Reset onboarding steps")],
  ],
  "OnboardingSteps.vue": [
    ['"Welcome to " + title', `${translate}('Welcome to {0}', [title])`],
    ['`${stepsCompleted}/${totalSteps} steps completed`',
      `${translate}('{0}/{1} steps completed', [stepsCompleted, totalSteps])`],
    ['`${completedPercentage}% completed`', `${translate}('{0}% completed', [completedPercentage])`],
    ["'Reset all'", label("Reset all")],
    ["'Skip all'", label("Skip all")],
    ["'Skip'", label("Skip")],
    ["'Reset'", label("Reset")],
    ['`You need to complete "${dependsOnStep.title}" first.`',
      `${translate}('Complete {0} first.', [dependsOnStep.title])`],
  ],
  "HelpCenter.vue": [
    ["'Search articles...'", label("Search articles...")],
    ["<div>All articles</div>", `<div>{{ ${label("All articles")} }}</div>`],
    attribute("aria-label", "Open docs"),
  ],
};

export default function localizeOnboarding() {
  return {
    name: "helpdesk-onboarding-localization",
    enforce: "pre",
    transform(source, id) {
      const file = id.match(/\/ui\/src\/components\/Onboarding\/([^/?]+\.vue)$/)?.[1];
      if (!file || !replacements[file]) return;

      let code = source;
      for (const [original, translation] of replacements[file]) {
        code = code.replaceAll(original, translation);
      }
      if (code === source) return;
      return {
        code: code.replace('<script setup lang="ts">',
          '<script setup lang="ts">\nimport { __ as translateOnboarding } from "@/translation";'),
        map: null,
      };
    },
  };
}
