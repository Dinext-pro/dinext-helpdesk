<template>
  <div v-if="ticket.data" class="flex flex-col">
    <LayoutHeader>
      <template #left-header>
        <Breadcrumbs :items="breadcrumbs" class="-ms-0.5" />
      </template>
      <template #right-header>
        <Button
          v-if="ticket.data.portal_edit && !revision && !ticket.loading"
          data-testid="issue-edit"
          :label="__('Edit')"
          @click="beginRevision"
        />
        <CustomActions
          v-if="ticket.data._customActions"
          :actions="ticket.data._customActions"
        />
        <Button
          v-if="ticket.data.can_close && !ticket.data.internal_service?.status_locked"
          :label="__('Close')"
          theme="gray"
          variant="solid"
          @click="handleClose()"
        >
          <template #prefix>
            <LucideCheck class="size-4" />
          </template>
        </Button>
      </template>
    </LayoutHeader>
    <section v-if="ticket.data.internal_service" data-testid="internal-service" class="border-b px-5 py-3">
      <strong>{{ ticket.data.internal_service.service }}</strong>
      <p>{{ ticket.data.internal_service.employee_name }}</p>
      <p>{{ ticket.data.internal_service.department }}</p>
    </section>
    <section v-if="revision" data-testid="issue-revision" class="space-y-3 overflow-auto p-5">
      <label v-if="'subject' in revision" class="block">
        {{ __("Subject") }}
        <input v-model="revision.subject" maxlength="140" class="w-full rounded border p-2" />
      </label>
      <label v-if="'priority' in revision" class="block">
        {{ __("Priority") }}
        <select v-model="revision.priority" class="rounded border p-2">
          <option v-for="value in revision.priorities" :key="value">{{ value }}</option>
        </select>
      </label>
      <template v-if="'description' in revision">
        <p class="text-sm">{{ __("Changes to the description appear as a new message.") }}</p>
        <TicketTextEditor
          v-if="revision.attach"
          v-model:content="revision.description"
          v-model:attachments="revisionFiles"
          :expand="true"
          :placeholder="__('Description')"
          :uploadFunction="(file: any, options: any) => track(uploadFunction(file, null, null, true, options))"
        />
        <textarea v-else v-model="revision.description" class="w-full" />
      </template>
      <p v-if="saveRevision.error" class="text-sm text-ink-red-4" role="alert">
        {{ saveRevision.error.messages?.[0] || __("Could not save changes.") }}
      </p>
      <div class="flex justify-end gap-2">
        <Button :disabled="saveRevision.loading || isUploading" @click="cancelRevision">{{ __("Cancel") }}</Button>
        <Button data-testid="issue-save" variant="solid" :loading="saveRevision.loading"
          :disabled="isUploading" @click="submitRevision">{{ __("Save") }}</Button>
      </div>
    </section>
    <div v-show="!revision" class="flex overflow-hidden h-full w-full">
      <!-- Main Ticket Comm -->
      <section class="flex flex-col flex-1 w-full md:max-w-[calc(100%-382px)]">
        <div
          class="px-6 md:px-10 mt-6"
          v-if="outsideHourSettings.data?.show && !isDismissed"
        >
          <Alert
            v-if="outsideHourSettings.data?.show"
            :title="outsideHourSettings.data?.msg"
            theme="amber"
            dismissible
            class="text-p-sm [&_.size-4]:relative [&>.size-4]:top-[3.5px] [&_button>:first-child]:top-[2.25px] border border-outline-amber-2"
            @dismiss="dismissBanner"
          >
          </Alert>
        </div>
        <!-- Mobile: Activity / Details tabs -->
        <Tabs
          v-if="isMobileView"
          v-model="activeTab"
          :tabs="tabs"
          size="md"
          class="flex-1 overflow-hidden [&_[role='tablist']]:px-3 [&_[role='tablist']]:py-1.5 [&_[role='tabpanel'][data-state='active']]:flex-1 [&_[role='tabpanel'][data-state='active']]:flex [&_[role='tabpanel'][data-state='active']]:flex-col [&_[role='tabpanel'][data-state='active']]:overflow-auto [&_[role='tabpanel'][data-state='active']]:min-h-0"
        >
          <template #tab-panel="{ tab }">
            <template v-if="tab.value === 'details'">
              <TicketCustomerTemplateFields />
              <TicketFeedbackSummary
                v-if="ticket.data.feedback_rating"
                :ticket="ticket.data"
                class="pt-3"
              />
            </template>
            <TicketConversation v-else :show-header="false" class="grow" />
          </template>
        </Tabs>

        <!-- Desktop: conversation -->
        <TicketConversation v-else class="grow" />

        <div
          v-if="!isMobileView || activeTab === 'activity'"
          class="w-full p-5"
          @keydown.ctrl.enter.capture.stop="sendEmail"
          @keydown.meta.enter.capture.stop="sendEmail"
        >
          <TicketTextEditor
            v-if="showEditor"
            ref="editor"
            v-model:attachments="attachments"
            v-model:content="editorContent"
            v-model:expand="isExpanded"
            :placeholder="__('Type a message')"
            autofocus
            @clear="() => (isExpanded = false)"
            :uploadFunction="
              (file: any, options: any) =>
                track(
                  uploadFunction(file, 'HD Ticket', props.ticketId, true, options)
                )
            "
          >
            <template #bottom-right>
              <!-- A disabled button fires no pointer events, so the span carries
                   the hover for the tooltip -->
              <Tooltip
                :text="isUploading ? __('Please wait, media is uploading') : ''"
              >
                <span class="inline-flex">
                  <Button
                    :label="__('Send')"
                    theme="gray"
                    variant="solid"
                    :disabled="!canSend"
                    :loading="send.loading"
                    @click="sendEmail"
                  />
                </span>
              </Tooltip>
            </template>
          </TicketTextEditor>
        </div>
      </section>
      <!-- Ticket Sidebar only for desktop view-->
      <TicketCustomerSidebar v-if="!isMobileView" @open="isExpanded = true" />
    </div>
    <TicketFeedback v-model:open="showFeedbackDialog" />
  </div>
