<template>
  <Dialog
    v-model:open="visible"
    :title="__('Overdue Timesheets')"
    :actions="[
      { label: __('Go to Timesheets'), variant: 'solid', onClick: openList },
      { label: __('Remind Me Later'), onClick: snooze },
    ]"
  >
    {{ __('You have {0} overdue timesheets. Complete and submit them for approval.', [count]) }}
  </Dialog>
</template>

<script setup lang="ts">
import { useAuthStore } from "@/stores/auth";
import { call, Dialog } from "frappe-ui";
import { onMounted, ref } from "vue";

const props = defineProps<{ ticket: string }>();
const auth = useAuthStore();
const owner = auth.userId;
const key = `${window.location.host}:${owner}:timesheet-overdue-until`;
const visible = ref(false);
const count = ref(0);
let filters: Record<string, unknown>;

onMounted(async () => {
  if (!owner || Number(localStorage.getItem(key)) > Date.now()) return;
  try {
    const summary = await call("helpdesk.api.ticket.timesheet_reminder", {
      ticket: props.ticket,
    });
    if (!summary?.value || auth.userId !== owner || summary.route_options.timesheet_from !== owner) return;
    filters = summary.route_options;
    count.value = summary.value;
    visible.value = true;
  } catch (error) {
    console.warn("Could not load the timesheet reminder", error);
  }
});

function snooze() {
  localStorage.setItem(key, String(Date.now() + 30 * 60 * 1000));
  visible.value = false;
}

function openList() {
  localStorage.setItem("route_options", JSON.stringify(filters));
  window.location.assign("/app/user-timesheet/view/list");
}
</script>
