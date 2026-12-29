<script setup lang="ts">
import {
  computed,
  onMounted,
  reactive,
  ref,
  UiBadge,
  UiEmpty,
  UiIcon,
  UiModal,
  usePluginHost,
  formatDate,
} from "@sakubot/ui";

interface NoticeSpec {
  key: string;
  label: string;
  default_mode: string;
  supports_wake: boolean;
  snowluma_supported: boolean;
}

interface DiagnosticsPayload {
  status: {
    online: boolean;
    backend: string;
    self_id: string;
    nickname: string;
    error: string;
    compatibility: {
      status: string;
      target_min: string;
      recommended: string;
      app_name: string;
      app_version: string;
      protocol_version: string;
      warning: string;
    };
  };
  actions: {
    total: number;
    enabled: number;
    disabled: string[];
  };
  notice_specs: NoticeSpec[];
  notice_policies: Record<string, string>;
  request_notify_main: boolean;
  archived_notices_count: number;
}

interface NoticeRow {
  id: number;
  at: number;
  data: {
    post_type?: string;
    kind?: string;
    notice_type?: string;
    request_type?: string;
    session_id?: string;
    user_id?: string;
    group_id?: string;
    description?: string;
    flag?: string;
    details?: Record<string, unknown>;
  };
}

const host = usePluginHost();
const loading = ref(false);
const saving = ref(false);
const diag = ref<DiagnosticsPayload | null>(null);
const draft = reactive<{ notice_policies: Record<string, string>; request_notify_main: boolean }>({
  notice_policies: {},
  request_notify_main: false,
});
const savedSnapshot = ref("");
const dirty = computed(() => !!savedSnapshot.value && JSON.stringify(draft) !== savedSnapshot.value);

const noticeFilter = ref("");
const notices = ref<NoticeRow[]>([]);
const nextBefore = ref<number | null>(null);
const loadingNotices = ref(false);
const selectedNotice = ref<NoticeRow | null>(null);

const compatBadge = computed(() => {
  const s = diag.value?.status.compatibility.status;
  if (s === "compatible") return { status: "done", label: "兼容" };
  if (s === "outdated") return { status: "warning", label: "版本偏低" };
  return { status: "neutral", label: "未知" };
});

function applyDiag(data: DiagnosticsPayload) {
  diag.value = data;
  draft.notice_policies = { ...data.notice_policies };
  draft.request_notify_main = data.request_notify_main;
  savedSnapshot.value = JSON.stringify(draft);
}

async function loadDiagnostics(refresh = false) {
  loading.value = true;
  try {
    const data = await host.api<DiagnosticsPayload>("diagnostics", refresh ? {} : undefined);
    applyDiag(data);
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "加载诊断失败", true);
  } finally {
    loading.value = false;
  }
}

async function savePolicies() {
  if (saving.value || !dirty.value) return;
  saving.value = true;
  try {
    const updated = await host.api<{ notice_policies: Record<string, string>; request_notify_main: boolean }>(
      "notice-policies",
      {
        notice_policies: draft.notice_policies,
        request_notify_main: draft.request_notify_main,
      },
    );
    draft.notice_policies = { ...updated.notice_policies };
    draft.request_notify_main = updated.request_notify_main;
    savedSnapshot.value = JSON.stringify(draft);
    host.toast("已保存事件策略");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "保存失败", true);
  } finally {
    saving.value = false;
  }
}

async function loadNotices(append = false) {
  loadingNotices.value = true;
  try {
    const params = new URLSearchParams({ limit: "30" });
    if (noticeFilter.value) params.set("kind", noticeFilter.value);
    if (append && nextBefore.value) params.set("before", String(nextBefore.value));
    const res = await host.api<{ items: NoticeRow[]; next_before: number | null }>("notices?" + params.toString());
    notices.value = append ? [...notices.value, ...res.items] : res.items;
    nextBefore.value = res.next_before;
  } catch {
    host.toast("加载通知记录失败", true);
  } finally {
    loadingNotices.value = false;
  }
}

function noticeLabel(row: NoticeRow): string {
  return row.data.kind || row.data.notice_type || row.data.request_type || row.data.post_type || "-";
}

function noticeSummary(row: NoticeRow): string {
  return row.data.description || JSON.stringify(row.data);
}

