<template>
  <Dialog
    :open="open"
    :title="__('Rate this ticket')"
    :actions="[
      {
        disabled: !preset || options.loading,
        loading: setValue.loading,
        label: __('Send feedback'),
        theme: 'gray',
        variant: 'solid',
        onClick: submitFeedback,
      },
    ]"
    @update:open="$emit('update:open', $event)"
  >
    <template #default>
      <div class="space-y-4 text-base text-ink-gray-7">
        <div class="flex flex-col gap-2">
          <Rating
            v-model="rating"
            :label="__('Select a rating')"
            :max="5"
            size="sm"
            required
            @update:model-value="onSelectRating"
          />
        </div>
        <div v-if="rating && !options.loading && options.data?.length" class="space-y-2">
          <span> {{ __("Pick an option") }} </span>
          <span class="text-ink-red-6"> * </span>
          <div class="flex flex-wrap gap-2">
            <Button
              v-for="o in options.data"
              :key="o.name"
              :label="__(o.label)"
              :aria-pressed="preset === o.name"
              :theme="preset === o.name ? 'blue' : 'gray'"
              variant="subtle"
              @click="preset = o.name"
            />
          </div>
        </div>
        <p v-if="submissionError" class="text-sm text-ink-red-4" role="alert">
          {{ submissionError }}
        </p>
        <div class="space-y-2">
          <span> {{ __("Other") }} </span>
          <FormControl
            v-model="text"
            type="textarea"
            :placeholder="__('Tell us more')"
          />
        </div>
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { createListResource, createResource, Rating } from "frappe-ui";
import { inject, ref, watch } from "vue";
import { ITicket } from "./symbols";
import { __ } from "@/translation";

interface P {
  open: boolean;
}

interface E {
  (event: "update:open", open: boolean): void;
}

const props = defineProps<P>();
const emit = defineEmits<E>();
const ticket = inject(ITicket);
const rating = ref(0);
const text = ref("");
const preset = ref(null);
const submissionError = ref("");
const options = createListResource({
  doctype: "HD Ticket Feedback Option",
  fields: ["name", "label"],
  pageLength: 99999,
});
const setValue = createResource({
  url: "frappe.client.set_value",
  makeParams: (params) => {
    return {
      doctype: "HD Ticket",
      name: ticket.data.name,
      fieldname: params.fieldname,
      value: params.value,
    };
  },
  onSuccess: () => {
    emit("update:open", false);
    ticket.reload();
  },
  onError(error) {
    const message = error?.messages?.[0];
    submissionError.value = message && message !== "Internal Server Error"
      ? __(message)
      : __("Could not submit feedback.");
  },
});
function submitFeedback() {
  if (!preset.value || options.loading || setValue.loading) return;
  submissionError.value = "";
  setValue.submit({
    fieldname: { status: "Closed", feedback: preset.value, feedback_extra: text.value },
  }).catch(() => {});
}
watch(() => props.open, (open) => {
  if (!open) return;
  rating.value = 0;
  preset.value = null;
  text.value = "";
  submissionError.value = "";
});
function onSelectRating(r: number) {
  preset.value = null;
  submissionError.value = "";
  if (!r) return;
  options.update({
    filters: {
      rating: r / 5,
      disabled: 0,
    },
  });
  options.reload().catch(() => {});
}
</script>
