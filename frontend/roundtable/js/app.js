/* 页面控制器：事件归约、链路隔离、幂等重放、用户操作、音效与移动端视图。 */
(function (global) {
  'use strict';

  var contracts = global.Roundtable.contracts;
  var customize = global.Roundtable.customize;
  var TYPES = contracts.EVENT_TYPES;
  var escapeHtml = contracts.escapeHtml;
  var query = new URLSearchParams(global.location.search);

  function createState() {
    return {
      meeting: null,
      phase: 'lobby',
      round: 0,
      loading: true,
      setupRequired: '',
      readyToStart: false,
      availableSeats: [],
      participants: {},
      participantOrder: [],
      chains: {},
      chainOrder: [],
      speeches: {},
      speechOrder: [],
      evidence: {},
      challenges: {},
      decision: null,
      decisionSeq: 0,
      activeSpeechKey: null,
      focusParticipant: null,
      completed: false,
      host: { status: 'idle', bubble: '' }
    };
  }

  var state = createState();
  var seenSeq = {};
  var api = null;
  var paused = false;
  var soundOn = false;
  var audioContext = null;
  var endArmed = false;
  var endTimer = null;

  function byId(id) {
    return document.getElementById(id);
  }

  function toast(message, tone) {
    var box = byId('rtToast');
    box.textContent = message;
    box.dataset.tone = tone || 'info';
    box.hidden = false;
    clearTimeout(box._timer);
    box._timer = setTimeout(function () { box.hidden = true; }, 3600);
  }

  function playCue(type) {
    if (!soundOn) return;
    var AudioCtx = global.AudioContext || global.webkitAudioContext;
    if (!AudioCtx) return;
    audioContext = audioContext || new AudioCtx();
    var now = audioContext.currentTime;
    var tones = type === 'gavel' ? [[150, 0.08], [110, 0.12]] : type === 'stamp' ? [[90, 0.2]] : [[520, 0.06]];
    tones.forEach(function (tone, index) {
      var oscillator = audioContext.createOscillator();
      var gain = audioContext.createGain();
      oscillator.type = type === 'card' ? 'triangle' : 'sine';
      oscillator.frequency.value = tone[0];
      gain.gain.setValueAtTime(0.0001, now + index * 0.1);
      gain.gain.exponentialRampToValueAtTime(0.12, now + index * 0.1 + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + index * 0.1 + tone[1]);
      oscillator.connect(gain);
      gain.connect(audioContext.destination);
      oscillator.start(now + index * 0.1);
      oscillator.stop(now + index * 0.1 + tone[1] + 0.02);
    });
  }

  function setConnection(status, detail) {
    var node = byId('rtConnection');
    var labels = { connected: '实时连接', paused: '已暂停', ended: '会议已结束', setup: '待配置', ready: '等待议题', reconnecting: '重连中', error: '连接异常', connecting: '连接中' };
    node.dataset.status = status;
    node.textContent = labels[status] || status;
    node.title = detail || '';
  }

  /* 链路隔离：模型发言必须落在自己那条链路上，主持与插话走公共通道。 */
  function chainOwner(chainId) {
    var chain = state.chains[chainId];
    return chain ? chain.participant_id : null;
  }

  function assertChain(participantId, chainId) {
    if (participantId === 'host' || participantId === 'user') return true;
    if (!chainId) {
      toast('席位发言缺少独立链路，已丢弃该事件。', 'error');
      return false;
    }
    var owner = chainOwner(chainId);
    if (!owner) {
      toast('未知链路 ' + chainId + '，已丢弃该事件。', 'error');
      return false;
    }
    if (owner !== participantId) {
      toast('链路串线：' + participantId + ' 的发言出现在 ' + chainId + '，已丢弃。', 'error');
      return false;
    }
    return true;
  }

  function createSpeech(event, payload) {
    return {
      key: contracts.speechKey(payload),
      id: payload.speech_id,
      chainId: payload.chain_id || null,
      participantId: payload.participant_id,
      action: payload.action,
      targetClaimId: payload.target_claim_id || null,
      claim: '',
      advance: '',
      text: '',
      evidenceIds: [],
      resolution: null,
      challengeId: null,
      missingEvidence: '',
      verification: '',
      streaming: true,
      phase: event.phase,
      at: event.at
    };
  }

  function findChallengeSpeech(challengerId, targetClaimId) {
    for (var index = state.speechOrder.length - 1; index >= 0; index -= 1) {
      var speech = state.speeches[state.speechOrder[index]];
      if (speech && speech.action === 'challenge' && speech.participantId === challengerId && speech.targetClaimId === targetClaimId) return speech;
    }
    return null;
  }

  function applyChallenge(event, payload) {
    state.challenges[payload.challenge_id] = payload;
    var speech = findChallengeSpeech(payload.challenger_id, payload.target_claim_id);
    if (!speech) {
      speech = {
        key: 'challenge::' + payload.challenge_id,
        id: 'CH-' + payload.challenge_id,
        chainId: null,
        participantId: payload.challenger_id,
        action: 'challenge',
        targetClaimId: payload.target_claim_id,
        claim: payload.reason,
        advance: '',
        text: payload.missing_evidence ? '缺少证据：' + payload.missing_evidence : '质询已记录。',
        evidenceIds: [],
        resolution: null,
        challengeId: payload.challenge_id,
        missingEvidence: '',
        verification: '',
        streaming: false,
        phase: event.phase,
        at: event.at
      };
      state.speeches[speech.key] = speech;
      state.speechOrder.push(speech.key);
    }
    speech.challengeId = payload.challenge_id;
    speech.missingEvidence = payload.missing_evidence || '';
    speech.verification = payload.verification || '';
    speech.evidenceIds = Array.from(new Set((speech.evidenceIds || []).concat(payload.evidence_ids || [])));
    if (!(payload.evidence_ids || []).length) speech.resolution = 'reserved';
  }

  function applyEvent(event) {
    var validation = contracts.validateEvent(event);
    if (!validation.ok) {
      if (query.get('debug') === '1') console.error('非法圆桌事件', validation.error, event);
      toast('收到无法识别的事件，已保留当前状态。', 'error');
      return false;
    }
    if (seenSeq[event.seq]) return false;
    seenSeq[event.seq] = true;

    var payload = event.payload;
    var key;
    var speech;
    switch (event.type) {
      case TYPES.MEETING_CREATED:
        customize.captureDefaults(payload.meeting);
        customize.applyToMeeting(payload.meeting);
        state.meeting = payload.meeting;
        state.loading = false;
        state.phase = payload.meeting.phase || 'lobby';
        state.round = payload.meeting.current_round || 0;
        state.participantOrder = payload.meeting.participants.map(function (item) {
          state.participants[item.id] = item;
          return item.id;
        });
        state.chainOrder = (payload.meeting.chains || []).map(function (chain) {
          state.chains[chain.id] = chain;
          return chain.id;
        });
        break;
      case TYPES.PHASE_CHANGED:
        state.phase = payload.phase;
        state.round = payload.round == null ? state.round : payload.round;
        state.host.bubble = '';
        playCue('gavel');
        break;
      case TYPES.PARTICIPANT_STATUS:
        if (payload.participant_id === 'host') state.host.status = payload.status;
        else if (state.participants[payload.participant_id]) state.participants[payload.participant_id].status = payload.status;
        break;
      case TYPES.CHAIN_UPDATED:
        if (!state.chains[payload.chain_id]) {
          toast('未知链路状态更新：' + payload.chain_id, 'error');
          return false;
        }
        state.chains[payload.chain_id].status = payload.status;
        state.chains[payload.chain_id].detail = payload.detail || '';
        break;
      case TYPES.SPEECH_STARTED:
        if (!assertChain(payload.participant_id, payload.chain_id)) return false;
        key = contracts.speechKey(payload);
        state.speeches[key] = createSpeech(event, payload);
        state.speechOrder.push(key);
        state.activeSpeechKey = key;
        if (payload.participant_id === 'host') state.host.status = 'speaking';
        break;
      case TYPES.SPEECH_DELTA:
        key = contracts.speechKey(payload);
        speech = state.speeches[key];
        if (!speech) {
          toast('收到未知链路的发言片段，已丢弃。', 'error');
          return false;
        }
        speech.text += payload.delta;
        break;
      case TYPES.SPEECH_COMPLETED:
        key = contracts.speechKey(payload);
        speech = state.speeches[key];
        if (!speech) {
          toast('收到未知链路的发言结论，已丢弃。', 'error');
          return false;
        }
        speech.claim = payload.claim;
        speech.claimId = payload.claim_id;
        speech.advance = payload.advance;
        speech.evidenceIds = payload.evidence_ids || [];
        speech.targetClaimId = payload.target_claim_id || speech.targetClaimId;
        speech.resolution = payload.resolution || speech.resolution;
        speech.streaming = false;
        if (speech.participantId === 'host') state.host.bubble = speech.text;
        if (state.activeSpeechKey === key) state.activeSpeechKey = null;
        playCue('card');
        break;
      case TYPES.EVIDENCE_ADDED:
        state.evidence[payload.evidence.id] = payload.evidence;
        playCue('card');
        break;
      case TYPES.CHALLENGE_CREATED:
        applyChallenge(event, payload);
        break;
      case TYPES.STANCE_UPDATED:
        if (state.participants[payload.participant_id]) state.participants[payload.participant_id].stance = payload.stance;
        break;
      case TYPES.DECISION_UPDATED:
        state.decision = payload.decision;
        state.decisionSeq = event.seq;
        if (global.matchMedia('(max-width: 1020px)').matches) switchMobileView('settlement');
        playCue('stamp');
        break;
      case TYPES.MEETING_COMPLETED:
        state.completed = true;
        state.activeSpeechKey = null;
        state.host.status = 'idle';
        state.participantOrder.forEach(function (id) { state.participants[id].status = 'idle'; });
        state.chainOrder.forEach(function (id) { state.chains[id].status = 'closed'; });
        if (!state.decision) {
          state.decision = {
            status: 'deferred',
            recommendation: '会议提前结束，尚未形成结论。',
            rationale: '当前信息或讨论轮次不足，不能把未收敛的观点包装成共识。',
            consensus: [], dissent: [], unknowns: ['当前议题尚未完成收敛'],
            revisit_conditions: ['补充信息后重新召开会议'], next_actions: ['保留当前发言记录并补充关键事实']
          };
          state.decisionSeq = event.seq;
        }
        break;
      case TYPES.ERROR:
        toast(payload.message, 'error');
        break;
      default:
        return false;
    }
    renderAll();
    return true;
  }

  function renderControls() {
    var disabled = state.completed || state.loading || Boolean(state.setupRequired) || !state.meeting;
    var canCreateMeeting = state.availableSeats.length >= 2 && !state.loading && !state.setupRequired;
    byId('rtTopicButton').disabled = !canCreateMeeting;
    byId('rtAdvanceButton').disabled = disabled;
    byId('rtPauseButton').disabled = disabled;
    byId('rtEndButton').disabled = disabled;
    byId('rtMessageInput').disabled = disabled;
    var sendButton = byId('rtMessageForm').querySelector('button[type="submit"]');
    if (sendButton) sendButton.disabled = disabled;
    byId('rtPauseLabel').textContent = paused ? '继续' : '暂停';
    byId('rtPauseIcon').setAttribute('href', paused ? '#icon-play' : '#icon-pause');
    byId('rtMeetingCode').textContent = state.meeting ? state.meeting.id : '会议未开始';
    byId('rtSigil').dataset.active = String(Boolean(state.activeSpeechKey));
  }

  function renderAll() {
    global.Roundtable.stage.render(state);
    global.Roundtable.timeline.render(state);
    global.Roundtable.settlement.render(state);
    renderControls();
    updateScrollHints();
  }

  /* 面板内容超出可视区时，在底部显示向下箭头；滚到底后自动隐藏。 */
  function updateScrollHints() {
    Array.prototype.forEach.call(document.querySelectorAll('.rt-panel'), function (panel) {
      var scroller = panel.querySelector('.rt-panel-scroll');
      var hint = panel.querySelector('[data-scroll-hint]');
      if (!scroller || !hint) return;
      var remaining = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
      var scrollable = remaining > 12;
      hint.hidden = !scrollable;
      panel.dataset.scrollable = String(scrollable);
    });
  }

  function bindScrollHints() {
    Array.prototype.forEach.call(document.querySelectorAll('.rt-panel'), function (panel) {
      var scroller = panel.querySelector('.rt-panel-scroll');
      var hint = panel.querySelector('[data-scroll-hint]');
      if (!scroller || !hint) return;
      scroller.addEventListener('scroll', updateScrollHints, { passive: true });
      hint.addEventListener('click', function () {
        scroller.scrollTo({ top: scroller.scrollTop + scroller.clientHeight * 0.75, behavior: 'smooth' });
      });
    });
    global.addEventListener('resize', updateScrollHints);
  }

  function reset(keepSeats) {
    var seats = keepSeats ? state.availableSeats : [];
    state = createState();
    seenSeq = {};
    paused = false;
    endArmed = false;
    if (seats.length) {
      state.availableSeats = seats;
      state.loading = false;
      state.readyToStart = seats.length >= 2;
    }
    renderAll();
  }

  function runControl(action) {
    return api.control(action).catch(function (error) {
      toast(error.message || '操作失败', 'error');
    });
  }

  function switchMobileView(view) {
    document.body.dataset.mobileView = view;
    Array.prototype.forEach.call(document.querySelectorAll('.rt-mobile-tabs button'), function (item) {
      var active = item.dataset.view === view;
      item.classList.toggle('is-active', active);
      item.setAttribute('aria-current', active ? 'true' : 'false');
    });
  }

  function focusParticipant(participantId) {
    var item = state.participants[participantId];
    if (!item || !item.persona) return;
    state.focusParticipant = participantId;
    toast(item.name + '：' + item.persona.trait + '；' + item.persona.quirk + '。义务：' + item.persona.duty, 'info');
    renderAll();
  }

  /* 自定义：改名字、模型名或立绘，立即生效并写入本机存储。 */
  function applyParticipantPatch(participantId, patch) {
    var item = state.participants[participantId];
    if (!item) return;
    Object.keys(patch).forEach(function (key) { item[key] = patch[key]; });
    var saved = customize.setParticipant(participantId, patch);
    if (!saved) toast('本机存储已满，这次修改只在本页有效。', 'error');
    var seat = document.querySelector('.rt-seat[data-participant="' + participantId + '"]');
    if (seat) {
      var nameNode = seat.querySelector('.rt-seat-plate strong');
      var modelNode = seat.querySelector('.rt-seat-plate b');
      if (nameNode) nameNode.textContent = item.name;
      if (modelNode) modelNode.textContent = item.model;
    }
    renderAll();
  }

  function renderCustomizePanel() {
    var box = byId('rtCustomSeats');
    box.innerHTML = state.participantOrder.map(function (id) {
      var item = state.participants[id];
      return '<div class="rt-custom-seat" data-participant="' + escapeHtml(id) + '">' +
        '<img src="' + escapeHtml(item.avatar) + '" alt="">' +
        '<div class="rt-custom-fields">' +
          '<div class="rt-custom-row">' +
            '<label>名字<input type="text" data-field="name" maxlength="12" value="' + escapeHtml(item.name) + '"></label>' +
            '<label>模型<input type="text" data-field="model" maxlength="20" value="' + escapeHtml(item.model) + '"></label>' +
          '</div>' +
          '<label>立绘地址<input type="text" data-field="avatar" value="' + escapeHtml(item.avatar) + '"></label>' +
          '<div class="rt-custom-btns">' +
            '<button type="button" data-action="upload">上传图片</button>' +
            '<button type="button" data-action="reset">恢复默认</button>' +
            '<input type="file" accept="image/*" data-field="file" hidden>' +
          '</div>' +
        '</div>' +
      '</div>';
    }).join('');

    var theme = customize.read().theme;
    Array.prototype.forEach.call(document.querySelectorAll('input[name="rtTheme"]'), function (input) {
      input.checked = input.value === theme;
    });
  }

  function openCustomize() {
    if (!state.meeting) {
      toast('会议开始后才能自定义席位。', 'info');
      return;
    }
    renderCustomizePanel();
    var dialog = byId('rtCustomizeDialog');
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute('open', 'open');
  }

  function bindCustomize() {
    byId('rtCustomizeButton').addEventListener('click', openCustomize);

    byId('rtCustomizeDialog').addEventListener('change', function (event) {
      var target = event.target;
      if (target.name === 'rtTheme') {
        customize.setTheme(target.value);
        return;
      }
      if (!target.dataset || target.dataset.field !== 'file') return;
      var seat = target.closest('.rt-custom-seat');
      var file = target.files && target.files[0];
      if (!seat || !file) return;
      customize.fileToDataUrl(file).then(function (dataUrl) {
        applyParticipantPatch(seat.dataset.participant, { avatar: dataUrl });
        renderCustomizePanel();
        toast('立绘已更新。', 'info');
      }).catch(function (error) {
        toast(error.message || '上传失败', 'error');
      });
    });

    byId('rtCustomSeats').addEventListener('input', function (event) {
      var target = event.target;
      if (!target.dataset || !target.dataset.field || target.dataset.field === 'file') return;
      var seat = target.closest('.rt-custom-seat');
      if (!seat) return;
      var value = target.value.trim();
      if (!value) return;
      var patch = {};
      patch[target.dataset.field] = value;
      applyParticipantPatch(seat.dataset.participant, patch);
    });

    byId('rtCustomSeats').addEventListener('click', function (event) {
      var button = event.target.closest ? event.target.closest('button[data-action]') : null;
      if (!button) return;
      var seat = button.closest('.rt-custom-seat');
      if (!seat) return;
      var participantId = seat.dataset.participant;
      if (button.dataset.action === 'upload') {
        seat.querySelector('input[type="file"]').click();
        return;
      }
      if (button.dataset.action === 'reset') {
        customize.restoreParticipant(state.meeting, participantId);
        renderAll();
        renderCustomizePanel();
        toast('已恢复该席位默认设置。', 'info');
      }
    });

    byId('rtCustomResetAll').addEventListener('click', function () {
      customize.clearAll(state.meeting);
      renderAll();
      renderCustomizePanel();
      toast('已恢复全部默认设置。', 'info');
    });
  }

  function bindControls() {
    byId('rtMessageForm').addEventListener('submit', function (event) {
      event.preventDefault();
      var input = byId('rtMessageInput');
      var text = input.value.trim();
      if (!text) return;
      api.sendMessage(text).then(function () { input.value = ''; }).catch(function (error) { toast(error.message, 'error'); });
    });

    byId('rtAdvanceButton').addEventListener('click', function () { runControl('advance'); });

    byId('rtPauseButton').addEventListener('click', function () {
      paused = !paused;
      runControl(paused ? 'pause' : 'resume').then(renderControls);
    });

    byId('rtEndButton').addEventListener('click', function () {
      var button = byId('rtEndButton');
      if (!endArmed) {
        endArmed = true;
        button.lastChild.textContent = ' 再点一次结束';
        endTimer = setTimeout(function () {
          endArmed = false;
          button.lastChild.textContent = ' 结束会议';
        }, 2400);
        return;
      }
      clearTimeout(endTimer);
      endArmed = false;
      button.lastChild.textContent = ' 结束会议';
      runControl('end');
    });

    byId('rtSoundToggle').addEventListener('click', function () {
      soundOn = !soundOn;
      var button = byId('rtSoundToggle');
      button.setAttribute('aria-pressed', String(soundOn));
      button.setAttribute('aria-label', soundOn ? '关闭音效' : '开启音效');
      button.querySelector('use').setAttribute('href', soundOn ? '#icon-sound' : '#icon-mute');
      if (soundOn) playCue('card');
    });

    byId('rtCreditsButton').addEventListener('click', function () {
      var dialog = byId('rtCreditsDialog');
      if (dialog.showModal) dialog.showModal();
      else dialog.setAttribute('open', 'open');
    });

    byId('rtSeats').addEventListener('click', function (event) {
      var seat = event.target.closest ? event.target.closest('.rt-seat') : null;
      if (seat) focusParticipant(seat.dataset.participant);
    });

    byId('rtSeats').addEventListener('keydown', function (event) {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      var seat = event.target.closest ? event.target.closest('.rt-seat') : null;
      if (!seat) return;
      event.preventDefault();
      focusParticipant(seat.dataset.participant);
    });

    Array.prototype.forEach.call(document.querySelectorAll('.rt-mobile-tabs button'), function (button) {
      button.addEventListener('click', function () {
        switchMobileView(button.dataset.view);
      });
    });

    Array.prototype.forEach.call(document.querySelectorAll('.rt-filter button'), function (button) {
      button.addEventListener('click', function () {
        global.Roundtable.timeline.setFilter(button.dataset.filter);
        Array.prototype.forEach.call(document.querySelectorAll('.rt-filter button'), function (item) {
          item.classList.toggle('is-active', item === button);
        });
        global.Roundtable.timeline.render(state);
      });
    });

    Array.prototype.forEach.call(document.querySelectorAll('[data-debug]'), function (button) {
      button.addEventListener('click', function () { api.debug(button.dataset.debug); });
    });
  }

  function topicLines(value) {
    return String(value || '').split('\n').map(function (item) { return item.trim(); }).filter(Boolean).slice(0, 10);
  }

  function renderTopicSeats() {
    var box = byId('rtTopicSeats');
    box.innerHTML = state.availableSeats.map(function (item, index) {
      return '<label class="rt-topic-seat" style="--role:' + escapeHtml(item.color || 'var(--rt-brass)') + '">' +
        '<input type="checkbox" value="' + escapeHtml(item.id) + '"' + (index < 6 ? ' checked' : '') + '>' +
        '<img src="' + escapeHtml(item.avatar || 'assets/characters/placeholder.svg') + '" alt="">' +
        '<span><strong>' + escapeHtml(item.name) + '</strong><small>' + escapeHtml(item.model || item.role || '已配置席位') + '</small></span>' +
      '</label>';
    }).join('');
  }

  function openTopicDialog() {
    if (state.availableSeats.length < 2) {
      toast(state.setupRequired || '席位尚未配置完成。', 'error');
      return;
    }
    byId('rtTopicForm').reset();
    renderTopicSeats();
    byId('rtTopicDialog').showModal();
  }

  function bindTopic() {
    byId('rtTopicButton').addEventListener('click', openTopicDialog);
    byId('rtTopicCancel').addEventListener('click', function () { byId('rtTopicDialog').close(); });
    byId('rtTopicForm').addEventListener('submit', function (event) {
      event.preventDefault();
      var topic = byId('rtTopicInput').value.trim();
      var participants = Array.prototype.filter.call(
        byId('rtTopicSeats').querySelectorAll('input[type="checkbox"]'),
        function (input) { return input.checked; }
      ).map(function (input) { return input.value; });
      if (!topic) {
        toast('请先填写议题。', 'error');
        return;
      }
      if (participants.length < 2) {
        toast('至少选择两个席位。', 'error');
        return;
      }
      var payload = {
        topic: topic,
        goal: byId('rtTopicGoal').value.trim(),
        constraints: topicLines(byId('rtTopicConstraints').value),
        success_criteria: topicLines(byId('rtTopicSuccess').value),
        max_rounds: Number(byId('rtTopicRounds').value) || 2,
        participants: participants
      };
      reset(true);
      state.readyToStart = false;
      state.loading = true;
      renderAll();
      api.createMeeting(payload).then(function () {
        byId('rtTopicDialog').close();
        toast('议题已提交，议事开始。', 'info');
      }).catch(function (error) {
        state.loading = false;
        state.readyToStart = true;
        renderAll();
        toast(error.message || '创建会议失败。', 'error');
      });
    });
  }

  function start() {
    customize.applyTheme();
    bindControls();
    bindTopic();
    bindCustomize();
    bindScrollHints();
    renderAll();
    var useApi = query.get('api') === '1' || global.location.pathname.indexOf('/roundtable') === 0;
    api = global.Roundtable.api.create({
      mode: useApi ? 'api' : 'mock',
      meetingId: query.get('meeting'),
      topic: query.get('topic') || '',
      participantIds: ['deepseek', 'claude', 'gpt', 'gemini', 'kimi', 'grok'],
      onSeats: function (seats) {
        state.availableSeats = seats || [];
        state.loading = false;
        state.readyToStart = state.availableSeats.length >= 2;
        if (state.readyToStart) {
          state.setupRequired = '';
          renderTopicSeats();
        }
        renderAll();
      },
      onEvent: applyEvent,
      onStatus: function (status, detail) {
        setConnection(status, detail);
        if (status === 'paused') paused = true;
        if (status === 'connected' || status === 'ready') paused = false;
        renderControls();
      },
      onError: function (message) { toast(message, 'error'); },
      onSetupRequired: function (message) {
        state.loading = false;
        state.setupRequired = message;
        renderAll();
      },
      onReset: reset
    });
    global.addEventListener('resize', function () {
      global.Roundtable.settlement.render(state);
    });
    byId('rtDebugBar').hidden = query.get('debug') !== '1';
    document.body.dataset.debug = query.get('debug') === '1' ? '1' : '0';
    setConnection('connecting', useApi ? '连接后端' : '启动模拟会议');
    api.start();
  }

  global.RoundtableDebug = {
    getState: function () { return state; },
    applyEvent: applyEvent,
    control: function (action) { return runControl(action); },
    debug: function (action) { return api.debug(action); }
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})(window);
