<script setup lang="ts">
import {
  reactive,
  ref,
  computed,
  onMounted,
  onUnmounted,
  usePluginHost,
  UiBadge,
  UiIcon,
  UiModal,
} from "@sakubot/ui";
import { promptVariables, variableName } from "./promptVariables";

defineProps<{ active: boolean }>();

interface Compatibility {
  status: string;
  target_min: string;
  recommended: string;
  app_name: string;
  app_version: string;
  protocol_version: string;
  warning: string;
}

interface StatusPayload {
  online: boolean;
  backend: string;
  self_id: string;
  nickname: string;
  error: string;
  retry_at: number;
  compatibility?: Compatibility;
}

interface ConfigPayload {
  main_sessions: { type: "group" | "private"; number: string }[];
  owner_id: string;
  backend: string;
  napcat_ws: string;
  napcat_token_configured: boolean;
  snowluma_ws: string;
  snowluma_token_configured: boolean;
  reply_split_enabled: boolean;
  reply_split_regex: string;
  reply_remove_regex: string;
  reply_trim: boolean;
  reply_merge_newlines: boolean;
  reply_interval_min: number;
  reply_interval_max: number;
  image_model_id: string;
  speech_recognition: string;
  asr_model_id: string;
  semanticize_components: boolean;
  component_spoof_protection: boolean;
  expose_message_id: boolean;
  disabled_actions: string[];
  external_prompt: string;
  external_prompt_mode: string;
  restricted_suggestions?: { action: string; label: string }[];
}

const host = usePluginHost();
const values = reactive({
  main_sessions: [] as { type: "group" | "private"; number: string }[],
  owner_id: "",
  backend: "napcat",
  napcat_ws: "",
  napcat_token: "",
  snowluma_ws: "",
  snowluma_token: "",
  reply_split_enabled: true,
  reply_split_regex: "。|",
  reply_remove_regex: "。",
  reply_trim: true,
  reply_merge_newlines: true,
  reply_interval_min: 3,
  reply_interval_max: 5,
  image_model_id: "",
  speech_recognition: "off",
  asr_model_id: "",
  semanticize_components: true,
  component_spoof_protection: true,
  expose_message_id: true,
  disabled_actions: [] as string[],
  external_prompt: "",
  external_prompt_mode: "temporary",
});

const promptDefaults = ref({ main: "", summary: "", variables: [] as string[] });
const resetPrompt = ref(false);
const imageModels = ref<{ id: string; name: string }[]>([]);
const asrModels = ref<{ id: string; name: string }[]>([]);
const restrictedSuggestions = ref<{ action: string; label: string }[]>([]);
const customAction = ref("");
const tokenConfigured = reactive({ napcat: false, snowluma: false });
const status = ref<StatusPayload>({
  online: false,
  backend: "napcat",
  self_id: "",
  nickname: "",
  error: "",
  retry_at: 0,
});
const busy = ref(false);
const saved = ref("");
const dirty = computed(() => !!saved.value && JSON.stringify(values) !== saved.value);

const compatStatus = computed(() => {
  const s = status.value.compatibility?.status;
  if (s === "compatible") return { tone: "done", label: "版本兼容" };
  if (s === "outdated") return { tone: "warning", label: "版本偏低" };
  return { tone: "neutral", label: "版本未知" };
});

const customDisabledActions = computed(() => {
  const known = new Set(restrictedSuggestions.value.map((item) => item.action));
  return values.disabled_actions.filter((name) => !known.has(name));
});

function toggleDisabledAction(name: string, checked: boolean) {
  if (checked) {
    if (!values.disabled_actions.includes(name)) values.disabled_actions.push(name);
  } else {
    values.disabled_actions = values.disabled_actions.filter((item) => item !== name);
  }
}

function addCustomAction() {
  const name = customAction.value.trim();
  if (!name) return;
  if (!/^[._a-zA-Z0-9]{1,80}$/.test(name)) {
    host.toast("动作名称格式无效", true);
    return;
  }
  if (!values.disabled_actions.includes(name)) {
    values.disabled_actions.push(name);
  }
  customAction.value = "";
}

let timer: ReturnType<typeof setInterval> | undefined;
let polling = false;

async function loadStatus() {
  if (polling) return;
  polling = true;
  try {
    status.value = await host.api<StatusPayload>("status");
  } catch {
    /* Keep last known status. */
  } finally {
    polling = false;
  }
}