</template>

<script setup lang="ts">
import { LayoutHeader } from "@/components";
import TicketCustomerSidebar from "@/components/ticket/TicketCustomerSidebar.vue";
import TicketFeedbackSummary from "@/components/ticket/TicketFeedback.vue";
import {
  createToast,
  setupCustomizations,
} from "@/composables/formCustomisation";
import { useActiveViewers, useTicketReconnect } from "@/composables/realtime";
import { useScreenSize } from "@/composables/screen";
import { useConfigStore } from "@/stores/config";
import { globalStore } from "@/stores/globalStore";
import { useTicketStatusStore } from "@/stores/ticketStatus";
import { __ } from "@/translation";
import { useUploadTracker } from "@/composables/useUploadTracker";
import { isContentEmpty, uploadFunction } from "@/utils";
import CustomActions from "@helpdesk/shared/CustomActions.vue";
import LucideWarning from "~icons/lucide/triangle-alert";
import { ActivityIcon, DetailsIcon } from "@/components/icons";
import {
  Alert,
  Breadcrumbs,
  Button,
  call,
  createResource,
  Tabs,
  toast,
  Tooltip,
  type FrappeResourceError,
} from "frappe-ui";
import {
  computed,
  defineAsyncComponent,
  onMounted,
  onUnmounted,
  provide,
  ref,
} from "vue";
import { useRoute, useRouter } from "vue-router";
import { ITicket } from "./symbols";
import TicketConversation from "./TicketConversation.vue";
import TicketCustomerTemplateFields from "./TicketCustomerTemplateFields.vue";
import TicketFeedback from "./TicketFeedback.vue";
const TicketTextEditor = defineAsyncComponent(
  () => import("./TicketTextEditor.vue")
);

interface P {
  ticketId: string;
}
const router = useRouter();
const route = useRoute();
const props = defineProps<P>();

const { getStatus } = useTicketStatusStore();

