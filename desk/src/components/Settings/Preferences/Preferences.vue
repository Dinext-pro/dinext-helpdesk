<template>
  <SettingsLayoutBase :description="__('Manage your personal preferences.')">
    <template #title>
      <div class="flex items-center gap-2">
        <h1 class="text-lg font-semibold text-ink-gray-8">
          {{ __("Preferences") }}
        </h1>
        <UnsavedBadge :show="isDirty" />
      </div>
    </template>
    <template #header-actions>
      <Transition name="fade">
        <Button
          v-if="isDirty"
          variant="solid"
          :label="__('Save')"
          :loading="savePreferences.loading"
          @click="save"
        />
      </Transition>
    </template>
    <template #content>
      <div class="flex flex-col">
        <div>
          <div class="text-base-semibold text-ink-gray-9">
            {{ __("Appearance") }}
          </div>
          <ThemeSwitcher
            :name="config.brandName || 'Helpdesk'"
            :logo="config.brandLogo || HDLogo"
          />
        </div>
        <hr class="my-8" />
        <div>
          <div class="text-base-semibold text-ink-gray-9">
            {{ __("Language & Time") }}
          </div>
          <div class="mt-6">
            <LanguageTimezoneSetting
              :language="language"
              :timezone="timezone"
              @update:language="language = $event || auth.language"
              @update:timezone="timezone = $event || auth.timezone"
            />
          </div>
        </div>
      </div>
    </template>
  </SettingsLayoutBase>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, createResource, toast } from "frappe-ui";
import SettingsLayoutBase from "@/components/layouts/SettingsLayoutBase.vue";
import UnsavedBadge from "@/components/UnsavedBadge.vue";
import HDLogo from "@/assets/logos/HDLogo.vue";
import { __ } from "@/translation";
import { useAuthStore } from "@/stores/auth";
import { useConfigStore } from "@/stores/config";
import { disableSettingModalOutsideClick } from "../settingsModal";
import ThemeSwitcher from "./components/ThemeSwitcher.vue";
import LanguageTimezoneSetting from "./components/LanguageTimezoneSetting.vue";

const config = useConfigStore();
const auth = useAuthStore();
const language = ref(auth.language);
const timezone = ref(auth.timezone);

const isDirty = computed(() => language.value !== auth.language || timezone.value !== auth.timezone);

const savePreferences = createResource({
  url: "helpdesk.api.auth.set_user_preferences",
  onSuccess() {
    toast.success(__("Preferences updated successfully."));
    window.location.reload();
  },
  onError(error: { messages?: string[] }) {
    toast.error(error.messages?.[0] || __("Could not save personal preferences."));
  },
});

function save() {
  const preferences: { language?: string; time_zone?: string } = {};
  if (language.value !== auth.language) preferences.language = language.value;
  if (timezone.value !== auth.timezone) preferences.time_zone = timezone.value;
  savePreferences.submit(preferences).catch(() => {});
}

watch(isDirty, (value) => {
  disableSettingModalOutsideClick.value = value;
});
</script>
