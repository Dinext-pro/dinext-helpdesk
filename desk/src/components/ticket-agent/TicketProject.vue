<template>
  <div v-if="details.data" class="space-y-2 px-4 py-3 text-sm">
    <div class="flex items-center justify-between gap-2">
      <span class="font-medium text-ink-gray-9">{{ details.data.issue }}</span>
      <span v-if="details.data.overdue" class="text-ink-red-4">{{
        __("Overdue")
      }}</span>
    </div>
    <a
      v-if="details.data.project"
      class="block truncate underline"
      :href="'/app/project/' + encodeURIComponent(details.data.project)"
      >{{ __("Project") }} · {{ details.data.project }}</a
    >
    <p v-if="details.data.expected" class="text-ink-gray-6">
      {{ __("Expected Resolution Date") }} · {{ details.data.expected }}
    </p>
    <p v-if="details.data.is_new">{{ __("New") }}</p>
    <p v-if="details.data.groups?.length" class="break-words text-ink-gray-6">
      {{ __("User Groups") }} · {{ details.data.groups.join(", ") }}
    </p>
    <p v-if="details.data.story_points != null">
      {{ __("Story Points") }} · {{ details.data.story_points }}
    </p>
    <ul v-if="details.data.identification?.length">
      <li
        v-for="row in details.data.identification"
        :key="row.name"
        class="break-words"
      >
        {{ row.type }} · {{ row.code }}
      </li>
    </ul>
    <details v-if="details.data.participants?.length">
      <summary class="cursor-pointer">
        {{ __("Participants") }} ({{ details.data.participants.length }})
      </summary>
      <ul>
        <li
          v-for="row in details.data.participants"
          :key="row.name"
          class="mt-2 break-words"
        >
          {{ row.role }} · {{ row.participant }}
        </li>
      </ul>
    </details>
    <details v-if="details.data.estimations?.length">
      <summary class="cursor-pointer">
        {{ __("Estimates") }} ({{ details.data.estimations.length }})
      </summary>
      <ul>
        <li
          v-for="row in details.data.estimations"
          :key="row.name"
          class="mt-2 break-words"
        >
          <p>{{ row.role }} · {{ row.grade }} · {{ row.status }}</p>
          <p class="text-xs text-ink-gray-6">
            {{ row.category }} {{ row.task }}
          </p>
        </li>
      </ul>
    </details>
    <details v-if="details.data.tasks?.length">
      <summary class="cursor-pointer">
        {{ __("Tasks") }} ({{ details.data.tasks.length }})
      </summary>
      <ul class="max-h-56 overflow-y-auto">
        <li v-for="task in details.data.tasks" :key="task.name" class="mt-2">
          <a
            class="block truncate underline"
            :href="'/app/task/' + encodeURIComponent(task.name)"
          >
            {{ task.subject || task.name }}
          </a>
          <span class="text-xs text-ink-gray-6">{{ __(task.status) }}</span>
        </li>
      </ul>
    </details>
  </div>
</template>

<script setup lang="ts">
import { createResource } from "frappe-ui";
import { watch } from "vue";
import { __ } from "@/translation.ts";

const props = defineProps<{ ticket: string; modified?: string }>();
const details = createResource({
  url: "helpdesk.api.ticket.project_context",
  params: { ticket: props.ticket },
  auto: true,
});
watch(
  () => props.modified,
  () => details.reload()
);
</script>
