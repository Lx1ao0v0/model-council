/* 舞台渲染：阶段轨、席位与链路徽章、主持人、桌面发言卷、议题简报与席位档案。 */
(function (global) {
  'use strict';

  var contracts = global.Roundtable.contracts;
  var escapeHtml = contracts.escapeHtml;

  function byId(id) {
    return document.getElementById(id);
  }

  function chainOf(state, participantId) {
    var id = state.chainOrder.find(function (chainId) {
      return state.chains[chainId] && state.chains[chainId].participant_id === participantId;
    });
    return id ? state.chains[id] : null;
  }

  function chainShort(chain) {
    if (!chain) return '无链路';
    if (chain.provider) return chain.provider.split('·').pop().trim();
    return chain.id;
  }

  function renderPhaseTrack(state) {
    var activeIndex = contracts.phaseIndex(state.phase);
    var lastIndex = contracts.PHASES.length - 1;
    byId('rtPhaseTrack').innerHTML = contracts.PHASES.map(function (phase, index) {
      var className = 'rt-phase-step';
      var label = phase.label;
      if (index < activeIndex || (state.completed && index < lastIndex)) className += ' is-done';
      if (index === activeIndex && !state.completed) className += ' is-active';
      if (state.completed && index === lastIndex) {
        className += ' is-active is-complete';
        label = '已裁定';
      }
      return '<div class="' + className + '" data-phase="' + phase.id + '">' +
        '<span class="rt-phase-token">' + (index + 1) + '</span>' +
        '<span class="rt-phase-label">' + escapeHtml(label) + '</span>' +
        '</div>';
    }).join('');
  }

  function seatSignature(state) {
    return state.participantOrder.map(function (id) {
      var item = state.participants[id] || {};
      return id + ':' + (item.avatar || '');
    }).join('|');
  }

  function seatPlateTip(item) {
    // 悬停能看到职责与实际调用的型号，防止席位名字和真实模型对不上却看不出来
    return [item.role, item.model_id && item.model_id !== item.model ? '实际型号 ' + item.model_id : '']
      .filter(Boolean).join(' · ');
  }

  function buildSeat(item) {
    return '<article class="rt-seat" tabindex="0" role="button" aria-label="' + escapeHtml(item.name + '，' + item.model) + '"' +
      ' data-participant="' + escapeHtml(item.id) + '" style="--role:' + escapeHtml(item.color) + '">' +
      '<div class="rt-seat-card">' +
        '<div class="rt-seat-top">' +
          '<span class="rt-seat-chain"></span>' +
          '<span class="rt-seat-status"></span>' +
        '</div>' +
        '<img src="' + escapeHtml(item.avatar) + '" alt="' + escapeHtml(item.name) + '，' + escapeHtml(item.model) + ' 席位">' +
        '<div class="rt-seat-plate"><strong>' + escapeHtml(item.name) + '</strong>' +
          '<span title="' + escapeHtml(seatPlateTip(item)) + '"><b>' + escapeHtml(item.model) + '</b></span></div>' +
      '</div>' +
    '</article>';
  }

  function skeletonSeat() {
    return '<article class="rt-seat is-skeleton">' +
      '<div class="rt-seat-card">' +
        '<div class="rt-seat-top"><span class="rt-skeleton rt-sk-chip"></span><span class="rt-skeleton rt-sk-chip"></span></div>' +
        '<div class="rt-skeleton rt-sk-portrait"></div>' +
        '<div class="rt-seat-plate"><span class="rt-skeleton rt-sk-line"></span><span class="rt-skeleton rt-sk-line is-short"></span></div>' +
      '</div>' +
    '</article>';
  }

  /* 席位结构只在参会阵容变化时重建，避免每次事件都重新加载立绘。 */
  function renderSeats(state) {
    var seats = byId('rtSeats');
    if (!state.participantOrder.length) {
      if (state.readyToStart && state.availableSeats.length) {
        var readySignature = state.availableSeats.map(function (item) { return item.id + ':' + (item.avatar || ''); }).join('|');
        if (seats.dataset.signature !== readySignature) {
          seats.innerHTML = state.availableSeats.map(function (item) {
            return buildSeat({ id: item.id, name: item.name, model: item.model || '待发言', role: item.role || '', avatar: item.avatar || 'assets/characters/placeholder.svg', color: item.color || 'var(--rt-brass)' });
          }).join('');
          seats.dataset.signature = readySignature;
        }
        return;
      }
      if (state.setupRequired) {
        if (seats.dataset.signature !== 'setup') {
          seats.innerHTML = new Array(6).fill(
            '<article class="rt-seat is-empty"><div class="rt-seat-card"><div class="rt-seat-plate"><strong>空席位</strong><span>待配置 API</span></div></div></article>'
          ).join('');
          seats.dataset.signature = 'setup';
        }
        return;
      }
      if (seats.dataset.signature !== 'skeleton') {
        seats.innerHTML = new Array(6).fill(skeletonSeat()).join('');
        seats.dataset.signature = 'skeleton';
      }
      return;
    }
    var signature = seatSignature(state);
    if (seats.dataset.signature !== signature) {
      seats.innerHTML = state.participantOrder.map(function (id) {
        return buildSeat(state.participants[id]);
      }).join('');
      seats.dataset.signature = signature;
    }

    state.participantOrder.forEach(function (id) {
      var item = state.participants[id];
      var node = seats.querySelector('[data-participant="' + id + '"]');
      if (!node) return;
      var chain = chainOf(state, id);
      node.dataset.status = item.status;
      node.dataset.focus = String(state.focusParticipant === id);
      node.setAttribute('aria-label', item.name + '，' + item.model);
      node.querySelector('.rt-seat-status').textContent = contracts.PARTICIPANT_STATUSES[item.status] || item.status;
      node.querySelector('.rt-seat-plate strong').textContent = item.name;
      node.querySelector('.rt-seat-plate b').textContent = item.model;
      var chainNode = node.querySelector('.rt-seat-chain');
      chainNode.textContent = chainShort(chain);
      chainNode.dataset.status = chain ? chain.status : 'idle';
    });
  }

  function renderHost(state) {
    var host = byId('rtHost');
    var bubble = byId('rtHostBubble');
    host.dataset.status = state.host.status;
    if (state.host.bubble) {
      bubble.hidden = false;
      bubble.textContent = state.host.bubble;
    } else {
      bubble.hidden = true;
      bubble.textContent = '';
    }
  }

  function currentSpeech(state) {
    if (state.activeSpeechKey && state.speeches[state.activeSpeechKey]) return state.speeches[state.activeSpeechKey];
    for (var index = state.speechOrder.length - 1; index >= 0; index -= 1) {
      var speech = state.speeches[state.speechOrder[index]];
      if (speech && speech.action !== 'user') return speech;
    }
    return null;
  }

  function chip(tone, iconName, text) {
    return '<span class="rt-chip" data-tone="' + tone + '">' + contracts.icon(iconName) + escapeHtml(text) + '</span>';
  }

  function renderTable(state) {
    var speech = currentSpeech(state);
    var card = byId('rtTableCard');
    var skeleton = byId('rtTableSkeleton');
    var loading = Boolean(state.loading) && !speech && !state.setupRequired && !state.readyToStart;
    card.classList.toggle('is-loading', loading);
    skeleton.hidden = !loading;

    var label = byId('rtTableLabel');
    var title = byId('rtTableTitle');
    var text = byId('rtTableText');
    var evidenceBox = byId('rtTableEvidence');

    if (state.readyToStart) {
      label.textContent = '等待议题';
      title.textContent = '点击右上角「新建议题」开始';
      text.textContent = '填写问题、目标和约束后，席位将沿各自独立链路发言。';
      evidenceBox.innerHTML = '';
      return;
    }

    if (state.setupRequired) {
      label.textContent = '配置提醒';
      title.textContent = '请先配置 API 槽口并绑定席位';
      text.textContent = state.setupRequired;
      evidenceBox.innerHTML = '';
      return;
    }

    if (!speech) {
      label.textContent = state.phase === 'lobby' ? '等待开场' : '等待发言';
      title.textContent = state.phase === 'lobby' ? '主持人正在整理议题' : '席位正在准备';
      text.textContent = '席位入座后，将先各自独立给出方案。';
      evidenceBox.innerHTML = '';
      return;
    }

    var actor = speech.participantId === 'host' ? '小议' : (state.participants[speech.participantId] || {}).name || '你';
    var actionLabel = contracts.SPEECH_ACTIONS[speech.action] || speech.action;
    label.textContent = actionLabel + ' · ' + actor + (speech.chainId ? ' · ' + speech.chainId : '');
    title.textContent = speech.claim || actor + '正在' + actionLabel;
    text.textContent = speech.text || '…';

    var chips = [];
    if (speech.advance) chips.push(chip('advance', 'advance', speech.advance));
    (speech.evidenceIds || []).forEach(function (id) {
      var item = state.evidence[id];
      if (item) chips.push(chip('plain', 'evidence', item.title));
    });
    if (speech.targetClaimId) chips.push(chip('warning', 'link', '回应 ' + speech.targetClaimId));
    if (speech.verification) chips.push(chip('warning', 'verify', '验证：' + speech.verification));
    if (speech.missingEvidence) chips.push(chip('reserved', 'alert', '保留意见：' + speech.missingEvidence));
    evidenceBox.innerHTML = chips.join('');
  }

  function renderPersonas(state) {
    var box = byId('rtPersonas');
    if (!box) return;
    box.innerHTML = state.participantOrder.map(function (id) {
      var item = state.participants[id];
      var persona = item.persona || {};
      var focus = state.focusParticipant === id;
      return '<article class="rt-persona" data-focus="' + String(focus) + '" style="--role:' + escapeHtml(item.color) + '">' +
        '<img src="' + escapeHtml(item.avatar) + '" alt="">' +
        '<div class="rt-persona-body">' +
          '<div class="rt-persona-head"><strong>' + escapeHtml(item.name) + '</strong><span>' + escapeHtml(item.model) + ' · ' + escapeHtml(item.role) + '</span></div>' +
          '<dl class="rt-persona-dl">' +
            '<dt>性格</dt><dd>' + escapeHtml(persona.trait || '未设定') + '</dd>' +
            '<dt>癖好</dt><dd>' + escapeHtml(persona.quirk || '未设定') + '</dd>' +
            '<dt>习惯</dt><dd>' + escapeHtml(persona.habit || '未设定') + '</dd>' +
          '</dl>' +
          '<p class="rt-persona-duty">推进义务：' + escapeHtml(persona.duty || '每次发言必须给出下一步') + '</p>' +
        '</div>' +
      '</article>';
    }).join('');
  }

  function renderChains(state) {
    var box = byId('rtChains');
    if (!box) return;
    box.innerHTML = state.chainOrder.map(function (id) {
      var chain = state.chains[id];
      var owner = state.participants[chain.participant_id] || {};
      var line = [chain.provider, owner.model_id].filter(function (value, index, all) {
        return value && all.indexOf(value) === index;
      }).join(' · ');
      return '<div class="rt-chain" data-status="' + escapeHtml(chain.status || 'idle') + '">' +
        '<span class="rt-chain-id">' + escapeHtml(id) + '</span>' +
        '<span class="rt-chain-state">' + escapeHtml(contracts.CHAIN_STATUSES[chain.status] || chain.status || '空闲') + '</span>' +
        '<div class="rt-chain-meta">' +
          '<span>席位 <b>' + escapeHtml(owner.name || chain.participant_id) + '</b></span>' +
          '<span>' + escapeHtml(line || '未指定通道') + '</span>' +
          '<span>' + (chain.isolated ? '独立会话' : '共享会话') + '</span>' +
        '</div>' +
      '</div>';
    }).join('');
  }

  function renderBrief(state) {
    var meeting = state.meeting;
    if (state.readyToStart) {
      byId('rtTopic').textContent = '等待你提出议题';
      byId('rtGoal').textContent = '点击右上角「新建议题」，填写问题、目标、约束和成功标准。';
      byId('rtRoundBadge').textContent = '尚未开会';
      byId('rtConstraints').innerHTML = '<li>至少两个席位</li><li>议题具体可判断</li><li>结论必须能执行</li>';
      byId('rtSuccess').innerHTML = '<li>形成明确建议</li><li>保留真实分歧</li><li>列出验证办法</li>';
      renderPersonas({
        participantOrder: state.availableSeats.map(function (item) { return item.id; }),
        participants: state.availableSeats.reduce(function (acc, item) { acc[item.id] = item; return acc; }, {})
      });
      byId('rtChains').innerHTML = '';
      return;
    }

    if (state.setupRequired) {
      byId('rtTopic').textContent = '模型议事厅尚未配置';
      byId('rtGoal').innerHTML = escapeHtml(state.setupRequired) + '<br><a class="rt-setup-link" href="/admin/roundtable">前往管理配置 →</a>';
      byId('rtRoundBadge').textContent = '待配置';
      byId('rtConstraints').innerHTML = '';
      byId('rtSuccess').innerHTML = '';
      byId('rtPersonas').innerHTML = '';
      byId('rtChains').innerHTML = '';
      return;
    }

    if (!meeting) {
      byId('rtTopic').innerHTML = '<span class="rt-skeleton rt-sk-line is-tall"></span>';
      byId('rtGoal').innerHTML = '<span class="rt-skeleton rt-sk-line"></span><span class="rt-skeleton rt-sk-line is-mid"></span>';
      byId('rtRoundBadge').textContent = '第 0 轮';
      byId('rtConstraints').innerHTML = '<li><span class="rt-skeleton rt-sk-line"></span></li>' +
        '<li><span class="rt-skeleton rt-sk-line is-mid"></span></li>' +
        '<li><span class="rt-skeleton rt-sk-line"></span></li>';
      byId('rtSuccess').innerHTML = '<li><span class="rt-skeleton rt-sk-line"></span></li>' +
        '<li><span class="rt-skeleton rt-sk-line is-mid"></span></li>';
      byId('rtPersonas').innerHTML = new Array(6).fill(
        '<article class="rt-persona is-skeleton">' +
          '<span class="rt-skeleton" style="width:40px;height:52px"></span>' +
          '<div class="rt-persona-body">' +
            '<span class="rt-skeleton rt-sk-line is-mid"></span>' +
            '<span class="rt-skeleton rt-sk-line"></span>' +
            '<span class="rt-skeleton rt-sk-line is-short"></span>' +
          '</div>' +
        '</article>'
      ).join('');
      byId('rtChains').innerHTML = new Array(6).fill(
        '<div class="rt-chain is-skeleton">' +
          '<span class="rt-skeleton rt-sk-line is-mid"></span>' +
          '<span class="rt-skeleton rt-sk-chip"></span>' +
        '</div>'
      ).join('');
      return;
    }
    byId('rtTopic').textContent = meeting.topic;
    byId('rtGoal').textContent = meeting.goal;
    byId('rtRoundBadge').textContent = '第 ' + state.round + ' / ' + meeting.max_rounds + ' 轮';
    byId('rtConstraints').innerHTML = (meeting.constraints || []).map(function (item) {
      return '<li>' + escapeHtml(item) + '</li>';
    }).join('');
    byId('rtSuccess').innerHTML = (meeting.success_criteria || []).map(function (item) {
      return '<li>' + escapeHtml(item) + '</li>';
    }).join('');
    renderPersonas(state);
    renderChains(state);
  }

  function render(state) {
    var stage = byId('rtStage');
    var previousPhase = stage.dataset.phase;
    renderPhaseTrack(state);
    renderSeats(state);
    renderHost(state);
    renderTable(state);
    renderBrief(state);
    stage.dataset.phase = state.phase;

    if (previousPhase && previousPhase !== state.phase) {
      var host = byId('rtHost');
      host.classList.remove('is-gavel');
      void host.offsetWidth;
      host.classList.add('is-gavel');
      setTimeout(function () { host.classList.remove('is-gavel'); }, 450);
    }
  }

  global.Roundtable.stage = { render: render };
})(window);
