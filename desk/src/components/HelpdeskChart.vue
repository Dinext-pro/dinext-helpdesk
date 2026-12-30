<template>
  <div ref="container" class="h-full w-full" />
</template>

<script setup lang="ts">
import { useDebounceFn, useResizeObserver } from "@vueuse/core";
import { init, type EChartsOption, type EChartsType } from "echarts";
import { onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps<{ options: EChartsOption }>();
const container = ref<HTMLDivElement | null>(null);
let chart: EChartsType | undefined;

onMounted(() => {
  if (!container.value) return;
  chart = init(container.value, "light", { renderer: "svg" });
  chart.setOption(props.options, true);
});

const resizeChart = useDebounceFn(() => chart?.resize({ animation: { duration: 300 } }), 250);
const { stop } = useResizeObserver(container, resizeChart);

watch(() => props.options, (options) => chart?.setOption(options), { deep: true });

onBeforeUnmount(() => {
  stop();
  chart?.dispose();
  chart = undefined;
});
</script>