onMounted(async () => {
  await Promise.all([loadDiagnostics(false), loadNotices(false)]);
});
</script>
<template>
  <div class="diag-stack">
    <SCard title="运行概览">
      <template #actions>
        <UiBadge v-if="diag" :status="diag.status.online ? 'online' : 'offline'" />
      </template>
      <div v-if="diag" class="overview-body">
        <div class="metric-grid">
          <div class="metric-tile">
            <span class="metric-label">协议端</span>
            <strong class="metric-value">{{ diag.status.backend === 'snowluma' ? 'SnowLuma' : 'NapCat' }}</strong>
            <span class="metric-sub mono">{{ diag.status.compatibility.app_name || '—' }} {{ diag.status.compatibility.app_version }}</span>
          </div>
          <div class="metric-tile">
            <span class="metric-label">兼容状态</span>
            <div class="metric-badge"><UiBadge :status="compatBadge.status" :label="compatBadge.label" /></div>
            <span class="metric-sub mono">基线 >= {{ diag.status.compatibility.target_min }}</span>
          </div>
          <div class="metric-tile">
            <span class="metric-label">内置动作</span>
            <strong class="metric-value mono">{{ diag.actions.enabled }}/{{ diag.actions.total }}</strong>
            <span class="metric-sub">已启用 / 目录总数</span>
          </div>
          <div class="metric-tile">
            <span class="metric-label">归档通知与申请</span>
            <strong class="metric-value mono">{{ diag.archived_notices_count }}</strong>
            <span class="metric-sub mono">{{ diag.status.self_id ? `${diag.status.nickname} (${diag.status.self_id})` : '未登录' }}</span>
          </div>
        </div>
        <span v-if="diag.status.compatibility.warning" class="form-error">{{ diag.status.compatibility.warning }}</span>
        <span v-if="diag.status.error" class="form-error">{{ diag.status.error }}</span>
      </div>
    </SCard>

    <SCard title="平台事件策略" class="surface">
      <template #actions>
        <SSwitch v-model="draft.request_notify_main" label="好友/群申请唤醒主会话" />
      </template>
      <div v-if="diag" class="table-scroll">
        <STable class="data-table">
          <thead>
            <tr>
              <th>事件</th>
              <th>标识</th>
              <th>SnowLuma</th>
              <th>处理模式</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="spec in diag.notice_specs" :key="spec.key">
              <td><strong>{{ spec.label }}</strong></td>
              <td class="mono">{{ spec.key }}</td>
              <td>
                <UiBadge :status="spec.snowluma_supported ? 'done' : 'neutral'" :label="spec.snowluma_supported ? '支持' : '不支持'" :dot="false" />
              </td>
              <td class="policy-cell">
                <SSelect v-model="draft.notice_policies[spec.key]" :aria-label="spec.label">
                  <option value="off">关闭</option>
                  <option value="archive">仅归档</option>
                  <option value="context">写入会话背景</option>
                  <option v-if="spec.supports_wake" value="wake">唤醒回应</option>
                </SSelect>
              </td>
            </tr>
          </tbody>
        </STable>
      </div>
    </SCard>

    <SCard title="近期通知与申请" class="surface">
      <div class="table-toolbar">
        <SSelect v-model="noticeFilter" aria-label="事件筛选" @change="loadNotices(false)">
          <option value="">全部记录</option>
          <option value="notice">平台通知</option>
          <option value="request">好友与群申请</option>
          <option value="notify/poke">戳一戳</option>
          <option value="message_recall">消息撤回</option>
        </SSelect>
        <span class="toolbar-spacer"></span>
        <SButton class="icon-button" aria-label="刷新通知" :disabled="loadingNotices" @click="loadNotices(false)">
          <UiIcon name="refresh" :class="{ spinning: loadingNotices }" :size="17" />
        </SButton>
      </div>
      <div v-if="notices.length" class="table-scroll">
        <STable class="data-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>类型</th>
              <th>会话</th>
              <th>内容</th>
              <th class="align-right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in notices" :key="row.id">
              <td class="mono">{{ formatDate(row.at) }}</td>
              <td>
                <UiBadge :status="row.data.post_type === 'request' ? 'warning' : 'neutral'" :label="noticeLabel(row)" :dot="false" />
              </td>
              <td class="mono">{{ row.data.session_id || (row.data.group_id ? `Group:${row.data.group_id}` : row.data.user_id || '—') }}</td>
              <td class="content-cell">{{ noticeSummary(row) }}</td>
              <td>
                <div class="row-actions">
                  <SButton class="text-button" @click="selectedNotice = row">详情</SButton>
                </div>
              </td>
            </tr>
          </tbody>
        </STable>
      </div>
      <UiEmpty v-else label="暂无通知记录" />
      <div v-if="nextBefore && notices.length >= 30" class="more-row">
        <SButton type="button" :loading="loadingNotices" @click="loadNotices(true)">加载更多</SButton>
      </div>
    </SCard>
  </div>

  <UiModal :open="!!selectedNotice" title="事件详情" wide @close="selectedNotice = null">
    <div v-if="selectedNotice" class="form-stack">
      <div class="field"><label>时间</label><span class="mono">{{ formatDate(selectedNotice.at) }}</span></div>
      <div class="field"><label>类型</label><span class="mono">{{ noticeLabel(selectedNotice) }}</span></div>
      <div v-if="selectedNotice.data.flag" class="field"><label>申请 Flag</label><span class="mono">{{ selectedNotice.data.flag }}</span></div>
      <div class="field"><label>摘要</label><span>{{ noticeSummary(selectedNotice) }}</span></div>
      <div class="field"><label>原始数据</label><pre class="json-pre">{{ JSON.stringify(selectedNotice.data, null, 2) }}</pre></div>
    </div>
    <template #footer>
      <SButton @click="selectedNotice = null">关闭</SButton>
    </template>
  </UiModal>

  <Teleport to="body">
    <div class="floating-actions">
      <SButton type="button" icon="refresh" :loading="loading" @click="loadDiagnostics(true)">刷新诊断</SButton>
      <SButton type="button" icon="check" :variant="dirty ? 'primary' : 'default'" :disabled="!dirty" :loading="saving" @click="savePolicies">保存策略</SButton>
    </div>
  </Teleport>
</template>
<style scoped>
.diag-stack { display: flex; flex-direction: column; gap: 16px; }
.overview-body { display: flex; flex-direction: column; gap: 12px; }
.metric-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }
.metric-tile {
  display: flex; flex-direction: column; gap: 6px; padding: 14px 16px;
  border: 1px solid var(--border); border-radius: 10px; background: var(--surface-alt);
}
.metric-label { font-size: 12px; color: var(--muted); }
.metric-value { font-size: 20px; color: var(--ink); }
.metric-badge { display: flex; align-items: center; min-height: 26px; }
.metric-sub { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.policy-cell { min-width: 165px; }
.more-row { display: flex; justify-content: center; padding: 12px 0 4px; }
.json-pre {
  margin: 0; padding: 12px; border-radius: 8px; border: 1px solid var(--border);
  background: var(--surface-alt); font-size: 12px; overflow: auto; max-height: 320px;
}
</style>
