/* 数据适配器：默认使用模拟事件流；?api=1 切换到真实 REST + SSE。 */
(function (global) {
  'use strict';

  var contracts = global.Roundtable.contracts;
  var TYPES = contracts.EVENT_TYPES;
  var ENDPOINTS = {
    meetings: '/api/roundtable/meetings'
  };

  function nowIso() {
    return new Date().toISOString();
  }

  function createMockApi(options) {
    var scenario = global.Roundtable.mock.buildScenario();
    var queue = contracts.clone(scenario.events);
    var seq = 0;
    var timer = null;
    var paused = false;
    var stopped = false;
    var currentPhase = 'lobby';
    var lastEvent = null;
    var armed = false;
    var meetingId = scenario.meeting.id;
    if (options.onSeats) options.onSeats(scenario.meeting.participants);

    function setStatus(status, detail) {
      options.onStatus(status, detail || '');
    }

    function emit(blueprint) {
      seq += 1;
      var event = {
        meeting_id: meetingId,
        seq: seq,
        type: blueprint.type,
        at: nowIso(),
        phase: blueprint.phase,
        payload: contracts.clone(blueprint.payload)
      };
      lastEvent = event;
      if (event.type === TYPES.PHASE_CHANGED) currentPhase = event.payload.phase;
      options.onEvent(event);
      return event;
    }

    function schedule() {
      clearTimeout(timer);
      if (stopped || paused || !queue.length) return;
      timer = setTimeout(function () {
        emit(queue.shift());
        schedule();
      }, queue[0].delay);
    }

    function emitSpeech(participantId, action, claim, text, advance) {
      var speechId = 'S-LIVE-' + Date.now();
      emit({ type: TYPES.SPEECH_STARTED, phase: currentPhase, payload: {
        speech_id: speechId, chain_id: null, participant_id: participantId, action: action, target_claim_id: null
      } });
      emit({ type: TYPES.SPEECH_DELTA, phase: currentPhase, payload: { speech_id: speechId, chain_id: null, delta: text } });
      emit({ type: TYPES.SPEECH_COMPLETED, phase: currentPhase, payload: {
        speech_id: speechId, chain_id: null, claim_id: null, claim: claim, advance: advance,
        evidence_ids: [], target_claim_id: null, resolution: null
      } });
    }

    function start() {
      stopped = false;
      paused = false;
      // 未提交议题前不自动播放，与真实链路保持同样的“等待议题”节奏
      if (!armed) {
        setStatus('ready', '席位已就绪，等待提交议题');
        return;
      }
      setStatus('connected', '模拟事件流');
      schedule();
    }

    function stop() {
      stopped = true;
      clearTimeout(timer);
      setStatus('paused', '已停止');
    }

    function control(action) {
      if (action === 'pause') {
        paused = true;
        clearTimeout(timer);
        setStatus('paused', '会议已暂停');
        return Promise.resolve({ ok: true });
      }
      if (action === 'resume') {
        paused = false;
        setStatus('connected', '会议继续');
        schedule();
        return Promise.resolve({ ok: true });
      }
      if (action === 'advance') {
        clearTimeout(timer);
        while (queue.length) {
          var next = queue[0];
          var reachesNewPhase = next.type === TYPES.PHASE_CHANGED && next.payload.phase !== currentPhase;
          emit(queue.shift());
          if (reachesNewPhase) break;
        }
        schedule();
        return Promise.resolve({ ok: true });
      }
      if (action === 'end') {
        clearTimeout(timer);
        queue = [];
        emit({ type: TYPES.MEETING_COMPLETED, phase: currentPhase, payload: { reason: 'user_ended' } });
        setStatus('paused', '会议已提前结束');
        return Promise.resolve({ ok: true });
      }
      return Promise.reject(new Error('未知控制动作：' + action));
    }

    function sendMessage(text) {
      var clean = String(text || '').trim();
      if (!clean) return Promise.resolve({ ok: false });
      emitSpeech('user', 'user', clean, clean, '推进：等待主持人把它转成约束或问题。');
      var replyId = 'S-HOST-REPLY-' + Date.now();
      queue.unshift(
        { delay: 500, type: TYPES.SPEECH_STARTED, phase: currentPhase, payload: {
          speech_id: replyId, chain_id: null, participant_id: 'host', action: 'question', target_claim_id: null
        } },
        { delay: 120, type: TYPES.SPEECH_DELTA, phase: currentPhase, payload: {
          speech_id: replyId, chain_id: null, delta: '已记录你的插话。后续发言会把它作为新的约束或问题处理。'
        } },
        { delay: 120, type: TYPES.SPEECH_COMPLETED, phase: currentPhase, payload: {
          speech_id: replyId, chain_id: null, claim_id: null,
          claim: '主持人已记录用户插话。', advance: '推进：插话内容会作为下一轮发言的硬约束。',
          evidence_ids: [], target_claim_id: null, resolution: null
        } }
      );
      if (!paused) schedule();
      return Promise.resolve({ ok: true });
    }

    function debug(action) {
      if (action === 'duplicate' && lastEvent) {
        options.onEvent(contracts.clone(lastEvent));
        return;
      }
      if (action === 'invalid') {
        options.onEvent({ meeting_id: meetingId, seq: seq + 1, type: 'speech.unknown', at: nowIso(), phase: currentPhase, payload: {} });
        return;
      }
      if (action === 'disconnect') {
        clearTimeout(timer);
        setStatus('reconnecting', '模拟断线');
        setTimeout(function () {
          if (stopped) return;
          setStatus('connected', '已重连');
          if (lastEvent) options.onEvent(contracts.clone(lastEvent));
          schedule();
        }, 1200);
        return;
      }
      if (action === 'offline') {
        emit({ type: TYPES.PARTICIPANT_STATUS, phase: currentPhase, payload: { participant_id: 'grok', status: 'offline' } });
        setTimeout(function () {
          if (!stopped) emit({ type: TYPES.PARTICIPANT_STATUS, phase: currentPhase, payload: { participant_id: 'grok', status: 'idle' } });
        }, 1800);
        return;
      }
      if (action === 'crosschain') {
        emit({ type: TYPES.SPEECH_STARTED, phase: currentPhase, payload: {
          speech_id: 'S-X-' + Date.now(), chain_id: 'chain-claude', participant_id: 'deepseek',
          action: 'proposal', target_claim_id: null
        } });
        return;
      }
      if (action === 'replay') {
        clearTimeout(timer);
        scenario = global.Roundtable.mock.buildScenario();
        queue = contracts.clone(scenario.events);
        seq = 0;
        lastEvent = null;
        currentPhase = 'lobby';
        paused = false;
        armed = true;
        options.onReset();
        start();
      }
    }

    return {
      mode: 'mock',
      start: start,
      stop: stop,
      control: control,
      sendMessage: sendMessage,
      createMeeting: function (payload) {
        clearTimeout(timer);
        scenario = global.Roundtable.mock.buildScenario();
        if (payload && payload.topic) scenario.meeting.topic = payload.topic;
        if (payload && payload.goal) scenario.meeting.goal = payload.goal;
        if (payload && payload.max_rounds) scenario.meeting.max_rounds = payload.max_rounds;
        queue = contracts.clone(scenario.events);
        seq = 0;
        lastEvent = null;
        currentPhase = 'lobby';
        armed = true;
        start();
        return Promise.resolve({ ok: true });
      },
      debug: debug
    };
  }

  function request(path, options) {
    options = options || {};
    options.headers = Object.assign({}, options.headers || {});
    if (options.method && options.method !== 'GET') {
      options.headers['X-Roundtable-CSRF'] = '1';
    }
    return fetch(path, options).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        if (!response.ok) throw new Error(body.message || '请求失败：' + response.status);
        return body;
      });
    });
  }

  function createRealApi(options) {
    var meetingId = options.meetingId;
    var source = null;
    var finished = false;

    function endpoint(suffix) {
      return ENDPOINTS.meetings + (meetingId ? '/' + encodeURIComponent(meetingId) : '') + (suffix || '');
    }

    function applySnapshot(snapshot) {
      options.onEvent({
        meeting_id: snapshot.id,
        seq: 1,
        type: TYPES.MEETING_CREATED,
        at: snapshot.created_at || nowIso(),
        phase: snapshot.phase || 'lobby',
        payload: { meeting: snapshot }
      });
    }

    function connect() {
      source = new EventSource(endpoint('/events'));
      source.onopen = function () { options.onStatus('connected', '实时事件流'); };
      source.onmessage = function (message) {
        try {
          var event = JSON.parse(message.data);
          options.onEvent(event);
          if (event.type === TYPES.MEETING_COMPLETED) {
            finished = true;
            source.close();
            options.onStatus('ended', '会议已结束');
          }
        }
        catch (error) {
          options.onError('无法解析 SSE 事件：' + error.message);
        }
      };
      source.onerror = function () {
        if (finished) return;
        options.onStatus('reconnecting', '连接中断，正在重连');
      };
    }

    function loadSeats() {
      return request('/api/roundtable/seats').then(function (response) {
        var seats = (response.data && response.data.participants) || [];
        if (options.onSeats) options.onSeats(seats);
        if (seats.length < 2) {
          var error = new Error('尚未配置可用席位：请管理员先添加 API 槽口，并绑定至少两个启用席位。');
          error.code = 'SETUP_REQUIRED';
          throw error;
        }
        return seats;
      });
    }

    function loadMeeting() {
      return request(endpoint('')).then(function (response) {
        applySnapshot(response.data || response);
        connect();
      });
    }

    function start() {
      if (meetingId) {
        return loadMeeting().catch(handleStartError);
      }
      return loadSeats().then(function () {
        options.onStatus('ready', '席位已就绪，等待提交议题');
      }).catch(handleStartError);
    }

    function handleStartError(error) {
      if (error.code === 'SETUP_REQUIRED') {
        options.onStatus('setup', '等待管理员配置');
        options.onSetupRequired(error.message);
        return;
      }
      options.onStatus('error', error.message);
      options.onError(error.message);
    }

    function createMeeting(payload) {
      if (!payload || !payload.topic) return Promise.reject(new Error('请填写议题'));
      if (!payload.participants || payload.participants.length < 2) return Promise.reject(new Error('至少选择两个席位'));
      if (source) { source.close(); source = null; }
      finished = false;
      return request(ENDPOINTS.meetings, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).then(function (response) {
        meetingId = response.data && response.data.id;
        return loadMeeting();
      }).catch(function (error) {
        options.onStatus('error', error.message);
        throw error;
      });
    }

    function stop() {
      if (source) source.close();
      source = null;
      options.onStatus('paused', '已断开');
    }

    function control(action) {
      return request(endpoint('/controls'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: action })
      });
    }

    function sendMessage(text) {
      return request(endpoint('/messages'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: text })
      });
    }

    return {
      mode: 'api',
      start: start,
      stop: stop,
      control: control,
      sendMessage: sendMessage,
      createMeeting: createMeeting,
      debug: function () {}
    };
  }

  function create(options) {
    return options.mode === 'api' ? createRealApi(options) : createMockApi(options);
  }

  global.Roundtable.api = {
    create: create,
    ENDPOINTS: ENDPOINTS
  };
})(window);
