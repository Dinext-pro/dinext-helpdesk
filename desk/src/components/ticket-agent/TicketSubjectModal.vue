<template>
  <Dialog v-model:open="showSubjectDialog" :title="__('Rename Subject')">
    <template #default>
      <div class="flex flex-col flex-1 gap-3">
        <div v-if="conflict" data-testid="subject-conflict" role="alert" class="space-y-2">
          <p>{{ __("The subject changed while you were editing.") }}</p>
          <p v-if="ticket.get.loading">{{ __("Loading...") }}</p>
          <template v-else-if="ticket.doc">
            <p>{{ ticket.doc.subject }}</p>
            <Button :label="__('Use current subject')" @click="useCurrent" />
          </template>
        </div>
        <Textarea
          ref="subjectInput"
          v-model="renameSubject"
          size="sm"
          variant="subtle"
          :disabled="false"
          @keydown.ctrl.enter.capture.stop="handleRename"
          @keydown.meta.enter.capture.stop="handleRename"
          maxlength="140"
        />
        <Button
          variant="solid"
          :loading="isLoading"
          :label="
            isMobileView
              ? __('Rename')
              : isMac
              ? __('Rename (⌘ + ⏎)')
              : __('Rename (Ctrl + ⏎)')
          "
          @click="handleRename"
          :disabled="!isDirty || conflict"
        />
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { Textarea } from "frappe-ui";
import { useDevice } from "@/composables";
import { useScreenSize } from "@/composables/screen";
import { TicketSymbol } from "@/types";
import { computed, inject, nextTick, ref, watch } from "vue";

const ticket = inject(TicketSymbol)!;
const { isMac } = useDevice();
const { isMobileView } = useScreenSize();
const showSubjectDialog = defineModel<boolean>({ default: false });
const renameSubject = ref(ticket.value?.doc?.subject || "");
const originalSubject = ref("");
const conflict = ref(false);
function useCurrent() {
  originalSubject.value = ticket.value.doc.subject;
  renameSubject.value = originalSubject.value;
  conflict.value = false;
}
const isLoading = ref(false);
const subjectInput = ref<any>(null);
const isDirty = computed(() => {
  return renameSubject.value !== ticket?.value?.doc?.subject;
});

watch(
  () => showSubjectDialog.value,
  async (val) => {
    if (val) {
      useCurrent();
      await nextTick();
      subjectInput.value?.focus();
    }
  }
);

async function handleRename() {
  if (!isDirty.value || conflict.value || isLoading.value) return;
  isLoading.value = true;
  const changes = {
    subject: renameSubject.value,
    __hd_previous: { subject: originalSubject.value },
  };
  try {
    await ticket.value.setValue.submit(changes);
    showSubjectDialog.value = false;
  } catch (error) {
    // useTicket shows the server message and reloads on a revision mismatch.
    conflict.value = error?.exc_type === "TimestampMismatchError";
  } finally {
    isLoading.value = false;
  }
}
</script>

<style scoped></style>
