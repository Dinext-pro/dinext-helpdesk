<template>
  <Dialog v-model:open="showDialog" :title="__('Move To')" :actions="actions">
    <template #default>
      <div class="flex flex-col flex-1 gap-3">
        <Link
          class="w-full"
          doctype="HD Article Category"
          :placeholder="__('Select Category')"
          v-model="category"
          :label="__('Category')"
          :filters="defaultFilters"
          :page-length="100"
          :aria-invalid="missingCategory || undefined"
        />
        <p v-if="missingCategory" class="text-base text-ink-red-4" role="alert">
          {{ __("Category is required") }}
        </p>
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch } from "vue";
import { Dialog } from "frappe-ui";
import Link from "@/components/frappe-ui/Link.vue";
import { __ } from "@/translation";

const emit = defineEmits(["move"]);
const showDialog = defineModel<boolean>();
const category = ref("");
const missingCategory = ref(false);

const props = defineProps<{
  excludeCategory?: string;
}>();

const defaultFilters = computed(() => {
  if (!props.excludeCategory) return {};

  return {
    name: ["!=", props.excludeCategory],
  };
});
watch(category, () => {
  missingCategory.value = false;
});
watch(showDialog, (open) => {
  if (!open) {
    category.value = "";
    missingCategory.value = false;
  }
});

const actions = computed(() => [
  {
    label: __("Move"),
    variant: "solid",
    onClick: () => {
      if (!category.value) {
        missingCategory.value = true;
        return;
      }
      emit("move", category.value);
    },
  },
]);
</script>
