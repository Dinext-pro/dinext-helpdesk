<template>
  <details v-if="data.estimations?.length || data.can_edit_estimates" data-testid="ticket-estimates">
    <summary class="cursor-pointer">{{ __("Estimates") }} ({{ data.estimations.length }})</summary>
    <ul class="divide-y">
      <li v-for="row in data.estimations" :key="row.name" class="break-words py-2">
        <p>{{ row.role }} · {{ row.grade }} · {{ row.status }}</p>
        <p class="text-xs text-ink-gray-6">{{ row.category }} {{ row.task }}</p>
        <div v-if="data.can_edit_estimates && !row.locked && !draft" class="mt-1 flex gap-3">
          <button class="underline" @click="edit(row)">{{ __("Edit") }}</button>
          <button v-if="row.removable" class="text-ink-red-4" @click="remove(row)">
            {{ __("Delete") }}
          </button>
        </div>
      </li>
    </ul>
    <button v-if="data.can_edit_estimates && !draft" class="underline" @click="edit()">
      {{ __("Add Estimate") }}
    </button>
    <form v-if="draft && data.can_edit_estimates" class="mt-2 space-y-2" @submit.prevent="submit(draft)">
      <label class="block">{{ __("Project Role") }}
        <select v-model="draft.role" required name="role" class="w-full rounded text-sm">
          <option value="" disabled>{{ __("Select a role") }}</option>
          <option v-for="role in data.roles" :key="role" :value="role">{{ role }}</option>
        </select>
      </label>
      <label class="block">{{ __("Task") }}
        <select v-model="draft.task" name="task" class="w-full rounded text-sm">
          <option value="">{{ __("Linked task") }}</option>
          <option v-for="task in data.tasks" :key="task.name" :value="task.name">{{ task.subject }} · {{ task.name }}</option>
        </select>
      </label>
      <label class="block">{{ __("Category") }}
        <select v-model="draft.category" required name="category" class="w-full rounded text-sm">
          <option v-for="category in data.estimate_categories" :key="category">{{ category }}</option>
        </select>
      </label>
      <label class="block">{{ __("Grade") }}
        <input v-model.number="draft.grade" name="grade" type="number" required min="0" step="any" class="w-full rounded text-sm" />
      </label>
      <label class="block">{{ __("Status") }}
        <select v-model="draft.status" required name="status" class="w-full rounded text-sm">
          <option v-for="status in data.estimate_statuses" :key="status">{{ status }}</option>
        </select>
      </label>
      <div class="flex gap-3">
        <button type="submit" class="underline" :disabled="save.loading">{{ __("Save") }}</button>
        <button type="button" :disabled="save.loading" @click="draft = null">{{ __("Cancel") }}</button>
      </div>
    </form>
    <p v-if="save.error" role="alert" class="text-ink-red-4">{{ __("Could not save. Reload the ticket and try again.") }}</p>
  </details>
</template>

<script setup lang="ts">
import { createResource } from "frappe-ui";
import { ref } from "vue";
import { __ } from "@/translation";

type Estimate = {
  name?: string;
  role: string;
  grade: number;
  status: string;
  task: string;
  category: string;
  locked?: boolean;
  removable?: boolean;
};

const props = defineProps<{ ticket: string; data: {
  estimations: Estimate[];
  roles: string[];
  tasks?: {name: string; subject: string}[];
  can_edit_estimates: boolean;
  estimate_version: string;
  estimate_categories: string[];
  estimate_statuses: string[];
} }>();
const emit = defineEmits(["updated"]);
const draft = ref<Estimate | null>(null);
let version: string;
const save = createResource({
  url: "dinext_projects.helpdesk_migration.estimates.change",
  onSuccess(data) {
    draft.value = null;
    emit("updated", data);
  },
});
function edit(row?: Estimate) {
  version = props.data.estimate_version;
  draft.value = {
    name: row?.name, role: row?.role || "", grade: row?.grade || 0, task: row?.task || "",
    category: row?.category || props.data.estimate_categories[0],
    status: row?.status || props.data.estimate_statuses[0],
  };
}
function remove(row: Estimate) {
  if (!window.confirm(__("Delete this estimate?"))) return;
  version = props.data.estimate_version;
  submit({ name: row.name, remove: true });
}
function submit(values: Estimate | {name?: string; remove: true}) {
  if (save.loading) return;
  save.submit({ ticket: props.ticket, version, values: JSON.stringify(values) }).catch(() => {});
}
</script>
