<template>
  <Dialog
    :title="__('Merge with another category')"
    @after-leave="
      () => {
        toCategory = null;
      }
    "
    v-model:open="showDialog"
  >
    <template #default>
      <p class="text-p-base text-ink-gray-8 mb-4">
        {{ __("All articles in {0} will move to the selected category. This change cannot be undone.", categoryTitle) }}
      </p>
      <Link
        class="form-control"
        doctype="HD Article Category"
        :placeholder="__('Select Category')"
        v-model="toCategory"
        :label="__('Category')"
        :page-length="100"
        :aria-invalid="missingTarget || undefined"
      />
      <p v-if="missingTarget" class="mt-2 text-base text-ink-red-4" role="alert">
        {{ __("Target is required") }}
      </p>
    </template>
    <template #actions>
      <Button
        class="w-full"
        variant="solid"
        :label="__('Merge')"
        @click="merge"
      />
    </template>
  </Dialog>
</template>
<script setup lang="ts">
import { ref, watch } from "vue";
import { Dialog } from "frappe-ui";
import { Link } from "@/components";
const props = defineProps<{
  categoryId: string;
  categoryTitle: string;
}>();
const emit = defineEmits(["merge"]);
const showDialog = defineModel<boolean>();

const toCategory = ref<string | null>(null);
const missingTarget = ref(false);
watch([toCategory, showDialog], () => {
  missingTarget.value = false;
});

function merge() {
  if (!toCategory.value) {
    missingTarget.value = true;
    return;
  }
  emit("merge", props.categoryId, toCategory.value);
}
</script>
