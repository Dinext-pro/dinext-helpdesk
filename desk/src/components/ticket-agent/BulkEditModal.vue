<template>
  <Dialog v-model:open="open" :title="__('Edit')">
    <template #default>
      <div class="flex flex-col gap-4">
        <Combobox
          v-model="fieldname"
          :label="__('Field')"
          :options="fieldOptions"
          :placeholder="__('Select a field')"
        />
        <component
          v-if="field"
          :is="getFieldComponent(field.fieldtype)"
          :key="fieldname"
          :field="field"
          :model-value="value"
          @update:model-value="(newValue: any) => (value = newValue)"
        />
      </div>
    </template>
    <template #actions>
      <div class="flex items-center justify-end gap-2">
        <Button :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          :loading="loading"
          :label="__('Update {0} tickets', selections.size)"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { getMeta } from "@/stores/meta";
import { __ } from "@/translation";
import { getFieldComponent } from "@framework/ui/fields";
import { Button, call, Combobox, Dialog, toast } from "frappe-ui";
import { computed, onUnmounted, ref, watch } from "vue";

// Fieldtypes that hold no value, so there is nothing to bulk set.
const NO_VALUE_TYPES = new Set([
  "Section Break",
  "Column Break",
  "Tab Break",
  "Fold",
  "Heading",
  "HTML",
  "Image",
  "Button",
  "Table",
  "Table MultiSelect",
  "Read Only",
]);

const open = defineModel<boolean>();

const props = defineProps<{
  selections: Set<string>;
}>();
const emit = defineEmits<{
  (e: "success"): void;
}>();

const { getFields } = getMeta("HD Ticket");

const fieldname = ref<string | null>(null);
const value = ref<any>(null);
const loading = ref(false);

const pendingToasts = new Set<string | number>();
let mounted = true;

const editableFields = computed(() =>
  getFields().filter(
    (field: any) =>
      field.fieldname &&
      !NO_VALUE_TYPES.has(field.fieldtype) &&
      !field.hidden &&
      !field.read_only &&
      !field.is_virtual
  )
);

const fieldOptions = computed(() =>
  editableFields.value
    .map((field: any) => ({ label: __(field.label), value: field.fieldname }))
    .sort((a, b) => a.label.localeCompare(b.label))
);

const selectedField = computed(
  () =>
    editableFields.value.find((f: any) => f.fieldname === fieldname.value) ??
    null
);

// Its own label would repeat the Combobox; the default placeholder is the raw doctype.
const field = computed(
  () =>
    selectedField.value && {
      ...selectedField.value,
      label: __("Value"),
      placeholder: __("Select {0}", __(selectedField.value.label)),
    }
);

async function submit() {
  if (!fieldname.value) {
    toast.error(__("Select a field"));
    return;
  }
  // Blanking a mandatory field fails `doc.save()` on every ticket.
  if (selectedField.value.reqd && (value.value ?? "") === "") {
    toast.error(__("{0} is required", __(selectedField.value.label)));
    return;
  }

  const tickets = Array.from(props.selections);
  loading.value = true;
  try {
    const result = await call("helpdesk.api.ticket.bulk_edit", {
      ticket_ids: tickets,
      data: { [fieldname.value]: value.value ?? null },
    });
    if (!mounted) return;
    open.value = false;
    if (result.job_id) {
      void reportBackgroundResult(result.job_id, tickets.length);
    } else {
      showResult(result.failed, tickets.length);
      emit("success");
    }
  } catch {
    if (mounted) toast.error(__("Could not confirm the result of the bulk update."));
  } finally {
    loading.value = false;
  }
}

function showResult(failed: string[], total: number) {
  if (failed.length) {
    toast.warning(__("Updated {0} of {1} tickets", total - failed.length, total));
  } else {
    toast.success(__("Updated {0} tickets", total));
  }
}

async function reportBackgroundResult(jobId: string, total: number) {
  const toastId = toast.loading(__("Updating {0} tickets…", total));
  pendingToasts.add(toastId);
  try {
    while (mounted) {
      const query = new URLSearchParams({ job_id: jobId });
      const response = await fetch(`/api/method/helpdesk.api.ticket.bulk_edit_result?${query}`);
      if (!response.ok) throw new Error("Bulk update result unavailable");
      const { message: result } = await response.json();
      if (!mounted) return;
      if (result.state === "finished") {
        showResult(result.failed, total);
        return;
      }
      if (result.state !== "pending") throw new Error("Bulk update failed");
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
  } catch {
    if (mounted) toast.error(__("Could not confirm the result of the bulk update."));
  } finally {
    if (pendingToasts.delete(toastId)) toast.dismiss(toastId);
    if (mounted) emit("success");
  }
}

watch(open, (isOpen) => {
  if (isOpen) fieldname.value = null;
});

watch(fieldname, () => {
  value.value = null;
});

onUnmounted(() => {
  mounted = false;
  pendingToasts.forEach((id) => toast.dismiss(id));
  pendingToasts.clear();
});
</script>
