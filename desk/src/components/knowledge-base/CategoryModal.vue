<template>
  <Dialog
    v-model:open="showDialog"
    :title="dialogTitle"
    :actions="getActionButton()"
  >
    <template #default>
      <div class="flex flex-col flex-1 gap-3">
        <textarea
          class="text-base rounded-4 py-1.5 px-2 border border-[--surface-gray-2] bg-surface-gray-2 placeholder-ink-gray-4 hover:border-outline-elevation-2 hover:bg-surface-gray-3 focus:bg-surface-base focus:border-outline-gray-4 focus:shadow-sm focus:ring-0 focus-visible:ring-2 focus-visible:ring-outline-gray-3 text-ink-gray-8 transition-colors w-full block"
          ref="titleRef"
          :placeholder="__('Support Issues')"
          v-model="newTitle"
          :rows="1"
          maxlength="50"
          autofocus
          :aria-invalid="missingTitle || undefined"
          @input="(e: Event) => {
            missingTitle = false;
            const target = e.target as HTMLTextAreaElement;
            target.style.height = `${target.scrollHeight}px`;
          }"
        />
        <p v-if="missingTitle" role="alert" class="text-sm text-ink-red-4">
          {{ __("Title is required") }}
        </p>
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Dialog } from "frappe-ui";
import { ref } from "vue";
import { watch } from "vue";
import { __ } from "@/translation";

const props = defineProps({
  title: {
    type: String,
    default: "",
  },
  edit: {
    type: Boolean,
    default: false,
  },
});

const emit = defineEmits(["update", "create"]);

const showDialog = defineModel<boolean>();
const newTitle = defineModel<string>("title");
const missingTitle = ref(false);
watch(showDialog, () => { missingTitle.value = false; });

const dialogTitle = computed(() =>
  props.edit ? __("Edit Category") : __("Create Category")
);

const titleRef = ref(null);
watch(
  () => titleRef.value,
  (newVal) => {
    if (!newVal) return;
    titleRef.value.style.height =
      newVal.scrollHeight > newVal.clientHeight
        ? newVal.scrollHeight + "px"
        : newVal.scrollHeight + "px";
  }
);

function getActionButton() {
  return [{
    label: props.edit ? __("Save") : __("Create"),
    variant: "solid",
    onClick() {
      if (!newTitle.value?.trim()) {
        missingTitle.value = true;
        titleRef.value?.focus();
        return;
      }
      emit(props.edit ? "update" : "create");
    },
  }];
}
</script>
