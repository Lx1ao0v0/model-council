/* 自定义：色调氛围、席位名字、模型名与立绘。全部保存在 localStorage，刷新后仍然生效。 */
(function (global) {
  'use strict';

  var KEY = 'roundtable.customize.v1';
  var cache = null;
  var defaults = {};

  function read() {
    if (cache) return cache;
    try {
      var raw = global.localStorage.getItem(KEY);
      cache = raw ? JSON.parse(raw) : {};
    } catch (error) {
      cache = {};
    }
    if (!cache || typeof cache !== 'object') cache = {};
    if (!cache.participants || typeof cache.participants !== 'object') cache.participants = {};
    cache.theme = cache.theme === 'light' ? 'light' : 'dark';
    return cache;
  }

  function persist() {
    try {
      global.localStorage.setItem(KEY, JSON.stringify(read()));
      return true;
    } catch (error) {
      return false;
    }
  }

  function applyTheme() {
    document.body.dataset.theme = read().theme;
  }

  function setTheme(theme) {
    read().theme = theme === 'light' ? 'light' : 'dark';
    persist();
    applyTheme();
  }

  function captureDefaults(meeting) {
    if (!meeting || !Array.isArray(meeting.participants)) return;
    meeting.participants.forEach(function (item) {
      if (defaults[item.id]) return;
      defaults[item.id] = { name: item.name, model: item.model, role: item.role, avatar: item.avatar };
    });
  }

  function defaultsOf(participantId) {
    return defaults[participantId] || null;
  }

  function applyToMeeting(meeting) {
    if (!meeting || !Array.isArray(meeting.participants)) return meeting;
    var overrides = read().participants;
    meeting.participants.forEach(function (item) {
      var patch = overrides[item.id];
      if (!patch) return;
      if (patch.name) item.name = patch.name;
      if (patch.model) item.model = patch.model;
      if (patch.role) item.role = patch.role;
      if (patch.avatar) item.avatar = patch.avatar;
    });
    return meeting;
  }

  function restoreParticipant(meeting, participantId) {
    var base = defaults[participantId];
    if (meeting && base) {
      meeting.participants.forEach(function (item) {
        if (item.id !== participantId) return;
        item.name = base.name;
        item.model = base.model;
        item.role = base.role;
        item.avatar = base.avatar;
      });
    }
    var store = read();
    delete store.participants[participantId];
    persist();
  }

  function clearAll(meeting) {
    var theme = read().theme;
    cache = { theme: theme, participants: {} };
    persist();
    if (meeting) captureDefaults(meeting);
    if (meeting) {
      meeting.participants.forEach(function (item) {
        var base = defaults[item.id];
        if (!base) return;
        item.name = base.name;
        item.model = base.model;
        item.role = base.role;
        item.avatar = base.avatar;
      });
    }
  }

  function setParticipant(participantId, patch) {
    var store = read();
    store.participants[participantId] = Object.assign({}, store.participants[participantId], patch);
    return persist();
  }

  function overrideOf(participantId) {
    return read().participants[participantId] || {};
  }

  /* 上传立绘：居中裁成 3:4 并压缩，避免 localStorage 超出配额。 */
  function fileToDataUrl(file) {
    return new Promise(function (resolve, reject) {
      if (!file || !/^image\//.test(file.type)) {
        reject(new Error('请选择图片文件'));
        return;
      }
      var reader = new FileReader();
      reader.onerror = function () { reject(new Error('读取图片失败')); };
      reader.onload = function () {
        var image = new Image();
        image.onerror = function () { reject(new Error('无法解析这张图片')); };
        image.onload = function () {
          var ratio = 480 / 640;
          var cropWidth = image.width;
          var cropHeight = image.height;
          if (cropWidth / cropHeight > ratio) cropWidth = Math.round(cropHeight * ratio);
          else cropHeight = Math.round(cropWidth / ratio);
          var offsetX = (image.width - cropWidth) / 2;
          var offsetY = (image.height - cropHeight) * 0.25;
          var canvas = document.createElement('canvas');
          canvas.width = 480;
          canvas.height = 640;
          var context = canvas.getContext('2d');
          context.fillStyle = '#ffffff';
          context.fillRect(0, 0, 480, 640);
          context.drawImage(image, offsetX, offsetY, cropWidth, cropHeight, 0, 0, 480, 640);
          resolve(canvas.toDataURL('image/jpeg', 0.82));
        };
        image.src = reader.result;
      };
      reader.readAsDataURL(file);
    });
  }

  global.Roundtable = global.Roundtable || {};
  global.Roundtable.customize = {
    read: read,
    applyTheme: applyTheme,
    setTheme: setTheme,
    captureDefaults: captureDefaults,
    defaultsOf: defaultsOf,
    applyToMeeting: applyToMeeting,
    overrideOf: overrideOf,
    setParticipant: setParticipant,
    restoreParticipant: restoreParticipant,
    clearAll: clearAll,
    fileToDataUrl: fileToDataUrl
  };
})(window);
