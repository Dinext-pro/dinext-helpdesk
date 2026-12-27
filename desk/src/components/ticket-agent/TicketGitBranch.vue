<template>
  <Dialog v-model:open="open" :title="__('Create Branch')">
    <form class="space-y-3" data-testid="ticket-git-branch" @submit.prevent="requestPreview">
      <label class="block">
        {{ __("GitLab project") }}
        <select v-model="mapping" name="mapping" class="w-full rounded text-sm"
          :disabled="busy" @change="loadOptions">
          <option v-for="item in panel.branch_mapping_options" :key="item.name" :value="item.name">
            {{ [item.gitlab_instance_host, item.gitlab_project_path].filter(Boolean).join(" / ") || item.name }}
          </option>
        </select>
      </label>
      <label class="block">
        {{ __("Branch naming template") }}
        <input v-model.trim="branchTemplate" name="branch_template" class="w-full rounded text-sm"
          :disabled="busy" @input="preview = ''" />
      </label>
      <label class="block">
        {{ __("Base branch") }}
        <select v-model="base" name="base_branch" class="w-full rounded text-sm"
          :disabled="busy" @change="preview = ''">
          <option v-for="item in branches" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <p v-if="preview" class="break-all">{{ __("Branch preview") }} · {{ preview }}</p>
      <p v-if="error" role="alert" class="text-ink-red-4">{{ error }}</p>
    </form>
    <template #actions>
      <Button :label="__('Preview')" :disabled="busy || !complete" @click="requestPreview" />
      <Button :label="__('Create')" variant="solid" :loading="creating"
        :disabled="busy || !preview" @click="createBranch" />
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { Button, Dialog, call } from "frappe-ui";
import { computed, ref } from "vue";
import { __ } from "@/translation";

type Mapping = { name: string; gitlab_instance_host?: string; gitlab_project_path?: string };
type Panel = {
  default_mapping_name?: string; default_branch_template?: string; default_base_branch?: string;
  available_base_branches?: string[]; branch_preview?: { branch_name: string };
  branch_mapping_options?: Mapping[];
};
const props = defineProps<{ ticket: string; panel: Panel }>();
const emit = defineEmits<{ created: [] }>();
const open = defineModel<boolean>({ required: true });
const mapping = ref(props.panel.default_mapping_name || "");
const branchTemplate = ref(props.panel.default_branch_template || "");
const base = ref(props.panel.default_base_branch || "");
const branches = ref(props.panel.available_base_branches || []);
const preview = ref(props.panel.branch_preview?.branch_name || "");
const loading = ref(false);
const creating = ref(false);
const error = ref("");
const busy = computed(() => loading.value || creating.value);
const complete = computed(() => !!(mapping.value && branchTemplate.value && base.value));
const identity = () => ({ doctype: "HD Ticket", name: props.ticket, mapping_name: mapping.value });
const params = () => ({ ...identity(), branch_template: branchTemplate.value, base_branch: base.value });

async function loadOptions() {
  preview.value = base.value = branchTemplate.value = error.value = "";
  branches.value = [];
  loading.value = true;
  try {
    const options = await call("dinext_git.api.gitlab_branches.options", identity());
    branchTemplate.value = options.branch_template;
    base.value = options.base_branch;
    branches.value = options.available_base_branches;
    preview.value = options.branch_preview?.branch_name || "";
  } catch {
    error.value = __("Unable to load branch options.");
  } finally {
    loading.value = false;
  }
}

async function requestPreview() {
  if (busy.value || !complete.value) return;
  preview.value = error.value = "";
  loading.value = true;
  try {
    const result = await call("dinext_git.api.gitlab_branches.preview", params());
    preview.value = result.branch_name;
  } catch {
    error.value = __("Unable to build branch preview.");
  } finally {
    loading.value = false;
  }
}

async function createBranch() {
  if (busy.value || !preview.value || !complete.value) return;
  error.value = "";
  creating.value = true;
  try {
    await call("dinext_git.api.gitlab_branches.create", params());
    open.value = false;
    emit("created");
  } catch {
    error.value = __("Could not create the branch.");
  } finally {
    creating.value = false;
  }
}
</script>
