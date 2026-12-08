/* 裁定结算：同一份结论同时渲染到桌面舞台与移动端结论页。 */
(function (global) {
  'use strict';

  var contracts = global.Roundtable.contracts;
  var escapeHtml = contracts.escapeHtml;

  var STATUS_LABELS = {
    proposed: '建议方案',
    confirmed: '用户已确认',
    deferred: '暂缓决定'
  };

  function isCompact() {
    return global.matchMedia('(max-width: 1020px)').matches;
  }

  function listBlock(title, items) {
    var values = items && items.length ? items : ['暂无'];
    return '<section class="rt-result-block"><h3>' + escapeHtml(title) + '</h3><ul>' +
      values.map(function (item) { return '<li>' + escapeHtml(item) + '</li>'; }).join('') +
      '</ul></section>';
  }

  function stanceRow(state) {
    return '<section class="rt-stance-row" aria-label="参会者立场">' +
      state.participantOrder.map(function (id) {
        var item = state.participants[id];
        return '<div class="rt-stance-item" style="--role:' + escapeHtml(item.color) + '">' +
          '<img src="' + escapeHtml(item.avatar) + '" alt="">' +
          '<div><strong>' + escapeHtml(item.name) + '</strong><span>' + escapeHtml(item.stance || '未表态') + '</span></div>' +
        '</div>';
      }).join('') +
    '</section>';
  }

  function decisionHtml(state) {
    var decision = state.decision;
    return '<header class="rt-settlement-head">' +
      '<div class="rt-settlement-host"><img src="assets/characters/placeholder.svg" alt="议事主持小议"></div>' +
      '<div><span class="rt-kicker">' + escapeHtml(STATUS_LABELS[decision.status] || '会议结论') + '</span>' +
      '<h2>' + escapeHtml(decision.recommendation) + '</h2>' +
      '<p>' + escapeHtml(decision.rationale || '') + '</p></div>' +
      '<div class="rt-stamp">议事<br>议定</div>' +
      '</header>' +
      stanceRow(state) +
      '<div class="rt-settlement-grid">' +
        listBlock('已达成共识', decision.consensus) +
        listBlock('保留分歧', decision.dissent) +
        listBlock('仍未知', decision.unknowns) +
        listBlock('改变判断的条件', decision.revisit_conditions) +
        listBlock('下一步行动', decision.next_actions) +
      '</div>' +
      '<p class="rt-result-note">立场分布只表示席位是否接受当前表述，不代表事实正确率。保留分歧和未知项必须随结论一起保留。</p>';
  }

  function skeletonCard() {
    return '<div class="rt-skeleton-card">' +
      '<span class="rt-skeleton rt-sk-line is-tall"></span>' +
      '<span class="rt-skeleton rt-sk-line"></span>' +
      '<span class="rt-skeleton rt-sk-line is-mid"></span>' +
      '<span class="rt-skeleton rt-sk-line is-short"></span>' +
    '</div>';
  }

  function render(state) {
    var stage = document.getElementById('rtStage');
    var stageBox = document.getElementById('rtSettlement');
    var mobilePanel = document.getElementById('rtSettlementPanel');
    var mobileBox = document.getElementById('rtSettlementMobile');
    var decision = state.decision;
    var compact = isCompact();

    stage.classList.toggle('has-decision', Boolean(decision) && !compact);

    if (!decision) {
      stageBox.hidden = true;
      stageBox.innerHTML = '';
      mobileBox.innerHTML = state.loading
        ? skeletonCard() + skeletonCard()
        : '<div class="rt-empty">会议进入裁定阶段后，推荐方案、保留分歧、未知项和下一步行动会显示在这里。</div>';
      return;
    }

    var html = decisionHtml(state);
    mobileBox.innerHTML = html;
    stageBox.innerHTML = html;
    stageBox.hidden = compact;

    var badge = mobilePanel.querySelector('.rt-round-badge');
    if (badge) badge.textContent = STATUS_LABELS[decision.status] || '会议结论';

    if (stageBox.dataset.seq !== String(state.decisionSeq)) {
      stageBox.dataset.seq = String(state.decisionSeq);
      stageBox.classList.remove('is-fresh');
      void stageBox.offsetWidth;
      stageBox.classList.add('is-fresh');
    }
  }

  global.Roundtable.settlement = { render: render };
})(window);