const ticket = createResource({
  url: "helpdesk.helpdesk.doctype.hd_ticket.api.get_one",
  cache: ["Ticket", props.ticketId],
  params: {
    name: props.ticketId,
  },
  auto: true,
  onSuccess: (data) => {
    data.status = getStatus(data.status)?.label_customer;
    setupCustomizations(ticket, {
      doc: data,
      call,
      router,
      toast,
      $dialog,
      updateField,
      createToast,
    });
  },
  onError: (err: FrappeResourceError) => {
    if (err.exc_type === "DoesNotExistError") {
      toast.error(__("Ticket not found."));
    } else {
      toast.error(err.messages?.[0] || __("Could not load the ticket."));
    }
    router.replace("/my-tickets");
  },
});

provide(ITicket, ticket);

const revision = ref(null);
const revisionFiles = ref([]);
function beginRevision() {
  revisionFiles.value = [];
  const initial = ticket.data.portal_edit;
  revision.value = { ...initial, initial, name: props.ticketId };
}

function submitRevision() {
  const draft = revision.value;
  if (!draft || saveRevision.loading) return;
  const changes = {};
  for (const field of ["subject", "priority", "description"]) {
    if (draft[field] !== draft.initial[field]) changes[field] = draft[field];
  }
  saveRevision.submit({
    name: draft.name,
    previous: draft.previous,
    changes,
    attachments: revisionFiles.value.map(({ name }) => ({ name })),
  }).catch(() => {});
}

function cancelRevision() {
  const conflict = saveRevision.error?.exc_type === "TimestampMismatchError";
  revision.value = null;
  saveRevision.reset();
  if (conflict) ticket.reload().catch(() => {});
}

const saveRevision = createResource({
  url: "helpdesk.issue_migration.portal_edit.save",
  onSuccess() {
    revision.value = null;
    ticket.reload().catch(() => {});
  },
  onError: () => {}, // The editor shows the resource error next to the draft.
});
const { isUploading, track } = useUploadTracker();

// Read off the content model, not the editor ref: the ref is empty on the first
// render, which let the button paint enabled before flipping to disabled
const canSend = computed(
  () =>
    !isContentEmpty(editorContent.value) && !send.loading && !isUploading.value
);
const editor = ref(null);
const editorContent = ref("");
const attachments = ref([]);
const showFeedbackDialog = ref(false);
const isExpanded = ref(false);

const { isMobileView } = useScreenSize();
const { $dialog, $socket } = globalStore();
const isDismissed = ref(false);

const activeTab = ref("activity");
const tabs = computed(() => [
  { value: "activity", label: __("Activity"), iconLeft: ActivityIcon },
  { value: "details", label: __("Details"), iconLeft: DetailsIcon },
]);

function getTodayKey() {
  return new Date().toISOString().split("T")[0];
}

function dismissBanner() {
  try {
    const todayKey = getTodayKey();
    localStorage.setItem(`dismissBanner_${props.ticketId}_${todayKey}`, "true");
    isDismissed.value = true;
  } catch (error) {
    console.error("Error saving banner dismissal:", error);
  }
}

onMounted(() => {
  try {
    const todayKey = getTodayKey();
    const dismissed = localStorage.getItem(
      `dismissBanner_${props.ticketId}_${todayKey}`
    );
    isDismissed.value = dismissed === "true";
    cleanupOldBannerDismissals();
  } catch (error) {
    console.error("Error reading banner dismissal:", error);
  }
});

// Clean up old banner dismissal localStorage keys
const cleanupOldBannerDismissals = () => {
  const CLEANUP_KEY = "lastBannerCleanup";
  const ONE_WEEK_MS = 7 * 24 * 60 * 60 * 1000;

  try {
    const lastCleanup = localStorage.getItem(CLEANUP_KEY);
    const now = Date.now();

    if (lastCleanup && now - parseInt(lastCleanup) < ONE_WEEK_MS) {
      return;
    }

    // Find and remove all dismissBanner keys
    const keysToRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.startsWith("dismissBanner_")) {
        keysToRemove.push(key);
      }
    }

    // Remove the keys
    keysToRemove.forEach((key) => localStorage.removeItem(key));

    // Update last cleanup timestamp
    localStorage.setItem(CLEANUP_KEY, now.toString());
  } catch (error) {
    console.error("Error cleaning up banner dismissals:", error);
  }
};

