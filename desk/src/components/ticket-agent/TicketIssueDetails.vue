<template>
  <details
    v-for="table in tables"
    v-show="data[table]?.length || data.detail_versions?.[table]"
    :key="table"
    :data-testid="'ticket-' + table"
  >
    <summary class="cursor-pointer font-medium">
      {{ __(labels[table]) }} ({{ data[table]?.length || 0 }})
    </summary>
    <ul class="space-y-2">
      <li v-for="row in data[table]" :key="row.name" class="break-words">
        {{ table === "identification" ? row.type : __(row.role) }}
        · {{ row.code || row.participant }}
        <div v-if="data.detail_versions?.[table] && !draft" class="flex gap-3">
          <button type="button" class="underline" @click="begin(table, row)">{{ __("Edit") }}</button>
          <button type="button" class="underline" @click="begin(table, row, true)">{{ __("Delete") }}</button>
        </div>
      </li>
    </ul>
    <button v-if="data.detail_versions?.[table] && !draft" type="button" class="underline"
      @click="begin(table)">{{ __("Add") }}</button>
    <form v-if="draft?.table === table" class="mt-2 space-y-2" @submit.prevent="submit">
      <p v-if="draft.remove">{{ __("Delete this row?") }}</p>
      <template v-else>
        <label v-if="table === 'participants'" class="block">
          {{ __("Role") }}
          <select v-model="draft.role" name="role" class="w-full rounded text-sm" required>
            <option v-for="role in data.participant_roles" :key="role" :value="role">{{ __(role) }}</option>
          </select>
        </label>
        <label class="block">
          {{ __("Type") }}
          <select v-model="draft.type" name="type" class="w-full rounded text-sm" required
            @change="draft.participant = ''">
            <option v-for="kind in typeOptions" :key="kind" :value="kind">{{ __(kind) }}</option>
          </select>
        </label>
        <label v-if="table === 'identification'" class="block">
          {{ __("Code") }}
          <input v-model="draft.code" name="code" class="w-full rounded text-sm" maxlength="140" required />
        </label>
        <Link v-else-if="draft.type" :key="draft.type" v-model="draft.participant"
          :doctype="draft.type" :label="__('Participant')" />
      </template>
      <p v-if="save.error" role="alert">{{ __("Could not save. Reload the ticket and try again.") }}</p>
      <div class="flex gap-3">
        <button type="submit" class="underline" :disabled="save.loading">
          {{ draft.remove ? __("Delete") : __("Save") }}
        </button>
        <button type="button" class="underline" :disabled="save.loading" @click="draft = undefined">{{ __("Cancel") }}</button>
      </div>
    </form>
  </details>
</template>

<script setup lang="ts">
import { createResource } from "frappe-ui";
import { computed, ref } from "vue";
import Link from "@/components/frappe-ui/Link.vue";
import { __ } from "@/translation";

const tables = ["identification", "participants"] as const;
type Table = typeof tables[number];
type Row = { name: string; type: string; code?: string; role?: string; participant?: string };
const labels = { identification: "Identification", participants: "Participants" };
const props = defineProps<{ ticket: string; data: {
  identification?: Row[];
  participants?: Row[];
  detail_versions?: Partial<Record<Table, string>>;
  identification_types?: string[];
  participant_types?: string[];
  participant_roles?: string[];
} }>();
const emit = defineEmits(["updated"]);
const draft = ref<{
  table: Table; name?: string; type: string; code: string; role: string;
  participant: string; remove: boolean; originalType?: string; version?: string;
}>();

const typeOptions = computed(() => {
  const choices = draft.value?.table === "identification"
    ? props.data.identification_types : props.data.participant_types;
  const original = draft.value?.originalType;
  return [...new Set([...(choices || []), ...(original ? [original] : [])])];
});

const save = createResource({
  url: "dinext_projects.helpdesk_migration.issue_details.change",
  onSuccess(data) {
    draft.value = undefined;
    emit("updated", data);
  },
});

function begin(table: Table, row?: Row, remove = false) {
  draft.value = {
    table,
    remove,
    name: row?.name,
    originalType: row?.type,
    version: props.data.detail_versions?.[table],
    type: row?.type || (table === "identification" ? props.data.identification_types?.[0] :
      props.data.participant_types?.[0]) || "",
    code: row?.code || "",
    role: row?.role || props.data.participant_roles?.[0] || "",
    participant: row?.participant || "",
  };
}

function submit() {
  if (!draft.value || save.loading) return;
  const { table, version, name, type, code, role, participant, remove } = draft.value;
  const values = remove ? { name, remove: true } : table === "identification"
    ? { name, type, code } : { name, type, role, participant };
  save.submit({ ticket: props.ticket, table, version, values: JSON.stringify(values) }).catch(() => {});
}
</script>
