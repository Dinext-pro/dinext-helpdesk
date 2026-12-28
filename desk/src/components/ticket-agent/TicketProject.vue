<template>
  <div v-if="details.data" class="space-y-2 px-4 py-3 text-sm">
    <section v-if="details.data.internal_service" data-testid="internal-service">
      <strong>{{ details.data.internal_service.service }}</strong>
      <p>{{ details.data.internal_service.employee_name }}</p>
      <p>{{ details.data.internal_service.department }}</p>
    </section>
    <div class="flex items-center justify-between gap-2">
      <span class="font-medium text-ink-gray-9">{{ details.data.issue }}</span>
      <span v-if="details.data.overdue" class="text-ink-red-4">{{
        __("Overdue")
      }}</span>
    </div>
    <details v-if="details.data.project || details.data.reference || details.data.can_link_project" open data-testid="ticket-reference">
      <summary class="cursor-pointer font-medium">{{ __("Reference") }}</summary>
      <a v-if="details.data.project" class="block truncate underline"
        :href="'/app/project/' + encodeURIComponent(details.data.project)"
      >{{ __("Project") }} · {{ details.data.project }}</a>
      <form v-if="details.data.can_link_project" class="flex items-end gap-2" @submit.prevent="saveProject">
        <Link v-model="selectedProject" doctype="Project" :label="__('Project')"
          :placeholder="__('Select Project')" />
        <Button type="submit" :label="__('Save')" :loading="projectSave.loading"
          :disabled="!selectedProject" />
      </form>
      <p v-if="projectSave.error" role="alert">{{ __("Could not save changes.") }}</p>
      <p v-if="details.data.reference?.contact">{{ __("Contact") }} · {{ details.data.reference.contact }}</p>
      <p v-if="details.data.reference?.email_account">
        {{ __("Email Account") }} · {{ details.data.reference.email_account }}
      </p>
      <p v-if="details.data.reference?.company">{{ __("Company") }} · {{ details.data.reference.company }}</p>
    </details>
    <details v-if="details.data.response_resolution" data-testid="ticket-response-resolution">
      <summary class="cursor-pointer font-medium">{{ __("Response & Resolution") }}</summary>
      <dl>
        <div v-for="[key, label] in responseFields" :key="key" class="flex justify-between gap-2"
          v-show="details.data.response_resolution[key] != null">
          <dt>{{ __(label) }}</dt>
          <dd>{{ formatResponse(key, details.data.response_resolution[key]) }}</dd>
        </div>
      </dl>
    </details>
    <section v-if="details.data.resolution" class="space-y-2" data-testid="ticket-resolution">
      <div class="flex items-center justify-between gap-2">
        <h3 class="font-medium">{{ __("Resolution Details") }}</h3>
        <Button v-if="details.data.resolution.editable && !resolutionDraft"
          :label="__('Edit Resolution')" @click="editResolution" />
      </div>
      <template v-if="resolutionDraft && details.data.resolution.editable">
        <CompactEditor v-model="resolutionDraft.value" min-height="min-h-20"
          :placeholder="__('Resolution Details')" />
        <div class="flex gap-2">
          <Button :label="__('Save Resolution')" variant="solid"
            :loading="resolutionSave.loading" @click="saveResolution" />
          <Button :label="__('Cancel')" :disabled="resolutionSave.loading"
            @click="cancelResolution" />
        </div>
        <p v-if="resolutionSave.error" class="text-ink-red-4" role="alert">
          {{ __("Could not save. Reload the ticket and try again.") }}
        </p>
      </template>
      <div v-else class="prose prose-sm max-w-none break-words"
        v-html="details.data.resolution.value" />
    </section>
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
    <label v-if="details.data.can_edit_story" class="block">
      {{ __("Story Points") }}
      <select
        name="custom_story_point"
        class="w-full rounded text-sm"
        :value="details.data.story_points || ''"
        :disabled="work.loading"
        @change="saveWork($event, details.data.story_points || '')"
      >
        <option value="">{{ __("Not set") }}</option>
        <option v-for="name in details.data.story_options" :key="name" :value="name">{{ name }}</option>
      </select>
    </label>
    <p v-else-if="details.data.story_points != null">
      {{ __("Story Points") }} · {{ details.data.story_points }}
    </p>
    <label v-if="details.data.include != null" class="flex items-center gap-2">
      <input
        name="custom_include"
        type="checkbox"
        :checked="!!details.data.include"
        :disabled="!details.data.can_edit_include || work.loading"
        @change="saveWork($event, String(details.data.include))"
      />
      {{ __("Include in Timesheets") }}
    </label>
    <p v-if="work.error" role="alert" class="text-ink-red-4">
      {{ __("Could not save. Reload the ticket and try again.") }}
    </p>
    <TicketIssueDetails :ticket="ticket" :data="details.data" @updated="details.setData($event)" />
    <TicketEstimates :ticket="ticket" :data="details.data" @updated="details.setData($event)" />
    <details v-if="details.data.git" @toggle="openGit">
      <summary class="cursor-pointer">{{ __("Development") }}</summary>
      <p v-if="git.loading">{{ __("Loading...") }}</p>
      <p v-else-if="git.error" role="alert">
        {{ __("Could not load development activity") }}
      </p>
      <template v-else-if="git.data">
        <dl v-if="git.data.summary" class="space-y-1" data-testid="ticket-git-summary">
          <div class="flex justify-between gap-2">
            <dt>{{ __("Development status") }}</dt>
            <dd>{{ git.data.summary.development_status_label }}</dd>
          </div>
          <div v-if="git.data.summary.last_pipeline_status" class="flex justify-between gap-2">
            <dt>{{ __("Pipeline") }}</dt>
            <dd>{{ __(git.data.summary.last_pipeline_status) }}</dd>
          </div>
          <div v-if="git.data.summary.last_deployment_status" class="flex justify-between gap-2">
            <dt>{{ __("Deployment") }}</dt>
            <dd>{{ __(git.data.summary.last_deployment_status) }}</dd>
          </div>
          <div v-for="badge in git.data.summary.discrepancy_badges" :key="badge.code">
            <dt class="sr-only">{{ __("Discrepancy") }}</dt>
            <dd class="text-ink-amber-7">{{ __(badge.label) }}</dd>
          </div>
        </dl>
        <Button v-if="git.data.can_create_branch" :label="__('Create Branch')"
          @click="branchDialog = true" />
        <p v-else-if="git.data.branch_error" class="text-ink-gray-6">{{ git.data.branch_error }}</p>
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
    <TicketGitBranch v-if="branchDialog && git.data" v-model="branchDialog"
      :ticket="ticket" :panel="git.data" @created="loadGit" />
    <a
      v-if="details.data.can_plan_workload"
      data-testid="ticket-plan-workload"
      class="block text-sm underline"
      :href="'/app/dinext?dinext_workload_from_ticket=' + encodeURIComponent(ticket)"
      target="_blank"
      rel="noopener noreferrer"
    >{{ __("Plan workload") }}</a>
    <a
      v-if="details.data.can_create_task"
      data-testid="create-issue-task"
      class="block text-sm underline"
      :href="'/app/dinext?dinext_task_from_ticket=' + encodeURIComponent(props.ticket)"
    >{{ __("Create Task") }}</a>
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
import { Button, createResource } from "frappe-ui";
import CompactEditor from "@/components/CompactEditor.vue";
import Link from "@/components/frappe-ui/Link.vue";
import { reloadTicket } from "@/composables/useTicket";
import TicketEstimates from "./TicketEstimates.vue";
import TicketIssueDetails from "./TicketIssueDetails.vue";
import TicketGitBranch from "./TicketGitBranch.vue";
import { computed, ref, watch } from "vue";
import { __ } from "@/translation.ts";