function applyConfig(data: ConfigPayload) {
  values.main_sessions = data.main_sessions;
  values.owner_id = data.owner_id;
  values.backend = data.backend;
  values.napcat_ws = data.napcat_ws;
  values.snowluma_ws = data.snowluma_ws;
  values.napcat_token = "";
  values.snowluma_token = "";
  values.reply_split_enabled = data.reply_split_enabled;
  values.reply_split_regex = data.reply_split_regex;
  values.reply_remove_regex = data.reply_remove_regex;
  values.reply_trim = data.reply_trim;
  values.reply_merge_newlines = data.reply_merge_newlines;
  values.reply_interval_min = data.reply_interval_min;
  values.reply_interval_max = data.reply_interval_max;
  values.image_model_id = data.image_model_id;
  values.speech_recognition = data.speech_recognition;
  values.asr_model_id = data.asr_model_id;
  values.semanticize_components = data.semanticize_components;
  values.component_spoof_protection = data.component_spoof_protection;
  values.expose_message_id = data.expose_message_id;
  values.disabled_actions = [...(data.disabled_actions || [])];
  values.external_prompt = data.external_prompt;
  values.external_prompt_mode = data.external_prompt_mode;
  tokenConfigured.napcat = data.napcat_token_configured;
  tokenConfigured.snowluma = data.snowluma_token_configured;
  if (data.restricted_suggestions) {
    restrictedSuggestions.value = data.restricted_suggestions;
  }
}

async function save() {
  if (busy.value || !dirty.value) return;
  busy.value = true;
  try {
    const data = await host.api<ConfigPayload>("config", values);
    applyConfig(data);
    saved.value = JSON.stringify(values);
    await loadStatus();
    host.refresh();
    host.toast("已保存");
  } catch (error) {
    host.toast(error instanceof Error ? error.message : "保存失败", true);
  } finally {
    busy.value = false;
  }
}

