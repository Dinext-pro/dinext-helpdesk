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
    <form
      v-if="details.data.can_edit_date"
      class="space-y-1"
      @submit.prevent="saveDate"
    >
      <label class="block">
        {{ __("Expected Resolution Date") }}
        <input
          type="date"
          v-model="expected"
          :disabled="save.loading"
          class="mt-1 w-full rounded border-gray-300"
        />
      </label>
      <button
        v-if="expected !== (details.data.expected || '')"
        class="underline"
        :disabled="save.loading"
      >
        {{ __("Save") }}
      </button>
      <p v-if="save.error" role="alert" class="text-ink-red-4">
        {{ __("Could not save. Reload the ticket and try again.") }}
      </p>
    </form>
    <p v-else-if="details.data.expected" class="text-ink-gray-6">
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
    <details v-if="details.data.git" @toggle="openGit">
      <summary class="cursor-pointer">{{ __("Development") }}</summary>
      <p v-if="git.loading">{{ __("Loading...") }}</p>
      <p v-else-if="git.error" role="alert">
        {{ __("Could not load development activity") }}
      </p>
      <template v-else-if="git.data">
        <p v-if="!artifacts.length">{{ git.data.empty_state_message }}</p>
        <ul class="max-h-56 overflow-y-auto">
          <li v-for="row in artifacts" :key="row.name" class="mt-2 break-words">
            <a
              v-if="/^https?:\/\//i.test(row.web_url)"
              class="underline"
              target="_blank"
              rel="noopener noreferrer"
              :href="row.web_url"
              >{{ row.artifact_name || row.name }}</a
            >
            <span v-else>{{ row.artifact_name || row.name }}</span>
            <p>
              {{ row.artifact_type_label }} · {{ row.artifact_status_label }}
            </p>
          </li>
        </ul>
      </template>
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
import { computed, ref, watch } from "vue";
import { __ } from "@/translation.ts";

const props = defineProps<{ ticket: string; modified?: string }>();
const expected = ref("");
const details = createResource({
  url: "helpdesk.api.ticket.project_context",
  params: { ticket: props.ticket },
  auto: true,
  onSuccess(data) {
    expected.value = data?.expected || "";
  },
});
const save = createResource({
  url: "dinext_projects.helpdesk_migration.project.set_expected_date",
  onSuccess(data) {
    details.setData(data);
    expected.value = data.expected || "";
  },
});
function saveDate() {
  if (save.loading) return;
  save
    .submit({
      ticket: props.ticket,
      previous: details.data.expected || "",
      expected: expected.value,
    })
    .catch(() => {});
}
const git = createResource({
  url: "dinext_git.api.development_panel.get_panel",
});
function openGit(event: Event) {
  if ((event.target as HTMLDetailsElement).open && !git.loading)
    git.fetch({ doctype: "HD Ticket", name: props.ticket }).catch(() => {});
}
const artifacts = computed(() =>
  Object.values<any>(git.data?.grouped_artifacts || {}).flatMap((group) =>
    Object.values<any[]>(group.artifacts_by_type).flat()
  )
);
watch(
  () => props.modified,
  () => details.reload()
);
</script>
