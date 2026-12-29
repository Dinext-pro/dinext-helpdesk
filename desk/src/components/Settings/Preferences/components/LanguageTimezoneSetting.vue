<template>
  <div class="flex flex-col gap-6">
    <div class="flex items-center justify-between gap-4">
      <div class="flex flex-col gap-1">
        <span class="text-base-medium text-ink-gray-8">
          {{ __("Language") }}
        </span>
        <span class="text-p-sm text-ink-gray-6">
          {{ __("Change language of the application.") }}
        </span>
      </div>
      <Link
        v-model="language"
        doctype="Language"
        class="w-40"
        side="top"
        align="end"
        :placeholder="__('Select language')"
        hide-clear-button
      />
    </div>
    <div class="flex items-center justify-between gap-4">
      <div class="flex flex-col gap-1">
        <span class="text-base-medium text-ink-gray-8">
          {{ __("Timezone") }}
        </span>
        <span class="text-p-sm text-ink-gray-6">
          {{ __("Change timezone of the application.") }}
        </span>
      </div>
      <TimezoneControl
        v-model="timezone"
        class="w-40"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import Link from "@/components/frappe-ui/Link.vue";
import TimezoneControl from "@/components/TimezoneControl.vue";
import { __ } from "@/translation";

const language = defineModel<string | null>("language");
const timezone = defineModel<string | null>("timezone");
</script>
