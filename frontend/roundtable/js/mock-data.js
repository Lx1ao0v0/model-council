/* 模拟会议：完整演示独立立论、交叉质询、收敛与裁定，并演示链路隔离。 */
(function (global) {
  'use strict';

  var TYPES = global.Roundtable.contracts.EVENT_TYPES;

  var HOST_CHAIN = null;

  function participant(id, name, model, modelId, role, avatar, color, persona) {
    return {
      id: id,
      name: name,
      model: model,
      model_id: modelId,
      role: role,
      avatar: avatar,
      color: color,
      status: 'idle',
      stance: '未表态',
      persona: persona
    };
  }

  function buildMeeting() {
    return {
      id: 'RT-2026-1207',
      topic: '要不要让议事厅共享同一份长期记忆？',
      goal: '在不泄露隐私的前提下，让不同模型共享已确认事实，减少重复解释和互相带偏。',
      constraints: [
        '长期记忆默认只读，任何模型都不能直接改写',
        '敏感信息不得自动跨模型传播',
        '每条记忆必须可追溯、可撤销、可复审',
        '单轮会议成本和上下文长度都要有上限'
      ],
      success_criteria: [
        '形成可以执行的记忆共享方案',
        '明确保留分歧和仍未知的事实',
        '给出成本最低的下一项验证动作'
      ],
      max_rounds: 3,
      current_round: 0,
      participants: [
        participant('deepseek', '大肥鱼', 'DeepSeek', 'deepseek-v4.1-flash', '结构化推演', 'assets/characters/placeholder.svg', 'var(--rt-role-deepseek)', {
          trait: '务实，爱算账',
          quirk: '喜欢把方案拆成一层一层',
          habit: '先给结论，再补理由',
          duty: '每次发言必须给出可执行的一步'
        }),
        participant('claude', '小克', 'Claude', 'claude-opus-5-5', '证据审阅', 'assets/characters/placeholder.svg', 'var(--rt-role-claude)', {
          trait: '谨慎，重证据',
          quirk: '爱追问这条依据从哪来',
          habit: '先复述对方主张，再开口反对',
          duty: '反对必须附带验证办法'
        }),
        participant('gpt', '小吉', 'GPT', 'gpt-6.2-sol', '方案整合', 'assets/characters/placeholder.svg', 'var(--rt-role-gpt)', {
          trait: '爱整合，爱搭框架',
          quirk: '喜欢画流程和分工',
          habit: '发言末尾必列谁在何时做什么',
          duty: '每次发言必须把分歧收敛成可选方案'
        }),
        participant('gemini', '双子', 'Gemini', 'gemini-4-argon', '发散检索', 'assets/characters/placeholder.svg', 'var(--rt-role-gemini)', {
          trait: '发散，点子多',
          quirk: '爱列平行选项和反例',
          habit: '一次给三条路，再推荐一条',
          duty: '发散之后必须自己砍掉不可行项'
        }),
        participant('kimi', '月见', 'Kimi', 'kimi-k3.1-pro', '长文归纳', 'assets/characters/placeholder.svg', 'var(--rt-role-kimi)', {
          trait: '耐心，看长周期',
          quirk: '爱排时间线和阶段',
          habit: '先给全景，再落到当前一步',
          duty: '每次发言必须指出本轮新增了什么'
        }),
        participant('grok', '洛可', 'Grok', 'grok-4.7', '反例压力测试', 'assets/characters/placeholder.svg', 'var(--rt-role-grok)', {
          trait: '嘴硬，爱压力测试',
          quirk: '专挑失败了会怎样',
          habit: '先说最坏情况',
          duty: '质询必须给出可证伪的判据'
        })
      ],
      chains: [
        { id: 'chain-deepseek', participant_id: 'deepseek', provider: '线路 01', status: 'idle', isolated: true },
        { id: 'chain-claude', participant_id: 'claude', provider: '线路 02', status: 'idle', isolated: true },
        { id: 'chain-gpt', participant_id: 'gpt', provider: '线路 03', status: 'idle', isolated: true },
        { id: 'chain-gemini', participant_id: 'gemini', provider: '线路 04', status: 'idle', isolated: true },
        { id: 'chain-kimi', participant_id: 'kimi', provider: '线路 05', status: 'idle', isolated: true },
        { id: 'chain-grok', participant_id: 'grok', provider: '线路 06', status: 'idle', isolated: true }
      ]
    };
  }

  function chainIdOf(meeting, participantId) {
    var found = (meeting.chains || []).find(function (chain) {
      return chain.participant_id === participantId;
    });
    return found ? found.id : null;
  }

  function event(delay, type, phase, payload) {
    return { delay: delay, type: type, phase: phase, payload: payload };
  }

  function status(delay, phase, participantId, value) {
    return event(delay, TYPES.PARTICIPANT_STATUS, phase, {
      participant_id: participantId,
      status: value
    });
  }

  function chainState(delay, phase, chainId, value, detail) {
    return event(delay, TYPES.CHAIN_UPDATED, phase, {
      chain_id: chainId,
      status: value,
      detail: detail || ''
    });
  }

  function evidence(delay, phase, id, title, source, locator, summary) {
    return event(delay, TYPES.EVIDENCE_ADDED, phase, {
      evidence: { id: id, title: title, source: source, locator: locator, summary: summary }
    });
  }

  function speech(delay, phase, options) {
    var chainId = options.chain_id || null;
    var chunks = options.text.match(/.{1,14}/g) || [options.text];
    var events = [];
    if (chainId) events.push(chainState(delay - 40, phase, chainId, 'active', '独立会话传输中'));
    events.push(status(delay, phase, options.participant_id, 'speaking'));
    events.push(event(delay + 120, TYPES.SPEECH_STARTED, phase, {
      speech_id: options.speech_id,
      chain_id: chainId,
      participant_id: options.participant_id,
      action: options.action,
      target_claim_id: options.target_claim_id || null
    }));
    var cursor = delay + 260;
    chunks.forEach(function (chunk) {
      events.push(event(cursor, TYPES.SPEECH_DELTA, phase, {
        speech_id: options.speech_id,
        chain_id: chainId,
        delta: chunk
      }));
      cursor += 90;
    });
    events.push(event(cursor, TYPES.SPEECH_COMPLETED, phase, {
      speech_id: options.speech_id,
      chain_id: chainId,
      claim_id: options.claim_id || null,
      claim: options.claim,
      advance: options.advance,
      evidence_ids: options.evidence_ids || [],
      target_claim_id: options.target_claim_id || null,
      resolution: options.resolution || null
    }));
    events.push(status(cursor + 80, phase, options.participant_id, options.after_status || 'idle'));
    if (chainId) events.push(chainState(cursor + 100, phase, chainId, 'idle', '本轮传输完成'));
    return events;
  }

  function flatten(list) {
    return list.reduce(function (all, item) {
      return all.concat(Array.isArray(item) ? flatten(item) : [item]);
    }, []);
  }

  function buildScenario() {
    var meeting = buildMeeting();
    var events = [];

    function chain(participantId) {
      return chainIdOf(meeting, participantId);
    }

    events.push(event(300, TYPES.MEETING_CREATED, 'lobby', { meeting: meeting }));
    events.push(event(700, TYPES.PHASE_CHANGED, 'opening', { phase: 'opening', round: 0 }));
    events.push(speech(500, 'opening', {
      speech_id: 'S-HOST-OPEN',
      chain_id: HOST_CHAIN,
      participant_id: 'host',
      action: 'opening',
      claim: '本轮只讨论是否共享长期记忆，不比较模型优劣。',
      advance: '下一步：六席各自独立立论，互不可见。',
      text: '各位先独立立论，再围绕会改变结论的分歧质询。反对必须指向具体主张并给出验证办法；没有证据只能记为保留意见。每条发言都要带一个推进动作。'
    }));

    events.push(event(900, TYPES.PHASE_CHANGED, 'independent', { phase: 'independent', round: 1 }));

    events.push(evidence(200, 'independent', 'E1', '本地优先架构说明', '项目文档', '第 2 节', '记忆先写本地，再按权限生成摘要。'));
    events.push(speech(500, 'independent', {
      speech_id: 'S-DS-1',
      chain_id: chain('deepseek'),
      participant_id: 'deepseek',
      action: 'proposal',
      claim_id: 'C-DS-1',
      claim: '采用本地优先的共享记忆层，模型只读取当前任务需要的摘要。',
      advance: '推进：先落事实层只读，偏好层等用户确认。',
      text: '我建议把记忆分成事实、偏好和临时上下文三层。事实层只读，偏好层需要用户确认，临时上下文会议结束即清理。',
      evidence_ids: ['E1']
    }));

    events.push(evidence(250, 'independent', 'E2', '隐私分级草案', '用户材料', '第 1 页', '敏感字段默认禁止跨模型传播。'));
    events.push(speech(450, 'independent', {
      speech_id: 'S-CLAUDE-1',
      chain_id: chain('claude'),
      participant_id: 'claude',
      action: 'proposal',
      claim_id: 'C-CLAUDE-1',
      claim: '先共享已确认事实，不共享原始对话和敏感字段。',
      advance: '推进：把“已核验事实摘要”写成共享层的唯一入口。',
      text: '共享对象应当是经过核验的事实摘要，而不是整段聊天。每条摘要保留来源、确认时间和适用范围，避免把一次推测固化成长期事实。',
      evidence_ids: ['E2']
    }));

    events.push(speech(450, 'independent', {
      speech_id: 'S-GPT-1',
      chain_id: chain('gpt'),
      participant_id: 'gpt',
      action: 'proposal',
      claim_id: 'C-GPT-1',
      claim: '增加记忆仲裁器，统一处理冲突、过期和撤销。',
      advance: '推进：仲裁器一期只记冲突，不自动覆盖旧值。',
      text: '不同模型可能给出互相矛盾的事实。建议由仲裁器记录冲突，不自动覆盖旧值；只有新证据通过核验后才生成新版本。',
      evidence_ids: []
    }));

    events.push(evidence(250, 'independent', 'E3', '记忆撤销流程', '系统设计', '第 4 节', '撤销后生成新版本并通知受影响会议。'));
    events.push(speech(450, 'independent', {
      speech_id: 'S-GEMINI-1',
      chain_id: chain('gemini'),
      participant_id: 'gemini',
      action: 'proposal',
      claim_id: 'C-GEMINI-1',
      claim: '允许用户按议题选择共享范围，并提供一键撤销。',
      advance: '推进：按议题授权和一键撤销一起进一期。',
      text: '共享范围不应只有全开或全关。可以按项目、时间和敏感级别授权，并让用户看到哪些模型读过哪条记忆。',
      evidence_ids: ['E3']
    }));

    events.push(speech(450, 'independent', {
      speech_id: 'S-KIMI-1',
      chain_id: chain('kimi'),
      participant_id: 'kimi',
      action: 'proposal',
      claim_id: 'C-KIMI-1',
      claim: '每次会议只注入与当前议题相关的记忆，避免上下文膨胀。',
      advance: '推进：会前按议题检索，并在结论里列出本次实际用过的记忆。',
      text: '长期记忆不是越多越好。会议开始前先按议题检索，只注入高相关、高可信的条目，并在结论里列出本次实际使用过的记忆。',
      evidence_ids: []
    }));

    events.push(evidence(250, 'independent', 'E4', '成本测算表', '测算表', '第 12 行', '摘要检索比全量注入减少约六成上下文。'));
    events.push(speech(450, 'independent', {
      speech_id: 'S-GROK-1',
      chain_id: chain('grok'),
      participant_id: 'grok',
      action: 'proposal',
      claim_id: 'C-GROK-1',
      claim: '先做两周小范围试验，并预设失败即关闭的闸门。',
      advance: '推进：两周试验先跑，指标失控就关闭共享。',
      text: '别一上来做长期记忆平台。先选一个低风险议题，记录错误传播、撤回耗时和用户纠偏次数；任一指标失控就关闭共享。',
      evidence_ids: ['E4']
    }));

    events.push(event(900, TYPES.PHASE_CHANGED, 'cross_exam', { phase: 'cross_exam', round: 2 }));

    events.push(status(250, 'cross_exam', 'deepseek', 'challenged'));
    events.push(speech(450, 'cross_exam', {
      speech_id: 'S-CLAUDE-2',
      chain_id: chain('claude'),
      participant_id: 'claude',
      action: 'challenge',
      claim_id: 'C-CLAUDE-2',
      target_claim_id: 'C-DS-1',
      claim: '三层记忆仍可能把敏感原文带进摘要，需要明确脱敏边界。',
      advance: '推进：先做字段级脱敏，再谈共享范围。',
      text: '我同意本地优先，但“事实层只读”不等于安全。摘要生成前必须先做字段级敏感识别，否则原文可能已经被复制进摘要。',
      evidence_ids: ['E2'],
      after_status: 'idle'
    }));
    events.push(event(900, TYPES.CHALLENGE_CREATED, 'cross_exam', {
      challenge_id: 'CH-1',
      challenger_id: 'claude',
      target_claim_id: 'C-DS-1',
      reason: '摘要生成前缺少字段级敏感识别。',
      verification: '抽样 20 条真实摘要，检查是否残留原始敏感字段。',
      evidence_ids: ['E2'],
      missing_evidence: ''
    }));

    events.push(status(300, 'cross_exam', 'gemini', 'challenged'));
    events.push(speech(450, 'cross_exam', {
      speech_id: 'S-GPT-2',
      chain_id: chain('gpt'),
      participant_id: 'gpt',
      action: 'challenge',
      claim_id: 'C-GPT-2',
      target_claim_id: 'C-GEMINI-1',
      claim: '一键撤销必须处理已经进入后续会议的记忆版本。',
      advance: '推进：撤销动作补一条失效通知链路。',
      text: '撤销不能只删当前条目。已经引用旧版本的后续会议需要收到失效通知，否则模型仍可能继续使用被撤销的事实。',
      evidence_ids: ['E3'],
      after_status: 'idle'
    }));
    events.push(event(900, TYPES.CHALLENGE_CREATED, 'cross_exam', {
      challenge_id: 'CH-2',
      challenger_id: 'gpt',
      target_claim_id: 'C-GEMINI-1',
      reason: '撤销后仍需通知引用旧版本的后续会议。',
      verification: '构造一条已撤销事实，验证后续会议是否收到失效通知。',
      evidence_ids: ['E3'],
      missing_evidence: ''
    }));

    events.push(status(300, 'cross_exam', 'kimi', 'challenged'));
    events.push(speech(450, 'cross_exam', {
      speech_id: 'S-GROK-2',
      chain_id: chain('grok'),
      participant_id: 'grok',
      action: 'challenge',
      claim_id: 'C-GROK-2',
      target_claim_id: 'C-KIMI-1',
      claim: '按相关性注入可能漏掉会推翻结论的关键旧事实。',
      advance: '推进：增加一条冲突事实检索，与普通检索对照。',
      text: '只按相关性检索会形成确认偏误。应该额外检索与当前结论相冲突的历史事实，但我现在没有真实漏检数据。',
      evidence_ids: [],
      resolution: 'reserved',
      after_status: 'idle'
    }));
    events.push(event(900, TYPES.CHALLENGE_CREATED, 'cross_exam', {
      challenge_id: 'CH-3',
      challenger_id: 'grok',
      target_claim_id: 'C-KIMI-1',
      reason: '相关性检索可能漏掉反例。',
      verification: '用已知冲突事实做召回对照实验，记录漏检率。',
      evidence_ids: [],
      missing_evidence: '缺少真实漏检率与冲突事实召回数据。'
    }));

    events.push(status(300, 'cross_exam', 'deepseek', 'thinking'));
    events.push(speech(450, 'cross_exam', {
      speech_id: 'S-DS-2',
      chain_id: chain('deepseek'),
      participant_id: 'deepseek',
      action: 'revision',
      claim_id: 'C-DS-2',
      target_claim_id: 'C-DS-1',
      claim: '修订：摘要生成前先做字段级脱敏，并记录脱敏规则版本。',
      advance: '推进：脱敏规则版本写入每条摘要的来源信息。',
      text: '接受小克的质询。事实层仍然只读，但进入摘要前先执行字段级敏感识别，并把脱敏规则版本写入来源信息。',
      evidence_ids: ['E2'],
      after_status: 'convinced'
    }));

    events.push(event(900, TYPES.PHASE_CHANGED, 'synthesis', { phase: 'synthesis', round: 3 }));
    events.push(speech(450, 'synthesis', {
      speech_id: 'S-HOST-SYNTH',
      chain_id: HOST_CHAIN,
      participant_id: 'host',
      action: 'summary',
      claim: '共识已收敛到“只共享已核验事实摘要”，但反例召回仍待验证。',
      advance: '下一步：各席位表态，并保留未解决的分歧。',
      text: '目前一致同意本地优先、只读事实、字段级脱敏、可追溯和可撤销。尚未解决的是如何稳定召回与当前结论冲突的旧事实。'
    }));

    [
      ['deepseek', '同意：脱敏后共享'],
      ['claude', '同意：只共享核验事实'],
      ['gpt', '同意：增加版本仲裁'],
      ['gemini', '同意：按范围授权'],
      ['kimi', '同意：按议题注入'],
      ['grok', '保留：反例召回待验证']
    ].forEach(function (item, index) {
      events.push(event(180 + index * 120, TYPES.STANCE_UPDATED, 'synthesis', {
        participant_id: item[0],
        stance: item[1]
      }));
    });

    events.push(event(900, TYPES.PHASE_CHANGED, 'decision', { phase: 'decision', round: 3 }));
    events.push(event(500, TYPES.DECISION_UPDATED, 'decision', {
      decision: {
        status: 'proposed',
        recommendation: '先上线只读的“已核验事实摘要”共享，不共享原始对话。',
        rationale: '该方案同时满足隐私、可追溯和可撤销要求，并保留现有模型独立判断空间。',
        consensus: [
          '记忆默认本地优先并只读',
          '进入共享层前执行字段级脱敏',
          '每条摘要保留来源、版本和撤销状态'
        ],
        dissent: [
          '洛可保留：按相关性检索可能漏掉关键反例'
        ],
        unknowns: [
          '冲突事实的真实召回率',
          '撤销后通知所有后续会议的可靠性'
        ],
        revisit_conditions: [
          '两周试验中错误传播或撤回失败任一指标失控',
          '冲突事实召回率低于预设门槛'
        ],
        next_actions: [
          '选一个低风险议题做两周试验',
          '记录错误传播、撤回耗时和人工纠偏次数',
          '为冲突事实增加独立检索并与普通检索对照'
        ]
      }
    }));
    events.push(speech(700, 'decision', {
      speech_id: 'S-HOST-DECISION',
      chain_id: HOST_CHAIN,
      participant_id: 'host',
      action: 'decision',
      claim: '建议先做两周低风险试验，失败即关闭共享。',
      advance: '下一步：两周试验结束前不扩大共享范围。',
      text: '本轮裁定不是永久结论。请先验证冲突事实召回和撤销通知，两项都稳定后再扩大共享范围。'
    }));
    events.push(event(1200, TYPES.MEETING_COMPLETED, 'decision', { reason: 'completed' }));

    return { meeting: meeting, events: flatten(events) };
  }

  global.Roundtable.mock = {
    buildScenario: buildScenario
  };
})(window);
