/* 发言卷宗：按 chain_id + speech_id 合并流式内容，展示主张、推进动作、证据、质询目标与保留意见。 */
(function (global) {
  'use strict';

  var contracts = global.Roundtable.contracts;
  var escapeHtml = contracts.escapeHtml;
  var filter = 'all';

  function authorView(state, speech) {
    if (speech.participantId === 'host') {
      return { name: '小议', detail: '议事主持', avatar: 'assets/characters/placeholder.svg', color: 'var(--rt-brass)' };
    }
    if (speech.participantId === 'user') {
      return { name: '你', detail: '', avatar: '', color: 'var(--rt-reserve)' };
    }
    var item = state.participants[speech.participantId] || {};
    return { name: item.name || speech.participantId, detail: item.model || '', avatar: item.avatar || '', color: item.color || 'var(--rt-ink-3)' };
  }

  function avatarHtml(author) {
    if (author.avatar) {
      return '<img src="' + escapeHtml(author.avatar) + '" alt="">';
    }
    return '<span class="rt-speech-avatar">你</span>';
  }

  function chip(tone, iconName, text) {
    return '<span class="rt-chip" data-tone="' + tone + '">' + (iconName ? contracts.icon(iconName) : '') + escapeHtml(text) + '</span>';
  }

  function metaHtml(state, speech) {
    var chips = [];
    if (speech.advance) chips.push(chip('advance', 'advance', speech.advance));
    (speech.evidenceIds || []).forEach(function (id) {
      var item = state.evidence[id];
      if (item) chips.push(chip('plain', 'evidence', item.title));
    });
    if (speech.targetClaimId) chips.push(chip('warning', 'link', '回应 ' + speech.targetClaimId));
    if (speech.verification) chips.push(chip('warning', 'verify', '验证办法：' + speech.verification));
    if (speech.resolution === 'reserved' || speech.missingEvidence) {
      chips.push(chip('reserved', 'alert', (speech.missingEvidence ? '缺失证据：' : '保留意见：') + (speech.missingEvidence || '证据不足')));
    }
    if (speech.chainId) chips.push(chip('chain', 'chain', speech.chainId));
    chips.push(chip('plain', '', contracts.formatTime(speech.at)));
    return chips.join('');
  }

  function speechHtml(state, speech) {
    var author = authorView(state, speech);
    var className = 'rt-speech' + (speech.streaming ? ' is-streaming' : '');
    return '<article class="' + className + '" data-speech="' + escapeHtml(speech.id) + '" data-kind="' + escapeHtml(speech.action) + '" style="--role:' + escapeHtml(author.color) + '">' +
      '<header class="rt-speech-head">' +
        avatarHtml(author) +
        '<div class="rt-speech-author"><strong>' + escapeHtml(author.name) + '</strong>' +
          (author.detail ? '<span>' + escapeHtml(author.detail) + '</span>' : '') + '</div>' +
        '<span class="rt-speech-action">' + escapeHtml(contracts.SPEECH_ACTIONS[speech.action] || speech.action) + '</span>' +
      '</header>' +
      '<p class="rt-speech-claim">' + escapeHtml(speech.claim || '正在组织观点…') + '</p>' +
      '<p class="rt-speech-text">' + escapeHtml(speech.text || '…') + '</p>' +
      '<footer class="rt-speech-meta">' + metaHtml(state, speech) + '</footer>' +
    '</article>';
  }

  function matchesFilter(speech) {
    if (filter === 'challenge') return speech.action === 'challenge' || Boolean(speech.challengeId);
    if (filter === 'evidence') return (speech.evidenceIds || []).length > 0;
    if (filter === 'advance') return Boolean(speech.advance);
    return true;
  }

  function skeletonCard() {
    return '<div class="rt-skeleton-card">' +
      '<div class="rt-skeleton-head"><span class="rt-skeleton rt-skeleton-avatar"></span>' +
      '<span class="rt-skeleton rt-sk-line is-mid"></span></div>' +
      '<span class="rt-skeleton rt-sk-line is-tall"></span>' +
      '<span class="rt-skeleton rt-sk-line"></span>' +
      '<span class="rt-skeleton rt-sk-line is-short"></span>' +
    '</div>';
  }

  function phaseLabel(phaseId) {
    var phase = contracts.PHASES.find(function (item) { return item.id === phaseId; });
    return phase ? phase.label : '会议';
  }

  function render(state) {
    var list = document.getElementById('rtTimeline');
    var nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    var previousTop = list.scrollTop;
    var speeches = state.speechOrder.map(function (key) { return state.speeches[key]; }).filter(Boolean);
    var visible = speeches.filter(matchesFilter);

    document.getElementById('rtSpeechCount').textContent = (filter === 'all' ? speeches.length : visible.length + ' / ' + speeches.length) + ' 条发言';
    if (!visible.length) {
      list.innerHTML = state.loading
        ? skeletonCard() + skeletonCard() + skeletonCard()
        : '<div class="rt-empty">当前筛选下还没有记录。席位发言后，主张、推进动作、证据和质询关系会出现在这里。</div>';
      return;
    }
    var lastPhase = '';
    list.innerHTML = visible.map(function (speech) {
      var header = '';
      if (speech.phase !== lastPhase) {
        lastPhase = speech.phase;
        header = '<div class="rt-timeline-phase"><span>' + escapeHtml(phaseLabel(speech.phase)) + '</span></div>';
      }
      return header + speechHtml(state, speech);
    }).join('');
    list.scrollTop = nearBottom ? list.scrollHeight : previousTop;
  }

  function setFilter(value) {
    filter = value;
  }

  global.Roundtable.timeline = {
    render: render,
    setFilter: setFilter,
    getFilter: function () { return filter; }
  };
})(window);
