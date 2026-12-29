<template>
  <div class="flex flex-col overflow-y-auto">
    <LayoutHeader>
      <template #left-header>
        <Breadcrumbs :items="breadcrumbs" />
      </template>
      <template #right-header>
        <CustomActions
          v-if="!issueRoute && template.data?._customActions"
          :actions="template.data?._customActions"
        />
      </template>
    </LayoutHeader>
    <!-- Container -->
    <div
      class="flex flex-col gap-5 py-6 h-full flex-1 self-center overflow-auto mx-auto w-full max-w-4xl px-5"
    >
      <div v-if="issueRoute" class="flex flex-col gap-2">
        <p v-if="issueSettings.error" role="alert" class="text-ink-red-4">
          {{ issueSettings.error.messages?.[0] || __("Unable to load form") }}
        </p>
        <template v-if="issueSettings.data">
          <div class="text-base font-medium">
            {{ issueSettings.data.title === "Issue" ? __("Ticket") : issueSettings.data.title }}
            · {{ service || issueSettings.data.issue_type }}
          </div>
          <label v-if="issueSettings.data.services?.length" class="flex flex-col gap-2 text-sm text-ink-gray-6">
            {{ __("Service") }}
            <select v-model="service" name="internal_service" class="form-select">
              <option value="">{{ issueSettings.data.issue_type }}</option>
              <option v-for="item in issueSettings.data.services" :key="item">{{ item }}</option>
            </select>
          </label>
          <label class="flex flex-col gap-2 text-sm text-ink-gray-6">
            {{ __("Priority") }}
            <select v-model="issuePriority" name="issue_priority" class="form-select">
              <option v-for="item in issueSettings.data.priorities" :key="item">
                {{ item }}
              </option>
            </select>
          </label>
        </template>
      </div>
      <!-- custom fields descriptions -->
      <div v-if="Boolean(template.data?.about)" class="">
        <div class="prose-f" v-html="sanitize(template.data.about)" />
      </div>
      <!-- custom fields -->
      <div
        class="grid grid-cols-1 gap-4 sm:grid-cols-3"
        v-if="Boolean(visibleFields)"
      >
        <UniInput
          v-for="field in visibleFields"
          :key="field.fieldname"
          :field="field"
          :value="templateFields[field.fieldname]"
          @change="
            (e) => handleOnFieldChange(e, field.fieldname, field.fieldtype)
          "
        >
          <template v-if="field.fieldname === 'priority'" #label-extra>
            <template
              v-if="
                ticketPriorityResource.dataMap[templateFields[field.fieldname]]
                  ?.description
              "
            >
              <Tooltip
                :text="
                  ticketPriorityResource.dataMap[
                    templateFields[field.fieldname]
                  ].description.trim()
                "
              >
                <lucide-circle-question-mark class="h-4 w-4 text-ink-gray-6" />
              </Tooltip>
            </template>
          </template>
        </UniInput>
      </div>
      <!-- existing fields -->
      <div
        class="flex flex-col"
        :class="(subject.length >= 2 || description.length) && 'gap-5'"
      >
        <div class="flex flex-col gap-2">
          <span class="block text-sm text-ink-gray-6">
            {{ __("Subject") }}
            <span class="place-self-center text-ink-red-5"> * </span>
          </span>
          <!-- TextInput rings only on :focus-visible, so a click leaves the
               field with no outline; class lands on its wrapper, not the input -->
          <TextInput
            v-model="subject"
            variant="outline"
            :placeholder="__('A short description')"
            maxlength="140"
          />
        </div>
        <SearchArticles
          v-if="isCustomerPortal"
          :query="subject"
          class="shadow-sm"
        />
        <div v-if="isCustomerPortal">
          <h4
            v-show="subject.length <= 2 && description.length === 0"
            class="text-p-sm text-ink-gray-4 ms-1"
          >
            {{ __("Please enter a subject to continue") }}
          </h4>
          <p
            v-if="attachments.length && isContentEmpty(description)"
            class="text-sm text-ink-gray-6 mb-2"
            role="status"
          >
            {{ __("Please provide a description for the attachments.") }}
          </p>
          <TicketTextEditor
            v-show="subject.length > 2 || description.length > 0"
            ref="editor"
            v-model:attachments="attachments"
            v-model:content="description"
            :placeholder="__('Detailed explanation')"
            expand
            :uploadFunction="
              (file: any, options: any) =>
                track(uploadFunction(file, null, null, true, options))
            "
          >
            <template #bottom-right>
              <!-- A disabled button fires no pointer events, so the span
                   carries the hover for the tooltip -->
              <Tooltip
                :text="isUploading ? __('Please wait, media is uploading') : ''"
              >
                <span class="inline-flex">
                  <Button
                    :label="__('Send')"
                    theme="gray"
                    variant="solid"
                    :disabled="!canSubmit"
                    @click="() => ticket.submit()"
                  />
                </span>
              </Tooltip>
            </template>
          </TicketTextEditor>
        </div>
      </div>

      <!-- for agent portal -->
      <div v-if="!isCustomerPortal">
        <TicketTextEditor
          ref="editor"
          v-model:attachments="attachments"
          v-model:content="description"
          :placeholder="__('Detailed explanation')"
          expand
          :uploadFunction="
            (file: any, options: any) =>
              track(uploadFunction(file, null, null, true, options))
          "
        >
          <template #bottom-right>
            <Tooltip
              :text="isUploading ? __('Please wait, media is uploading') : ''"
            >
              <span class="inline-flex">
                <Button
                  :label="__('Submit')"
                  theme="gray"
                  variant="solid"
                  :disabled="!canSubmit"
                  @click="() => ticket.submit()"
                />
              </span>
            </Tooltip>
          </template>
        </TicketTextEditor>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LayoutHeader, UniInput } from "@/components";
