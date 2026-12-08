/* 前后端共享契约的浏览器侧定义。只校验展示所需字段，不承担权限或业务安全边界。 */
(function (global) {
  'use strict';

  var PHASES = [
    { id: 'lobby', label: '集结' },
    { id: 'opening', label: '开场' },
    { id: 'independent', label: '独立立论' },
    { id: 'cross_exam', label: '交叉质询' },
    { id: 'synthesis', label: '收敛' },
    { id: 'decision', label: '裁定' }
  ];

  var PARTICIPANT_STATUSES = {
    idle: '待机',
    thinking: '思考中',
    speaking: '发言中',
    waiting: '等待',
    challenged: '被质询',
    convinced: '已接受',
    reserved: '保留',
    offline: '离线'
  };

  var CHAIN_STATUSES = {
    idle: '空闲',
    active: '传输中',
    blocked: '受阻',
    error: '异常',
    closed: '已关闭'
  };

  var SPEECH_ACTIONS = {
    opening: '开场',
    proposal: '立论',
    evidence: '举证',
    challenge: '质询',
    revision: '修订',
    question: '追问',
    summary: '收敛',
    decision: '裁定',
    user: '插话'
  };

  var EVENT_TYPES = {
    MEETING_CREATED: 'meeting.created',
    PHASE_CHANGED: 'phase.changed',
    PARTICIPANT_STATUS: 'participant.status',
    CHAIN_UPDATED: 'chain.updated',
    SPEECH_STARTED: 'speech.started',
    SPEECH_DELTA: 'speech.delta',
    SPEECH_COMPLETED: 'speech.completed',
    EVIDENCE_ADDED: 'evidence.added',
    CHALLENGE_CREATED: 'challenge.created',
    STANCE_UPDATED: 'stance.updated',
    DECISION_UPDATED: 'decision.updated',
    MEETING_COMPLETED: 'meeting.completed',
    ERROR: 'error'
  };

  var EVENT_TYPE_LIST = Object.keys(EVENT_TYPES).map(function (key) {
    return EVENT_TYPES[key];
  });

  function isObject(value) {
    return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
  }

  function isNonEmptyString(value) {
    return typeof value === 'string' && value.trim().length > 0;
  }

  function isStringArray(value) {
    return Array.isArray(value) && value.every(isNonEmptyString);
  }

  function isNullableId(value) {
    return value === null || isNonEmptyString(value);
  }

  function fail(message) {
    return { ok: false, error: message };
  }

  function validateChains(chains) {
    if (!Array.isArray(chains)) return fail('meeting.chains 必须是数组');
    for (var index = 0; index < chains.length; index += 1) {
      var chain = chains[index];
      if (!isObject(chain)) return fail('chain 必须是对象');
      if (!isNonEmptyString(chain.id)) return fail('chain.id 不能为空');
      if (!isNonEmptyString(chain.participant_id)) return fail('chain.participant_id 不能为空');
      if (chain.status && !CHAIN_STATUSES[chain.status]) return fail('未知的链路状态：' + chain.status);
    }
    return { ok: true };
  }

  function validatePayload(type, payload) {
    if (!isObject(payload)) return fail('payload 必须是对象');

    switch (type) {
      case EVENT_TYPES.MEETING_CREATED:
        if (!isObject(payload.meeting)) return fail('meeting.created 缺少 meeting');
        if (!isNonEmptyString(payload.meeting.id)) return fail('meeting.id 不能为空');
        if (!Array.isArray(payload.meeting.participants)) return fail('meeting.participants 必须是数组');
        return validateChains(payload.meeting.chains);
      case EVENT_TYPES.PHASE_CHANGED:
        return isNonEmptyString(payload.phase) ? { ok: true } : fail('phase.changed 缺少 phase');
      case EVENT_TYPES.PARTICIPANT_STATUS:
        if (!isNonEmptyString(payload.participant_id)) return fail('participant_id 不能为空');
        if (!PARTICIPANT_STATUSES[payload.status]) return fail('未知的 participant.status');
        return { ok: true };
      case EVENT_TYPES.CHAIN_UPDATED:
        if (!isNonEmptyString(payload.chain_id)) return fail('chain.updated 缺少 chain_id');
        if (!CHAIN_STATUSES[payload.status]) return fail('未知的链路状态：' + payload.status);
        return { ok: true };
      case EVENT_TYPES.SPEECH_STARTED:
        if (!isNonEmptyString(payload.speech_id)) return fail('speech_id 不能为空');
        if (!isNonEmptyString(payload.participant_id)) return fail('participant_id 不能为空');
        if (!SPEECH_ACTIONS[payload.action]) return fail('未知的发言动作');
        if (!isNullableId(payload.chain_id)) return fail('speech.started 缺少独立 chain_id');
        return { ok: true };
      case EVENT_TYPES.SPEECH_DELTA:
        if (!isNonEmptyString(payload.speech_id)) return fail('speech_id 不能为空');
        if (!isNullableId(payload.chain_id)) return fail('speech.delta 缺少独立 chain_id');
        if (typeof payload.delta !== 'string') return fail('delta 必须是字符串');
        return { ok: true };
      case EVENT_TYPES.SPEECH_COMPLETED:
        if (!isNonEmptyString(payload.speech_id)) return fail('speech_id 不能为空');
        if (!isNullableId(payload.chain_id)) return fail('speech.completed 缺少独立 chain_id');
        if (!isNonEmptyString(payload.claim)) return fail('claim 不能为空');
        if (!isNonEmptyString(payload.advance)) return fail('每次发言必须给出 advance 推进动作');
        if (!isStringArray(payload.evidence_ids || [])) return fail('evidence_ids 必须是字符串数组');
        return { ok: true };
      case EVENT_TYPES.EVIDENCE_ADDED:
        if (!isObject(payload.evidence)) return fail('evidence.added 缺少 evidence');
        if (!isNonEmptyString(payload.evidence.id)) return fail('evidence.id 不能为空');
        if (!isNonEmptyString(payload.evidence.title)) return fail('evidence.title 不能为空');
        return { ok: true };
      case EVENT_TYPES.CHALLENGE_CREATED:
        if (!isNonEmptyString(payload.challenge_id)) return fail('challenge_id 不能为空');
        if (!isNonEmptyString(payload.target_claim_id)) return fail('质询必须指向 target_claim_id');
        if (!isNonEmptyString(payload.reason)) return fail('质询必须给出 reason');
        if (!isNonEmptyString(payload.verification)) return fail('质询必须给出 verification 验证办法');
        if (!isStringArray(payload.evidence_ids || [])) return fail('evidence_ids 必须是字符串数组');
        if (!isNonEmptyString(payload.missing_evidence || '') && !(payload.evidence_ids || []).length) {
          return fail('无证据质询必须说明 missing_evidence');
        }
        return { ok: true };
      case EVENT_TYPES.STANCE_UPDATED:
        if (!isNonEmptyString(payload.participant_id)) return fail('participant_id 不能为空');
        if (!isNonEmptyString(payload.stance)) return fail('stance 不能为空');
        return { ok: true };
      case EVENT_TYPES.DECISION_UPDATED:
        if (!isObject(payload.decision)) return fail('decision.updated 缺少 decision');
        if (!isNonEmptyString(payload.decision.recommendation)) return fail('recommendation 不能为空');
        return { ok: true };
      case EVENT_TYPES.MEETING_COMPLETED:
        return isNonEmptyString(payload.reason) ? { ok: true } : fail('meeting.completed 缺少 reason');
      case EVENT_TYPES.ERROR:
        return isNonEmptyString(payload.message) ? { ok: true } : fail('error 缺少 message');
      default:
        return fail('未知事件类型：' + type);
    }
  }

  function validateEvent(event) {
    if (!isObject(event)) return fail('事件必须是对象');
    if (!isNonEmptyString(event.meeting_id)) return fail('meeting_id 不能为空');
    if (!Number.isInteger(event.seq) || event.seq < 1) return fail('seq 必须是正整数');
    if (EVENT_TYPE_LIST.indexOf(event.type) === -1) return fail('未注册的事件类型：' + event.type);
    if (!isNonEmptyString(event.at)) return fail('at 不能为空');
    if (!isNonEmptyString(event.phase)) return fail('phase 不能为空');
    return validatePayload(event.type, event.payload);
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatTime(value) {
    if (!value) return '--:--';
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) return '--:--';
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  function icon(name) {
    return '<svg aria-hidden="true"><use href="#icon-' + escapeHtml(name) + '"></use></svg>';
  }

  function phaseIndex(phaseId) {
    return PHASES.findIndex(function (phase) { return phase.id === phaseId; });
  }

  /* 发言唯一键：链路 ID + 发言 ID。跨链路同名发言互不合并。 */
  function speechKey(payload) {
    return (payload.chain_id || 'shared') + '::' + payload.speech_id;
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  global.Roundtable = global.Roundtable || {};
  global.Roundtable.contracts = {
    PHASES: PHASES,
    PARTICIPANT_STATUSES: PARTICIPANT_STATUSES,
    CHAIN_STATUSES: CHAIN_STATUSES,
    SPEECH_ACTIONS: SPEECH_ACTIONS,
    EVENT_TYPES: EVENT_TYPES,
    validateEvent: validateEvent,
    escapeHtml: escapeHtml,
    formatTime: formatTime,
    icon: icon,
    phaseIndex: phaseIndex,
    speechKey: speechKey,
    clone: clone
  };
})(window);
