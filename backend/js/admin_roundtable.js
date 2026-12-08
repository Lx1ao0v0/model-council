/* 议事厅管理页：API 槽口、独立席位与主持人配置。 */
(function () {
  "use strict";
  var providers = [];
  var participants = [];
  var base = "/api/roundtable/admin";
  function el(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
    });
  }
  function message(text, error) {
    el("rtAdminMsg").textContent = text || "";
    el("rtAdminMsg").dataset.error = error ? "1" : "0";
  }
  function api(path, method, body) {
    var options = { method: method || "GET", headers: { Accept: "application/json" } };
    if ((method || "GET") !== "GET") options.headers["X-Roundtable-CSRF"] = "1";
    if (body) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    return fetch(base + path, options).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (result) {
        if (!response.ok || result.code !== 0) throw new Error(result.message || "请求失败");
        return result.data;
      });
    });
  }
  function providerName(id) {
    var found = providers.find(function (item) { return item.id === id; });
    return found ? found.name : (id || "未绑定");
  }
  function renderProviders() {
    el("rtProviders").innerHTML = providers.map(function (item) {
      return '<article class="rt-admin-card"><h3>' + esc(item.name) + (item.enabled ? "" : " · 已停用") + '</h3>' +
        '<div class="rt-admin-meta">ID：' + esc(item.id) + '</div>' +
        '<div class="rt-admin-meta">地址：' + esc(item.base_url) + '</div>' +
        '<div class="rt-admin-meta">模型：' + esc(item.model) + '</div>' +
        '<div class="rt-admin-meta">KEY：' + esc(item.api_key_hint || "未配置") + '</div>' +
        '<div class="rt-admin-meta">测试：' + esc(item.last_test_status === "ok" ? "通过" : item.last_test_status === "error" ? "失败" : "未测试") + ' ' + esc(item.last_test_message || "") + '</div>' +
        '<div class="rt-admin-actions"><button class="btn-secondary btn-sm" type="button" onclick="openProvider(\'' + esc(item.id) + '\')">编辑</button>' +
        '<button class="btn-secondary btn-sm" type="button" onclick="testProvider(\'' + esc(item.id) + '\')">测试连接</button>' +
        '<button class="btn-danger btn-sm" type="button" onclick="deleteProvider(\'' + esc(item.id) + '\')">删除</button></div></article>';
    }).join("") || '<div class="rt-admin-meta">尚未配置 API 槽口。</div>';
    el("rtSlotIds").innerHTML = providers.map(function (item) {
      return '<option value="' + esc(item.id) + '">' + esc(item.name) + "</option>";
    }).join("");
  }
  function renderParticipants() {
    el("rtParticipants").innerHTML = participants.map(function (item) {
      var persona = item.persona || {};
      return '<article class="rt-admin-card"><h3>' + esc(item.name) + (item.enabled ? "" : " · 已停用") + '</h3>' +
        '<div class="rt-admin-meta">' + esc(item.role || "未设职责") + " · " + esc(providerName(item.provider_slot_id)) + '</div>' +
        '<div class="rt-admin-meta">性格：' + esc(persona.trait || "") + "；癖好：" + esc(persona.quirk || "") + '</div>' +
        '<div class="rt-admin-meta">习惯：' + esc(persona.habit || "") + '</div>' +
        '<div class="rt-admin-meta">推进义务：' + esc(persona.duty || "") + '</div>' +
        '<div class="rt-admin-meta">能力：' + esc((item.capabilities || []).join("、") || "未声明") + '</div>' +
        '<div class="rt-admin-actions"><button class="btn-secondary btn-sm" type="button" onclick="openParticipant(\'' + esc(item.id) + '\')">编辑</button></div></article>';
    }).join("") || '<div class="rt-admin-meta">尚未配置席位。</div>';
  }
  function load() {
    return Promise.all([api("/providers"), api("/participants"), api("/limits")]).then(function (result) {
      providers = result[0].providers || [];
      participants = result[1].participants || [];
      el("rtHostSlot").value = result[1].host_provider_slot_id || "";
      fillLimits(result[2] || {});
      renderProviders();
      renderParticipants();
    }).catch(function (error) { message(error.message, true); });
  }
  function fillLimits(limits) {
    var fields = {
      rtLimitDaily: "daily_meetings", rtLimitActive: "max_active_meetings",
      rtLimitParticipants: "max_participants", rtLimitRounds: "max_rounds",
      rtLimitBudget: "token_budget", rtLimitOutput: "max_output_tokens_per_call",
      rtLimitUserDailyTokens: "daily_token_budget_per_user", rtLimitGlobalDailyTokens: "daily_token_budget"
    };
    Object.keys(fields).forEach(function (id) { el(id).value = limits[fields[id]]; });
    if (limits.daily_tokens_used != null) {
      el("rtLimitUsage").textContent = "今日全站 Token：已用 " + limits.daily_tokens_used + "，调用中预留 " + limits.daily_tokens_reserved + "，总闸 " + limits.daily_token_budget + "。";
    }
  }
  window.saveLimits = function () {
    var body = {};
    ["rtLimitDaily", "rtLimitActive", "rtLimitParticipants", "rtLimitRounds", "rtLimitBudget", "rtLimitOutput", "rtLimitUserDailyTokens", "rtLimitGlobalDailyTokens"].forEach(function (id) {
      body[id] = Number(el(id).value);
    });
    api("/limits", "PUT", {
      daily_meetings: body.rtLimitDaily, max_active_meetings: body.rtLimitActive,
      max_participants: body.rtLimitParticipants, max_rounds: body.rtLimitRounds,
      token_budget: body.rtLimitBudget, max_output_tokens_per_call: body.rtLimitOutput,
      daily_token_budget_per_user: body.rtLimitUserDailyTokens, daily_token_budget: body.rtLimitGlobalDailyTokens
    }).then(function (result) {
      fillLimits(result);
      message("限额配置已保存");
      return load();
    }).catch(function (error) { message(error.message, true); });
  };
  function fillProvider(item) {
    el("rtProviderId").value = item.id || "";
    el("rtProviderName").value = item.name || "";
    el("rtProviderProtocol").value = item.protocol || "openai_compatible";
    el("rtProviderUrl").value = item.base_url || "";
    el("rtProviderKey").value = "";
    el("rtProviderModel").value = item.model || "";
    el("rtProviderTemperature").value = item.temperature == null ? 0.7 : item.temperature;
    el("rtProviderTokens").value = item.max_tokens || 2048;
    el("rtProviderTimeout").value = item.timeout || 60;
    el("rtProviderEnabled").checked = item.enabled !== false;
    el("rtProviderTitle").textContent = item.id ? "编辑 API 槽口" : "新增 API 槽口";
    el("rtProviderDialog").showModal();
  }
  window.openProvider = function (id) {
    fillProvider(providers.find(function (item) { return item.id === id; }) || {});
  };
  window.testProvider = function (id) {
    message("正在测试连接……");
    api("/providers/" + encodeURIComponent(id) + "/test", "POST", {}).then(function (result) {
      message(result.message, false);
      return load();
    }).catch(function (error) { message(error.message, true); return load(); });
  };
  window.deleteProvider = function (id) {
    if (!window.confirm("确定删除该 API 槽口？已绑定席位的槽口不能删除。")) return;
    api("/providers/" + encodeURIComponent(id), "DELETE").then(function () {
      message("槽口已删除");
      return load();
    }).catch(function (error) { message(error.message, true); });
  };
  el("rtProviderForm").addEventListener("submit", function (event) {
    event.preventDefault();
    var id = el("rtProviderId").value;
    var body = {
      name: el("rtProviderName").value, protocol: el("rtProviderProtocol").value.trim() || "openai_compatible",
      base_url: el("rtProviderUrl").value,
      api_key: el("rtProviderKey").value, model: el("rtProviderModel").value,
      temperature: Number(el("rtProviderTemperature").value), max_tokens: Number(el("rtProviderTokens").value),
      timeout: Number(el("rtProviderTimeout").value), enabled: el("rtProviderEnabled").checked
    };
    api(id ? "/providers/" + encodeURIComponent(id) : "/providers", id ? "PUT" : "POST", body).then(function () {
      el("rtProviderDialog").close();
      message("API 槽口已保存");
      return load();
    }).catch(function (error) { message(error.message, true); });
  });
  function fillParticipant(item) {
    var persona = item.persona || {};
    el("rtParticipantId").value = item.id || "";
    el("rtSeatName").value = item.name || "";
    el("rtSeatModelLabel").value = item.model_label || "";
    el("rtSeatRole").value = item.role || "";
    el("rtSeatSlot").value = item.provider_slot_id || "";
    el("rtSeatAvatar").value = item.avatar || "";
    el("rtSeatColor").value = item.color || "";
    el("rtSeatCapabilities").value = (item.capabilities || []).join("\n");
    el("rtSeatTrait").value = persona.trait || "";
    el("rtSeatQuirk").value = persona.quirk || "";
    el("rtSeatHabit").value = persona.habit || "";
    el("rtSeatDuty").value = persona.duty || "";
    el("rtSeatEnabled").checked = item.enabled !== false;
    el("rtSeatDelete").hidden = !item.id;
    el("rtParticipantTitle").textContent = item.id ? "编辑 AI 席位" : "新增 AI 席位";
    el("rtParticipantDialog").showModal();
  }
  window.openParticipant = function (id) {
    fillParticipant(participants.find(function (item) { return item.id === id; }) || { enabled: true });
  };
  window.deleteParticipant = function () {
    var id = el("rtParticipantId").value;
    if (!id || !window.confirm("确定删除该席位？")) return;
    api("/participants/" + encodeURIComponent(id), "DELETE").then(function () {
      el("rtParticipantDialog").close();
      message("席位已删除");
      return load();
    }).catch(function (error) { message(error.message, true); });
  };
  el("rtParticipantForm").addEventListener("submit", function (event) {
    event.preventDefault();
    var id = el("rtParticipantId").value;
    var body = {
      name: el("rtSeatName").value, model_label: el("rtSeatModelLabel").value,
      role: el("rtSeatRole").value, provider_slot_id: el("rtSeatSlot").value.trim(),
      avatar: el("rtSeatAvatar").value, color: el("rtSeatColor").value,
      capabilities: el("rtSeatCapabilities").value.split("\n").map(function (line) { return line.trim(); }).filter(Boolean),
      persona: { trait: el("rtSeatTrait").value, quirk: el("rtSeatQuirk").value, habit: el("rtSeatHabit").value, duty: el("rtSeatDuty").value },
      enabled: el("rtSeatEnabled").checked
    };
    api(id ? "/participants/" + encodeURIComponent(id) : "/participants", id ? "PUT" : "POST", body).then(function () {
      el("rtParticipantDialog").close();
      message("席位已保存");
      return load();
    }).catch(function (error) { message(error.message, true); });
  });
  window.saveHost = function () {
    api("/host", "PUT", { provider_slot_id: el("rtHostSlot").value.trim() }).then(function () {
      message("主持人配置已保存");
      return load();
    }).catch(function (error) { message(error.message, true); });
  };
  load();
})();