import {
  handleLinkFieldUpdate,
  handleSelectFieldUpdate,
  parseField,
  setupCustomizations,
} from "@/composables/formCustomisation";
import { useAuthStore } from "@/stores/auth";
import { globalStore } from "@/stores/globalStore";
import { capture } from "@/telemetry";
import { __ } from "@/translation";
import { Field } from "@/types";
import { useUploadTracker } from "@/composables/useUploadTracker";
import { isContentEmpty, isCustomerPortal, uploadFunction } from "@/utils";
import { useOnboarding } from "@framework/ui";
import CustomActions from "@helpdesk/shared/CustomActions.vue";
import {
  Breadcrumbs,
  Button,
  call,
  createListResource,
  createResource,
  TextInput,
  usePageMeta,
} from "frappe-ui";
import sanitizeHtml from "sanitize-html";
import { computed, defineAsyncComponent, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import SearchArticles from "../../components/SearchArticles.vue";
const TicketTextEditor = defineAsyncComponent(
  () => import("./TicketTextEditor.vue")
);

interface P {
  templateId?: string;
}

const props = withDefaults(defineProps<P>(), {
  templateId: "",
});

const route = useRoute();
const issueRoute = isCustomerPortal.value && typeof route.query.dinext_form === "string"
  ? route.query.dinext_form : "";
const issuePriority = ref("");
const service = ref("");
const requestId = issueRoute ? crypto.randomUUID() : "";
const issueSettings = createResource({
  url: "helpdesk.issue_migration.portal.describe",
  auto: Boolean(issueRoute),
  makeParams: () => ({ route: issueRoute }),
  onSuccess: (data) => { issuePriority.value = data.priority; },
});
const router = useRouter();
const { $dialog } = globalStore();
const { updateOnboardingStep } = useOnboarding("helpdesk") ?? {};
const { isManager, userId: userID } = useAuthStore();
// Pre-filled by the command palette's "Create ticket …" fallback.
const { isUploading, track } = useUploadTracker();
// Read off the content model, not the editor ref: the ref is empty on the first
// render, which let the button paint enabled before flipping to disabled
const canSubmit = computed(
  () =>
    Boolean(subject.value) &&
    (issueRoute
      ? Boolean(issueSettings.data && issuePriority.value) &&
        (!attachments.value.length || !isContentEmpty(description.value))
      : !isContentEmpty(description.value)) &&
    !ticket.loading &&
    !isUploading.value
);

const subject = ref(String(route.query.subject ?? ""));
const description = ref("");
const attachments = ref([]);
const templateFields = reactive({});

const template = createResource({
  url: "helpdesk.helpdesk.doctype.hd_ticket_template.api.get_one",
  makeParams: () => ({
    name: props.templateId || "Default",
  }),
  auto: !issueRoute,
  onSuccess: (data) => {
    description.value = data.description_template || "";
    oldFields = window.structuredClone(data.fields || []);
    setupCustomizations(template, {
      doc: templateFields,
      call,
      router,
      $dialog,
      applyFilters,
    });
    setupTemplateFields(data.fields);
  },
});

function setupTemplateFields(fields) {
  fields.forEach((field: Field) => {
    templateFields[field.fieldname] = "";
  });
}

const ticketPriorityResource = createListResource({
  doctype: "HD Ticket Priority",
  fields: ["name", "description"],
  auto: true,
  cache: "ticketPriorities",
});

let oldFields = [];

function applyFilters(fieldname: string, filters: any = null) {
  const f: Field = template.data.fields.find((f) => f.fieldname === fieldname);
  if (!f) return;
  if (f.fieldtype === "Select") {
    handleSelectFieldUpdate(f, fieldname, filters, templateFields, oldFields);
  } else if (f.fieldtype === "Link") {
    handleLinkFieldUpdate(f, fieldname, filters, templateFields, oldFields);
  }
}

const customOnChange = computed(() => template.data?._customOnChange);

const visibleFields = computed(() => {
  let _fields = template.data?.fields;
  if (!_fields) return [];
  return _fields.map((field) => parseField(field, templateFields));
});

function handleOnFieldChange(e: any, fieldname: string, fieldtype: string) {
  templateFields[fieldname] = e.value;
  const fieldDependentFns = customOnChange.value?.[fieldname];
  if (fieldDependentFns) {
    fieldDependentFns.forEach((fn: Function) => {
      fn(e.value, fieldtype);
    });
  }
}

const ticket = createResource({
  url: issueRoute ? "helpdesk.issue_migration.portal.submit"
    : "helpdesk.helpdesk.doctype.hd_ticket.api.new",
  debounce: 300,
  makeParams: () => issueRoute ? {
    subject: subject.value,
    description: description.value,
    attachments: attachments.value,
    priority: issuePriority.value,
    service: service.value,
    route: issueRoute,
    request_id: requestId,
  } : ({
    doc: {
      description: description.value,
      subject: subject.value,
      template: props.templateId,
      ...templateFields,
    },
    attachments: attachments.value,
  }),
  validate: (params) => {
    if (issueRoute) return;
    const fields = [
      ...visibleFields.value.filter((field) => field.required),
      { fieldname: "subject", label: "Subject" },
      { fieldname: "description", label: "Description" },
    ];
    for (const field of fields) {
      if (!params.doc[field.fieldname]) {
        return __("Fill in the {0} field.", __(field.label || field.fieldname));
      }
    }
  },
  onSuccess: (data) => {
    router.push({
      name: isCustomerPortal.value ? "TicketCustomer" : "TicketAgent",
      query: issueRoute ? { dinext_form: issueRoute } : undefined,
      params: {
        ticketId: data.name,
      },
    });
    if (isManager) {
      updateOnboardingStep?.("create_first_ticket", true, false, () =>
        localStorage.setItem("firstTicket", data.name)
      );
    }
  },
});

function sanitize(html: string) {
  return sanitizeHtml(html, {
    allowedTags: sanitizeHtml.defaults.allowedTags.concat(["img"]),
  });
}

const breadcrumbs = computed(() => {
  const items = [
    {
      label: __("Tickets"),
      route: {
        name: isCustomerPortal.value ? "TicketsCustomer" : "TicketsAgent",
        query: issueRoute ? { dinext_form: issueRoute } : undefined,
      },
    },
    {
      label: __("New Ticket"),
      route: {
        name: "TicketNew",
      },
    },
  ];
  return items;
});

usePageMeta(() => ({
  title: __("New Ticket"),
}));

onMounted(() => {
  capture("new_ticket_page", {
    data: {
      user: userID,
    },
  });
});
</script>
