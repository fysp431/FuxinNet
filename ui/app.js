/* 福信校网通 - 前端逻辑
 * 与后端通过 window.pywebview.api 通信，状态用轮询拉取（800ms），
 * 避免任何跨线程的 evaluate_js 调用。
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const el = {
    notice: $("notice"),
    noticeText: $("noticeText"),
    noticeClose: $("noticeClose"),
    subtitle: $("subtitle"),
    pill: $("pill"),
    pillText: $("pillText"),
    mainBtn: $("mainBtn"),
    mainBtnText: $("mainBtnText"),
    netState: $("netState"),
    lastCheck: $("lastCheck"),
    failCount: $("failCount"),
    userInput: $("userInput"),
    passInput: $("passInput"),
    freqInput: $("freqInput"),
    eyeBtn: $("eyeBtn"),
    saveUser: $("saveUser"),
    savePass: $("savePass"),
    saveFreq: $("saveFreq"),
    lockBadge: $("lockBadge"),
    autoStart: $("autoStart"),
    autoScope: $("autoScope"),
    hint: $("hint"),
    log: $("log"),
    exportBtn: $("exportBtn"),
    openDirBtn: $("openDirBtn"),
    ver: $("ver"),
    toast: $("toast"),
  };

  const state = {
    running: false,
    stopping: false,
    phase: "idle",
    online: null,
    failCount: 0,
    lastCheck: "",
    cursor: 0,
    cfg: { user: "", hasPass: false, freq: 600 },
    autostart: false,
    autostartScope: "user",
    autostartSystemSupported: false,
    bootTask: { installed: false, pathOk: false, taskExe: "" },
    loadError: "",
    ready: false,
  };

  // 未保存的本地编辑（避免 800ms 轮询把失焦后的输入覆盖回旧配置）
  const dirty = { user: false, freq: false };
  // 请求在途标记：渲染时保留禁用态，避免轮询把按钮重新启用导致重复提交
  const busy = {
    main: false,
    autoStart: false,
    scope: false,
    saveUser: false,
    savePass: false,
    saveFreq: false,
  };

  // 用户手动关掉的提示不要再被 800ms 轮询反复弹出来
  let dismissedNotice = "";

  let toastTimer = 0;
  function toast(message) {
    el.toast.textContent = message;
    el.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("show"), 2600);
  }

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  /* ------------------------------------------------------------ 状态渲染 */
  function renderState() {
    const running = state.running;
    const stopping = !!state.stopping;
    const locked = running || stopping;
    const authenticating = running && state.phase === "authenticating";
    const checking = running && state.phase === "checking";

    el.pill.className = "pill";
    if (stopping) {
      el.pill.classList.add("working");
      el.pillText.textContent = "正在停止";
    } else if (running && state.phase === "waiting") {
      el.pill.classList.add("working");
      el.pillText.textContent = "等待网络";
    } else if (authenticating) {
      el.pill.classList.add("working");
      el.pillText.textContent = "正在认证";
    } else if (running) {
      el.pill.classList.add("running");
      el.pillText.textContent = "运行中";
    } else if (state.phase === "error") {
      el.pill.classList.add("error");
      el.pillText.textContent = "已停止";
    } else {
      el.pill.classList.add("idle");
      el.pillText.textContent = "未运行";
    }

    el.mainBtn.className = "main-btn " + (running ? "running" : "idle");
    el.mainBtn.disabled = stopping || busy.main;
    el.mainBtnText.textContent = stopping ? "停止中…" : running ? "停 止" : "启 动";

    if (state.online === true) {
      el.netState.textContent = "在线";
      el.netState.className = "ok";
    } else if (state.online === false) {
      el.netState.textContent = "离线";
      el.netState.className = "bad";
    } else {
      el.netState.textContent = "—";
      el.netState.className = "";
    }

    el.lastCheck.textContent = state.lastCheck || (checking ? "检测中…" : "—");
    el.failCount.textContent = String(state.failCount || 0);
    el.failCount.className = state.failCount > 0 ? "bad" : "";

    el.lockBadge.hidden = !locked;
    el.userInput.disabled = locked;
    el.passInput.disabled = locked;
    el.freqInput.disabled = locked;
    el.eyeBtn.disabled = locked;

    renderAutoStart();
    refreshSaveButtons();
  }

  function refreshNotice() {
    const stale =
      state.autostartScope === "system" &&
      state.bootTask.installed &&
      !state.bootTask.pathOk;
    let text = "";
    if (stale) {
      text =
        "开机任务指向的程序路径已失效（换过目录或版本），" +
        "请重新打开一次「开机自启」开关以重新安装。";
    } else if (state.loadError) {
      text = "配置文件读取异常，部分设置已恢复默认：" + state.loadError;
    }
    if (!text || text === dismissedNotice) {
      el.notice.hidden = true;
      return;
    }
    el.noticeText.textContent = text;
    el.notice.hidden = false;
  }

  function renderAutoStart() {
    const isSystem = state.autostartScope === "system";
    const systemSupported = !!state.autostartSystemSupported;
    const systemOption = el.autoScope.querySelector('option[value="system"]');
    if (systemOption) {
      systemOption.disabled = !systemSupported;
      systemOption.title = systemSupported
        ? ""
        : "源码运行模式不支持系统级自启，请使用打包后的 exe";
    }
    el.autoStart.classList.toggle("on", !!state.autostart);
    el.autoStart.setAttribute("aria-checked", state.autostart ? "true" : "false");
    el.autoStart.disabled = busy.autoStart;
    el.autoScope.disabled = busy.scope;
    el.autoStart.title = state.autostart
      ? "已启用，点击关闭"
      : (isSystem ? "未启用，点击开启（需管理员授权）" : "未启用，点击开启");
    if (el.autoScope.value !== state.autostartScope) {
      el.autoScope.value = state.autostartScope;
    }
    refreshNotice();
  }

  function refreshSaveButtons() {
    const locked = state.running || state.stopping;

    const userValue = el.userInput.value.trim();
    const userDirty = !locked && userValue !== "" && userValue !== state.cfg.user;
    el.saveUser.classList.toggle("active", userDirty);
    el.saveUser.disabled = !userDirty || busy.saveUser;

    const passDirty = !locked && el.passInput.value.length > 0;
    el.savePass.classList.toggle("active", passDirty);
    el.savePass.disabled = !passDirty || busy.savePass;

    const freqValue = Number(el.freqInput.value);
    const freqDirty =
      !locked &&
      el.freqInput.value !== "" &&
      Number.isFinite(freqValue) &&
      freqValue !== state.cfg.freq;
    el.saveFreq.classList.toggle("active", freqDirty);
    el.saveFreq.disabled = !freqDirty || busy.saveFreq;
  }

  /* ------------------------------------------------------------ 日志 */
  function appendEntries(entries) {
    if (!entries || !entries.length) return;
    const nearBottom =
      el.log.scrollHeight - el.log.scrollTop - el.log.clientHeight < 60;

    for (const item of entries) {
      const line = document.createElement("div");
      line.className = "line";
      const text = item.text || "";
      if (/失败|错误|异常|无法连接/.test(text)) line.classList.add("err");
      else if (/成功|网络正常|已恢复/.test(text)) line.classList.add("ok");

      const t = document.createElement("span");
      t.className = "t";
      t.textContent = item.time || "";
      const m = document.createElement("span");
      m.className = "m";
      m.textContent = text;

      line.appendChild(t);
      line.appendChild(m);
      el.log.appendChild(line);
    }

    const empty = el.log.querySelector(".empty");
    if (empty) empty.remove();

    while (el.log.childElementCount > 400) {
      el.log.removeChild(el.log.firstElementChild);
    }
    if (nearBottom) el.log.scrollTop = el.log.scrollHeight;
  }

  function showEmptyLog() {
    if (el.log.querySelector(".empty")) return;
    const div = document.createElement("div");
    div.className = "empty";
    div.textContent = "暂无日志。点击「启动」开始自动检测网络。";
    el.log.appendChild(div);
  }

  /* ------------------------------------------------------------ 配置同步 */
  function hydrateConfig(cfg) {
    if (!cfg) return;
    const prev = state.cfg || {};
    const userChanged = prev.user !== cfg.user;
    const freqChanged = prev.freq !== cfg.freq;
    state.cfg = cfg;
    if (
      document.activeElement !== el.userInput &&
      (userChanged || !dirty.user)
    ) {
      const wantUser = cfg.user || "";
      if (el.userInput.value !== wantUser) el.userInput.value = wantUser;
      if (userChanged) dirty.user = false;
    }
    el.passInput.placeholder = cfg.hasPass ? "已保存，留空则不修改" : "请输入密码";
    if (
      document.activeElement !== el.freqInput &&
      (freqChanged || !dirty.freq)
    ) {
      const wantFreq = String(cfg.freq);
      if (el.freqInput.value !== wantFreq) el.freqInput.value = wantFreq;
      if (freqChanged) dirty.freq = false;
    }
    el.hint.textContent = cfg.hasPass
      ? "提示：学号/密码已加密保存在程序目录；运行中不可修改。"
      : "提示：填写学号与密码并分别「保存」后才能启动；运行中不可修改。";
  }

  /* ------------------------------------------------------------ 后端调用 */
  async function invoke(method, args, silent) {
    const backend = api();
    if (!backend || typeof backend[method] !== "function") {
      if (!silent) toast("后端未就绪");
      return null;
    }
    try {
      return await backend[method](...args);
    } catch (err) {
      if (!silent) toast("调用失败：" + err);
      return null;
    }
  }

  async function call(method, ...args) {
    return invoke(method, args, false);
  }

  async function callSilent(method, ...args) {
    return invoke(method, args, true);
  }

  function applyReply(reply) {
    if (!reply) return;
    if (reply.config) hydrateConfig(reply.config);
    if (reply.bootTask) state.bootTask = reply.bootTask;
    if (reply.state) {
      state.running = !!reply.state.running;
      state.stopping = !!reply.state.stopping;
      state.phase = reply.state.phase || "idle";
      state.online = reply.state.online;
      state.failCount = reply.state.failCount || 0;
      state.lastCheck = reply.state.lastCheck || "";
      renderState();
    }
    if (typeof reply.cursor === "number") state.cursor = reply.cursor;
    if (reply.message) toast(reply.message);
  }

  /* ------------------------------------------------------------ 轮询 */
  let polling = false;
  async function poll() {
    if (polling || !state.ready) return;
    polling = true;
    try {
      const data = await callSilent("poll", state.cursor);
      if (data) {
        if (data.config) hydrateConfig(data.config);
        if (data.state) {
          const prevPhase = state.phase;
          state.running = !!data.state.running;
          state.stopping = !!data.state.stopping;
          state.phase = data.state.phase || "idle";
          state.online = data.state.online;
          state.failCount = data.state.failCount || 0;
          state.lastCheck = data.state.lastCheck || "";
          // 每次轮询后都重绘，避免 phase/online/failCount/lastCheck 变化未反映
          renderState();
          if (state.phase === "error" && prevPhase !== "error" && data.state.message) {
            toast(data.state.message);
          }
        }
        if (Array.isArray(data.entries)) appendEntries(data.entries);
        if (typeof data.cursor === "number") state.cursor = data.cursor;
      }
    } finally {
      polling = false;
    }
  }

  /* ------------------------------------------------------------ 初始化 */
  let pollTimer = 0;
  let bootstrapTimer = 0;
  let bootstrapPending = false;
  async function bootstrap(attempt = 0) {
    if (state.ready || bootstrapPending) return;
    bootstrapPending = true;
    const data = await callSilent("bootstrap");
    bootstrapPending = false;
    if (!data) {
      if (attempt === 0) {
        showEmptyLog();
        toast("等待后端连接…");
      }
      if (attempt < 20) {
        clearTimeout(bootstrapTimer);
        bootstrapTimer = setTimeout(
          () => bootstrap(attempt + 1),
          Math.min(2000, 400 + attempt * 400)
        );
      }
      return;
    }
    clearTimeout(bootstrapTimer);
    state.ready = true;
    el.ver.textContent = data.version || "v2.1.0-alpha2";
    state.autostart = !!data.autostart;
    state.autostartScope = data.autostartScope === "system" ? "system" : "user";
    state.autostartSystemSupported = !!data.autostartSystemSupported;
    state.bootTask = data.bootTask || state.bootTask;
    state.loadError = data.loadError || "";
    if (data.subtitle) el.subtitle.textContent = data.subtitle;
    if (data.cursor) state.cursor = data.cursor;
    hydrateConfig(data.config);
    refreshNotice();
    if (data.state) {
      state.running = !!data.state.running;
      state.stopping = !!data.state.stopping;
      state.phase = data.state.phase || "idle";
      state.online = data.state.online;
      state.failCount = data.state.failCount || 0;
      state.lastCheck = data.state.lastCheck || "";
    }
    renderState();
    if (Array.isArray(data.entries) && data.entries.length) {
      appendEntries(data.entries);
      el.log.scrollTop = el.log.scrollHeight;
    } else {
      showEmptyLog();
    }
    if (!pollTimer) pollTimer = setInterval(poll, 800);
  }

  function setPasswordVisible(visible) {
    el.passInput.type = visible ? "text" : "password";
    el.eyeBtn.setAttribute("aria-pressed", visible ? "true" : "false");
    el.eyeBtn.setAttribute("aria-label", visible ? "隐藏密码" : "显示密码");
  }

  /* ------------------------------------------------------------ 事件绑定 */
  function bind() {
    el.mainBtn.addEventListener("click", async () => {
      if (state.stopping || busy.main) return;
      busy.main = true;
      el.mainBtn.disabled = true;
      try {
        const reply = state.running ? await call("stop") : await call("start");
        applyReply(reply);
      } finally {
        busy.main = false;
        renderState();
      }
    });

    el.saveUser.addEventListener("click", async () => {
      if (busy.saveUser) return;
      busy.saveUser = true;
      el.saveUser.disabled = true;
      try {
        const reply = await call("save_user", el.userInput.value);
        if (reply && reply.ok) dirty.user = false;
        applyReply(reply);
      } finally {
        busy.saveUser = false;
        refreshSaveButtons();
      }
    });

    el.savePass.addEventListener("click", async () => {
      if (busy.savePass) return;
      busy.savePass = true;
      el.savePass.disabled = true;
      try {
        const reply = await call("save_pass", el.passInput.value);
        if (reply && reply.ok) {
          el.passInput.value = "";
          setPasswordVisible(false);
        }
        applyReply(reply);
        refreshSaveButtons();
      } finally {
        busy.savePass = false;
        refreshSaveButtons();
      }
    });

    el.saveFreq.addEventListener("click", async () => {
      if (busy.saveFreq) return;
      busy.saveFreq = true;
      el.saveFreq.disabled = true;
      try {
        const reply = await call("save_freq", el.freqInput.value);
        if (reply && reply.ok) dirty.freq = false;
        applyReply(reply);
      } finally {
        busy.saveFreq = false;
        refreshSaveButtons();
      }
    });

    el.autoScope.addEventListener("change", async () => {
      if (busy.scope) return;
      const scope = el.autoScope.value === "system" ? "system" : "user";
      busy.scope = true;
      el.autoScope.disabled = true;
      try {
        const reply = await call("set_autostart_scope", scope);
        if (reply) {
          // 信任后端 normalize_scope 的归一化结果，不用请求值覆盖本地状态
          if (reply.autostartScope) state.autostartScope = reply.autostartScope;
          if (typeof reply.autostart === "boolean") state.autostart = reply.autostart;
          if (typeof reply.autostartSystemSupported === "boolean") {
            state.autostartSystemSupported = reply.autostartSystemSupported;
          }
          if (reply.bootTask) state.bootTask = reply.bootTask;
          toast(reply.message || "已切换");
        }
      } finally {
        busy.scope = false;
        renderAutoStart();
      }
    });

    el.autoStart.addEventListener("click", async () => {
      if (busy.autoStart) return;
      busy.autoStart = true;
      el.autoStart.disabled = true;
      try {
        const want = !state.autostart;
        const reply = await call("set_autostart", want, state.autostartScope);
        if (reply) {
          // 以后端回包为准，开关状态与开机任务状态一起同步
          if (typeof reply.autostart === "boolean") state.autostart = reply.autostart;
          if (reply.autostartScope) state.autostartScope = reply.autostartScope;
          if (typeof reply.autostartSystemSupported === "boolean") {
            state.autostartSystemSupported = reply.autostartSystemSupported;
          }
          if (reply.bootTask) state.bootTask = reply.bootTask;
          toast(
            reply.message ||
              (state.autostart ? "开机自启已开启" : "开机自启已关闭")
          );
        }
      } finally {
        busy.autoStart = false;
        renderAutoStart();
      }
    });

    el.eyeBtn.addEventListener("click", () => {
      setPasswordVisible(el.passInput.type === "password");
    });

    el.exportBtn.addEventListener("click", async () => {
      const reply = await call("export_log");
      if (reply && reply.ok) toast("日志已导出：" + reply.message);
      else if (reply) toast(reply.message || "导出失败");
    });

    el.openDirBtn.addEventListener("click", async () => {
      const reply = await call("open_log_dir");
      if (reply && !reply.ok) toast(reply.message || "无法打开目录");
    });

    el.noticeClose.addEventListener("click", () => {
      dismissedNotice = el.noticeText.textContent;
      el.notice.hidden = true;
    });

    for (const input of [el.userInput, el.passInput, el.freqInput]) {
      if (input === el.userInput || input === el.passInput) {
        // 只允许 ASCII 可打印字符：过滤中文、空格、emoji 与控制字符。
        // 后端 save_user / save_pass 还会再校验一次，前端过滤可被绕过也不能省后端。
        input.addEventListener("input", () => {
          const cleaned = input.value.replace(/[^\x21-\x7E]/g, "");
          if (cleaned !== input.value) {
            input.value = cleaned;
            toast("已过滤中文、空格与不可见字符");
          }
          if (input === el.userInput) dirty.user = true;
          refreshSaveButtons();
        });
      } else {
        input.addEventListener("input", () => {
          dirty.freq = true;
          refreshSaveButtons();
        });
      }
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          if (input === el.userInput) el.saveUser.click();
          else if (input === el.passInput) el.savePass.click();
          else el.saveFreq.click();
        }
      });
    }
  }

  function start() {
    bind();
    if (window.pywebview && window.pywebview.api) {
      bootstrap();
    } else {
      window.addEventListener("pywebviewready", () => bootstrap(), { once: true });
      setTimeout(() => {
        if (!state.ready) {
          if (window.pywebview && window.pywebview.api) {
            bootstrap();
          } else {
            showEmptyLog();
            toast("等待后端连接…");
          }
        }
      }, 3000);
    }
  }

  document.addEventListener("DOMContentLoaded", start);
})();