const props = defineProps<{ ticket: string; modified?: string }>();
const responseFields = [
  ["first_responded_on", "First Responded On"],
  ["first_response_time", "First Response Time"],
  ["avg_response_time", "Average Response Time"],
  ["resolution_date", "Resolution Date"],
  ["resolution_time", "Resolution Time"],
  ["user_resolution_time", "User Resolution Time"],
];

function formatResponse(key: string, value: string | number | undefined) {
  if (value == null) return "";
  if (key.endsWith("_time")) return __("{0} seconds", [String(value)]);
  return String(value);
}
const expected = ref("");
const details = createResource({
  url: "helpdesk.api.ticket.project_context",
  params: { ticket: props.ticket },
  auto: true,
  onSuccess(data) {
    expected.value = data?.expected || "";
  },
});
const selectedProject = ref("");
const projectSave = createResource({
  url: "helpdesk.issue_migration.virtual_task.set_project",
  onSuccess() {
    details.reload();
    reloadTicket(props.ticket);
  },
});
function saveProject() {
  projectSave.submit({ ticket: props.ticket, project: selectedProject.value }).catch(() => {});
}
const resolutionDraft = ref<{ value: string; revision: string }>();
const resolutionSave = createResource({
  url: "helpdesk.issue_migration.project.set_resolution",
  onSuccess(data) {
    resolutionDraft.value = undefined;
    details.setData(data);
    reloadTicket(props.ticket);
  },
});
function editResolution() {
  const { value, revision } = details.data.resolution;
  resolutionDraft.value = { value, revision };
}
function saveResolution() {
  if (!resolutionDraft.value || resolutionSave.loading) return;
  resolutionSave.submit({ ticket: props.ticket, ...resolutionDraft.value }).catch(() => {});
}
function cancelResolution() {
  resolutionDraft.value = undefined;
  resolutionSave.reset();
}
const save = createResource({
  url: "helpdesk.issue_migration.project.set_expected_date",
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
const work = createResource({
  url: "helpdesk.issue_migration.project.set_work_field",
  onSuccess(data) {
    details.setData(data);
  },
});
function saveWork(event: Event, previous: string) {
  const el = event.target as HTMLInputElement;
  const checkbox = el.type === "checkbox";
  const value = checkbox ? String(Number(el.checked)) : el.value;
  work.submit({ ticket: props.ticket, field: el.name, value, previous }).catch(() => {
    if (checkbox) el.checked = previous === "1";
    else el.value = previous;
  });
}
const git = createResource({
  url: "helpdesk.issue_migration.git.get_panel",
});
const branchDialog = ref(false);
function loadGit() {
  return git.fetch({ doctype: "HD Ticket", name: props.ticket }).catch(() => {});
}
function openGit(event: Event) {
  if ((event.target as HTMLDetailsElement).open && !git.loading)
    loadGit();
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