onMounted(async () => {
  try {
    const [data, defaults, imgs, asrs] = await Promise.all([
      host.api<ConfigPayload>("config"),
      host.api<typeof promptDefaults.value>("prompt-defaults"),
      host.api<{ id: string; name: string }[]>("image-models"),
      host.api<{ id: string; name: string }[]>("asr-models"),
    ]);
    applyConfig(data);
    promptDefaults.value = defaults;
    imageModels.value = imgs;
    asrModels.value = asrs;
    saved.value = JSON.stringify(values);
    await loadStatus();
  } catch {
    host.toast("加载失败", true);
  }
  timer = setInterval(loadStatus, 3000);
});
onUnmounted(() => clearInterval(timer));
</script>
<template>
  <SForm id="qq-connection-settings" class="qq-connection" :disabled="busy" @submit="save">
    <div class="settings-grid">
      <SCard title="连接">
        <template #actions>
          <div class="badge-group">
            <UiBadge v-if="status.online" :status="compatStatus.tone" :label="compatStatus.label" />
            <UiBadge :status="status.online ? 'online' : 'offline'" />
          </div>
        </template>
        <div class="form-body">
          <SFormItem label="协议端" for="qq-backend">
            <SSelect id="qq-backend" v-model="values.backend">
              <option value="napcat">NapCat</option>
              <option value="snowluma">SnowLuma</option>
            </SSelect>
          </SFormItem>
          <span class="field-state">
            适配基线：{{ values.backend === 'napcat' ? 'NapCat >= 4.18.19（推荐 v4.18.41）' : 'SnowLuma >= 1.14.22（推荐 v2.2.1）' }}
          </span>
          <template v-if="values.backend === 'napcat'">
            <SFormItem label="WebSocket 地址" for="napcat-ws">
              <SInput id="napcat-ws" v-model="values.napcat_ws" required />
            </SFormItem>
            <SFormItem label="Access Token" for="napcat-token">
              <template #label>
                Access Token
                <span v-if="tokenConfigured.napcat" class="field-state">已设置</span>
              </template>
              <SInput id="napcat-token" v-model="values.napcat_token" type="password" autocomplete="new-password" />
            </SFormItem>
          </template>
          <template v-else>
            <SFormItem label="WebSocket 地址" for="snowluma-ws">
              <SInput id="snowluma-ws" v-model="values.snowluma_ws" required />
            </SFormItem>
            <SFormItem label="Access Token" for="snowluma-token">
              <template #label>
                Access Token
                <span v-if="tokenConfigured.snowluma" class="field-state">已设置</span>
              </template>
              <SInput id="snowluma-token" v-model="values.snowluma_token" type="password" autocomplete="new-password" />
            </SFormItem>
          </template>
          <div v-if="status.self_id" class="connection-identity">
            <strong>{{ status.nickname }}</strong>
            <span class="mono">{{ status.self_id }}</span>
            <span v-if="status.compatibility?.app_name || status.compatibility?.app_version" class="field-state mono">
              {{ status.compatibility.app_name }} {{ status.compatibility.app_version }}
            </span>
          </div>
          <span v-if="status.compatibility?.warning" class="form-error">{{ status.compatibility.warning }}</span>
          <span v-if="status.error" class="form-error">{{ status.error }}</span>
        </div>
      </SCard>

      <SCard title="主对话源">
        <div class="form-body">
          <div v-for="(session, index) in values.main_sessions" :key="index" class="main-session-row">
            <SSelect v-model="session.type" :aria-label="`会话类型 ${index + 1}`">
              <option value="group">群组</option>
              <option value="private">私聊</option>
            </SSelect>
            <SInput
              v-model="session.number"
              :aria-label="`会话号码 ${index + 1}`"
              inputmode="numeric"
              pattern="[0-9]{1,20}"
              maxlength="20"
              :placeholder="session.type === 'group' ? '填写群号' : '填写 QQ 号'"
              required
            />
            <SButton type="button" icon="trash" title="移除会话" @click="values.main_sessions.splice(index, 1)" />
          </div>
          <SButton type="button" icon="plus" :disabled="values.main_sessions.length >= 100" @click="values.main_sessions.push({ type: 'private', number: '' })">新增会话</SButton>
        </div>
      </SCard>

      <SCard title="身份识别">
        <div class="form-body">
          <SFormItem label="主人 QQ" for="owner-id">
            <SInput id="owner-id" v-model="values.owner_id" inputmode="numeric" pattern="[0-9]+" placeholder="用于识别主人身份" />
          </SFormItem>
        </div>
      </SCard>

      <SCard title="回应分段">
        <div class="form-body">
          <SFormItem label="自动分段">
            <SSwitch v-model="values.reply_split_enabled" label="自动分段" />
          </SFormItem>
          <SFormItem label="分割正则" for="reply-split-regex">
            <SInput id="reply-split-regex" v-model="values.reply_split_regex" :disabled="!values.reply_split_enabled" />
          </SFormItem>
          <SFormItem label="移除正则" for="reply-remove-regex">
            <SInput id="reply-remove-regex" v-model="values.reply_remove_regex" :disabled="!values.reply_split_enabled" />
          </SFormItem>
          <SFormItem label="分段后裁剪">
            <SSwitch v-model="values.reply_trim" label="分段后裁剪" :disabled="!values.reply_split_enabled" />
          </SFormItem>
          <SFormItem label="合并连续换行">
            <SSwitch v-model="values.reply_merge_newlines" label="合并连续换行" :disabled="!values.reply_split_enabled" />
          </SFormItem>
          <SFormItem label="最小间隔 · 秒" for="reply-interval-min">
            <SInput id="reply-interval-min" v-model.number="values.reply_interval_min" type="number" min="0" step="0.1" :disabled="!values.reply_split_enabled" required />
          </SFormItem>
          <SFormItem label="最大间隔 · 秒" for="reply-interval-max">
            <SInput id="reply-interval-max" v-model.number="values.reply_interval_max" type="number" :min="values.reply_interval_min" step="0.1" :disabled="!values.reply_split_enabled" required />
          </SFormItem>
        </div>
      </SCard>

      <SCard title="消息处理">
        <div class="form-body">
          <SFormItem label="图片解读模型" for="image-model">
            <SSelect id="image-model" v-model="values.image_model_id">
              <option value="">关闭</option>
              <option v-if="values.image_model_id && !imageModels.some((model) => model.id === values.image_model_id)" :value="values.image_model_id">当前模型不可用</option>
              <option v-for="model in imageModels" :key="model.id" :value="model.id">{{ model.name }}</option>
            </SSelect>
          </SFormItem>
          <SFormItem label="语音识别" for="speech-mode">
            <SSelect id="speech-mode" v-model="values.speech_recognition">
              <option value="off">关闭</option>
              <option value="auto">自动（ASR 模型优先，协议端兜底）</option>
              <option value="protocol">仅协议端转写（fetch_ptt_text）</option>
              <option value="model">仅框架 ASR 模型</option>
            </SSelect>
          </SFormItem>
          <SFormItem v-if="values.speech_recognition === 'model' || values.speech_recognition === 'auto'" label="语音识别模型" for="asr-model">
            <SSelect id="asr-model" v-model="values.asr_model_id">
              <option value="">自动选择唯一可用模型</option>
              <option v-if="values.asr_model_id && !asrModels.some((model) => model.id === values.asr_model_id)" :value="values.asr_model_id">当前模型不可用</option>
              <option v-for="model in asrModels" :key="model.id" :value="model.id">{{ model.name }}</option>
            </SSelect>
          </SFormItem>
          <SFormItem label="组件语义化">
            <SSwitch v-model="values.semanticize_components" label="解析表情、骰子/猜拳/篮球、卡片、红包与合并转发" />
          </SFormItem>
          <SFormItem label="组件防伪校验">
            <SSwitch v-model="values.component_spoof_protection" label="过滤伪造标记并在来源元数据标注已验证组件" />
          </SFormItem>
          <SFormItem label="透出消息 ID">
            <SSwitch v-model="values.expose_message_id" label="在来源元数据透出消息 ID" />
          </SFormItem>
        </div>
      </SCard>

      <SCard title="安全限制">
        <div class="form-body">
          <div class="action-grid">
            <label v-for="item in restrictedSuggestions" :key="item.action" class="check-label">
              <SCheckbox
                :model-value="values.disabled_actions.includes(item.action)"
                @update:model-value="toggleDisabledAction(item.action, !!$event)"
              />
              <span>{{ item.label }}</span>
              <span class="mono field-state">{{ item.action }}</span>
            </label>
          </div>
          <div v-if="customDisabledActions.length" class="tag-list">
            <span v-for="name in customDisabledActions" :key="name" class="badge neutral mono">
              {{ name }}
              <button type="button" class="tag-remove" :aria-label="`移除 ${name}`" @click="toggleDisabledAction(name, false)">
                <UiIcon name="close" :size="12" />
              </button>
            </span>
          </div>
          <div class="custom-action-row">
            <SInput v-model="customAction" placeholder="自定义禁用动作名，如 set_group_card" @keydown.enter.prevent="addCustomAction" />
            <SButton type="button" icon="plus" @click="addCustomAction">添加</SButton>
          </div>
        </div>
      </SCard>

      <SCard title="外部消息回应">
        <div class="form-body">
          <SFormItem label="主智能体在响应时的额外要求" for="qq-external-prompt">
            <STextarea id="qq-external-prompt" v-model="values.external_prompt" :maxlength="10000" rows="8" />
          </SFormItem>
          <div class="prompt-actions"><SButton type="button" @click="resetPrompt = true">重置为默认</SButton></div>
          <div class="field-state"><div v-for="[name, label] in promptVariables" :key="name">{{ variableName(name) }} · {{ label }}</div></div>
          <SFormItem label="注入模式" for="qq-external-mode">
            <SSelect id="qq-external-mode" v-model="values.external_prompt_mode">
              <option value="temporary">临时</option>
              <option value="context">上下文</option>
            </SSelect>
          </SFormItem>
        </div>
      </SCard>
    </div>
  </SForm>
  <UiModal :open="resetPrompt" title="重置为默认" @close="resetPrompt = false">
    <span>重置主智能体在响应时的额外要求？</span>
    <template #footer>
      <SButton @click="resetPrompt = false">取消</SButton>
      <SButton variant="primary" @click="values.external_prompt = promptDefaults.main; resetPrompt = false">重置</SButton>
    </template>
  </UiModal>
  <Teleport v-if="active" to="body">
    <div class="floating-actions">
      <SButton type="submit" form="qq-connection-settings" :variant="dirty ? 'primary' : 'default'" :disabled="!dirty" :loading="busy" icon="check">保存配置</SButton>
    </div>
  </Teleport>
</template>
<style scoped>
.qq-connection { width: 100%; max-width: 820px; margin: 0 auto; }
.qq-connection .settings-grid { grid-template-columns: minmax(0, 1fr); }
.badge-group { display: flex; align-items: center; gap: 6px; }
.main-session-row { display: grid; grid-template-columns: 100px minmax(0, 1fr) auto; align-items: center; gap: 10px; }
.prompt-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.action-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 8px 14px; }
.tag-list { display: flex; flex-wrap: wrap; gap: 6px; }
.tag-remove { display: inline-flex; align-items: center; border: 0; background: transparent; color: inherit; padding: 0; cursor: pointer; }
.custom-action-row { display: flex; gap: 8px; align-items: center; }
.custom-action-row .s-input { flex: 1; }
</style>
