import { createResource } from "frappe-ui";
import { defineStore } from "pinia";
import { computed, ComputedRef } from "vue";
import { globalStore } from "./globalStore";

export const useConfigStore = defineStore("config", () => {
  const { $socket } = globalStore();
  const configResource = createResource({
    url: "helpdesk.api.config.get_config",
    initialData: window.hd_config,
  });

  async function reloadConfig() {
    try {
      await configResource.reload();
    } catch (error) {
      if (error instanceof TypeError && window.navigator.onLine) {
        await configResource.reload().catch(() => {});
      }
    }
  }

  if (!window.hd_config) {
    void reloadConfig();
  }

  const config = computed(() => configResource.data || {});
  const brandName = computed(() => config.value.brand_name);
  const brandLogo = computed(() => config.value.brand_logo);
  const favicon = computed(() => config.value.favicon);

  const teamRestrictionApplied = computed(
    () => !!parseInt(config.value.restrict_tickets_by_agent_group)
  );
  const disableGlobalScopeForSavedReplies = computed(
    () => !!parseInt(config.value.disable_saved_replies_global_scope)
  );
  const assignWithinTeam = computed(
    () => !!parseInt(config.value.assign_within_team)
  );
  const skipEmailWorkflow: ComputedRef<boolean> = computed(
    () => !!parseInt(config.value.skip_email_workflow)
  );
  const preferKnowledgeBase = computed(
    () => !!parseInt(config.value.prefer_knowledge_base)
  );
  const isFeedbackMandatory = computed(
    () => !!parseInt(config.value.is_feedback_mandatory)
  );
  const enableCommentReactions = computed(
    () => !!parseInt(config.value.enable_comment_reactions)
  );

  $socket.on("helpdesk:settings-updated", reloadConfig);

  return {
    configResource,
    brandName,
    brandLogo,
    favicon,
    config,
    preferKnowledgeBase,
    skipEmailWorkflow,
    isFeedbackMandatory,
    teamRestrictionApplied,
    assignWithinTeam,
    disableGlobalScopeForSavedReplies,
    enableCommentReactions,
  };
});