const outsideHourSettings = createResource({
  url: "helpdesk.helpdesk.doctype.hd_ticket.api.show_outside_hours_banner",
  cache: ["OutsideHourBanner", props.ticketId],
  params: {
    ticket_name: props.ticketId,
  },
  auto: true,
});

const send = createResource({
  url: "run_doc_method",
  debounce: 300,
  makeParams: () => ({
    dt: "HD Ticket",
    dn: props.ticketId,
    method: "create_communication_via_contact",
    args: {
      message: editorContent.value,
      attachments: attachments.value,
    },
  }),
  onSuccess: () => {
    editor.value.editor.commands.clearContent(true);
    attachments.value = [];
    isExpanded.value = false;
    ticket.reload();
  },
});

function updateField(name, value, callback = () => {}) {
  updateTicket(name, value);
  callback();
}

function sendEmail() {
  // The keyboard shortcut reaches here without passing the disabled button
  if (!canSend.value) return;
  send.submit();
}

function updateTicket(fieldname: string, value: string) {
  createResource({
    url: "frappe.client.set_value",
    params: {
      doctype: "HD Ticket",
      name: props.ticketId,
      fieldname,
      value,
    },
    auto: true,
    onSuccess: () => {
      ticket.reload();
      toast.success(__("Ticket updated succesfully."));
    },
  });
}

function handleClose() {
  if (showFeedback.value) {
    showFeedbackDialog.value = true;
  } else {
    showConfirmationDialog();
  }
}

function showConfirmationDialog() {
  $dialog({
    title: __("Close Ticket"),
    message: __("Are you sure you want to close this ticket?"),
    actions: [
      {
        label: __("Confirm"),
        variant: "solid",
        onClick({ close }: { close: () => void }) {
          setValue.submit({ fieldname: "status", value: "Closed" })
            .then(() => {
              toast.success(__("Ticket closed successfully."));
              close();
            })
            .catch(error => {
              const message = error?.messages?.[0];
              toast.error(message && message !== "Internal Server Error"
                ? __(message)
                : __("Could not close ticket."));
            });
        },
      },
    ],
  });
}

const setValue = createResource({
  url: "frappe.client.set_value",
  makeParams: (params) => {
    return {
      doctype: "HD Ticket",
      name: props.ticketId,
      fieldname: params.fieldname,
      value: params.value,
    };
  },
  onSuccess: () => {
    showFeedbackDialog.value = false;
    ticket.reload();
  },
});

const breadcrumbs = computed(() => {
  const query = route.query.dinext_form ? {
    dinext_form: route.query.dinext_form, issue_search: route.query.issue_search,
  } : undefined;
  let items = [{ label: __("Tickets"), route: { name: "TicketsCustomer", ...(query && { query }) } }];
  items.push({
    label: ticket.data?.subject,
    route: { name: "TicketCustomer" },
  });
  return items;
});

const showEditor = computed(() => ticket.data.status !== "Closed");

// this handles whether the ticket was raised and then was closed without any reply from the agent.
const { isFeedbackMandatory } = useConfigStore();
const showFeedback = computed(() => {
  const hasAgentCommunication = ticket.data?.communications?.some(
    (c) => c.sent_or_received === "Sent"
  );
  return hasAgentCommunication && isFeedbackMandatory;
});
const { startViewing, stopViewing } = useActiveViewers(props.ticketId);

function onTicketUpdate({ ticket_id }: { ticket_id: string }) {
  if (ticket_id == props.ticketId) ticket.reload();
}

useTicketReconnect(() => ticket.reload());

onMounted(() => {
  startViewing(props.ticketId);
  document.title = props.ticketId;

  $socket.on("helpdesk:ticket-update", onTicketUpdate);
});

onUnmounted(() => {
  stopViewing(props.ticketId);
  document.title = "Helpdesk";
  $socket.off("helpdesk:ticket-update", onTicketUpdate);
});
</script>
