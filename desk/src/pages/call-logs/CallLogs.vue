<template>
  <div class="flex flex-col">
    <LayoutHeader>
      <template #left-header>
        <div class="text-lg-medium text-ink-gray-9">{{ __('Call Logs') }}</div>
      </template>
      <template #right-header>
        <Button
          v-if="auth.canCreateCallLog"
          :label="__('New Call Log')"
          theme="gray"
          variant="solid"
          @click="newCallLog"
          icon-left="lucide-plus"
        />
      </template>
    </LayoutHeader>
    <ListViewBuilder
      v-if="auth.canReadCallLogs"
      ref="listViewRef"
      :options="options"
      @row-click="openCallLog"
    />
    <p v-else class="p-6 text-ink-gray-7" role="status">
      {{ __("You do not have access to call logs.") }}
    </p>
    <CallLogDetailModal
      v-model="showCallLogDetailModal"
      v-model:callLogModal="showCallLogModal"
      :callLogId="callLogId"
    />
    <CallLogModal
      v-model="showCallLogModal"
      :callLogId="callLogId"
      @after-insert="
        () => {
          listViewRef?.reload();
        }
      "
    />
  </div>
</template>

<script setup lang="ts">
import Icon from "@helpdesk/shared/Icon.vue";
import LayoutHeader from "@/components/LayoutHeader.vue";
import ListViewBuilder from "@/components/ListViewBuilder.vue";
import { useAuthStore } from "@/stores/auth";
import { __ } from "@/translation";
import { Avatar, Badge, Button, usePageMeta } from "frappe-ui";
import { computed, h, ref } from "vue";
import CallLogDetailModal from "./CallLogDetailModal.vue";
import CallLogModal from "./CallLogModal.vue";
import { statusColorMap, statusLabelMap } from "./utils";
import { PhoneIcon } from "@/components/icons";

const auth = useAuthStore();
const showCallLogModal = ref(false);
const showCallLogDetailModal = ref(false);
const callLogId = ref("");

const listViewRef = ref(null);

const options = computed(() => {
  return {
    doctype: "TP Call Log",
    selectable: true,
    showSelectBanner: true,
    emptyState: {
      title: __("No Call Logs Found"),
      icon: PhoneIcon,
    },
    columnConfig: {
      caller: {
        prefix: ({ row }) => {
          return h(Avatar, {
            shape: "circle",
            image: row._caller?.image,
            label: row._caller?.label || __("Unknown"),
            size: "sm",
          });
        },
        custom: ({ row }) => {
          return h("span", row._caller?.label || __("Unknown"));
        },
      },
      receiver: {
        prefix: ({ row }) => {
          return h(Avatar, {
            shape: "circle",
            image: row._receiver?.image,
            label: row._receiver?.label || __("Unknown"),
            size: "sm",
          });
        },
        custom: ({ row }) => {
          return h("span", row._receiver?.label || __("Unknown"));
        },
      },
      type: {
        prefix: ({ row }) => {
          let icon =
            row.type === "Incoming"
              ? "lucide-phone-incoming"
              : "lucide-phone-outgoing";
          return h(Icon, {
            icon,
            class: ["size-3 shrink-0"],
          });
        },
      },
      status: {
        custom: ({ row }) => {
          return h(Badge, {
            label: __(statusLabelMap[row.status] || row.status || "Unknown"),
            variant: "subtle",
            theme: statusColorMap[row.status],
          });
        },
      },
      duration: {
        prefix: () => {
          return h(Icon, {
            icon: "lucide-clock",
            class: ["size-3 shrink-0"],
          });
        },
        custom: ({ row }) => {
          return h("span", __("{0} s", [row.duration || 0]));
        },
      },
    },
  };
});

const newCallLog = () => {
  callLogId.value = "";
  showCallLogModal.value = true;
};

function openCallLog(id: string): void {
  callLogId.value = id;
  showCallLogDetailModal.value = true;
}

usePageMeta(() => {
  return {
    title: __("Call Logs"),
  };
});
</script>
