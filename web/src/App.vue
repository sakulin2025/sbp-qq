<script setup lang="ts">
import { ref, watch } from "@sakubot/ui";
import Connection from "./Connection.vue";
import EventsDiagnostics from "./EventsDiagnostics.vue";
import ExternalReplies from "./ExternalReplies.vue";
import People from "./People.vue";

const items = [
  { value: "connection", label: "连接" },
  { value: "diagnostics", label: "事件与诊断" },
  { value: "people", label: "人物" },
  { value: "external", label: "外部消息回应" },
];
const saved = sessionStorage.getItem("qq-management-tab");
const tab = ref(
  items.some((item) => item.value === saved) ? saved! : "connection",
);
watch(tab, (value) => sessionStorage.setItem("qq-management-tab", value));
</script>
<template>
  <STabs v-model="tab" :items="items" />
  <div v-show="tab === 'connection'"><Connection :active="tab === 'connection'" /></div>
  <div v-if="tab === 'diagnostics'"><EventsDiagnostics /></div>
  <div v-show="tab === 'people'"><People /></div>
  <div v-if="tab === 'external'"><ExternalReplies /></div>
</template>
