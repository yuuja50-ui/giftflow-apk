(() => {
  const TOKEN_KEY = "pc_power_ctrl_token";
  let pcs = [];
  let statusMap = {};
  let pendingConfirmAction = null;
  let toastTimer = null;

  const $ = (id) => document.getElementById(id);

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || "";
  }

  function setToken(token) {
    localStorage.setItem(TOKEN_KEY, token.trim());
  }

  function showToast(message, isError = false) {
    const el = $("toast");
    el.textContent = message;
    el.classList.toggle("toast-error", isError);
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3500);
  }

  function openModal(id) {
    $(id).classList.remove("hidden");
  }

  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  async function api(path, options = {}) {
    const headers = Object.assign(
      { "Content-Type": "application/json" },
      options.headers || {}
    );
    const token = getToken();
    if (token) headers["X-Auth-Token"] = token;
    const res = await fetch(path, Object.assign({}, options, { headers }));
    let data = {};
    try {
      data = await res.json();
    } catch (_) {
      data = {};
    }
    if (res.status === 401) {
      $("authWarning").classList.remove("hidden");
      $("connSummary").textContent = "PIN認証が必要です";
      throw new Error(data.error || "PINが正しくありません");
    }
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function badgeInfo(status) {
    if (!status) return { cls: "badge-checking", text: "確認中…" };
    if (status.error) return { cls: "badge-error", text: "状態取得エラー" };
    if (status.online) return { cls: "badge-online", text: status.agent_ok ? "稼働中" : "オンライン" };
    return { cls: "badge-offline", text: "オフライン" };
  }

  function renderPcs() {
    const list = $("pcList");
    const empty = $("emptyState");
    if (!pcs.length) {
      list.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");
    list.innerHTML = pcs
      .map((pc) => {
        const st = statusMap[pc.id];
        const b = badgeInfo(st);
        const detail = st?.error ? st.error : st?.detail || "状態を取得しています…";
        return `
          <article class="pc-card" data-id="${escapeHtml(pc.id)}">
            <div class="pc-card-head">
              <div>
                <h2 class="pc-name">${escapeHtml(pc.name)}</h2>
                <p class="pc-meta">MAC: ${escapeHtml(pc.mac)}${pc.ip ? ` ／ IP: ${escapeHtml(pc.ip)}` : ""}</p>
              </div>
              <span class="badge ${b.cls}">${escapeHtml(b.text)}</span>
            </div>
            <div class="status-detail">${escapeHtml(detail)}</div>
            <div class="action-grid">
              <button class="btn btn-wake" data-action="wake" data-id="${escapeHtml(pc.id)}">起動</button>
              <button class="btn btn-reboot" data-action="reboot" data-id="${escapeHtml(pc.id)}">再起動</button>
              <button class="btn btn-shutdown" data-action="shutdown" data-id="${escapeHtml(pc.id)}">シャットダウン</button>
            </div>
            <div class="card-foot">
              <button class="btn btn-ghost" data-action="edit" data-id="${escapeHtml(pc.id)}">編集</button>
              <button class="btn btn-ghost" data-action="delete" data-id="${escapeHtml(pc.id)}">削除</button>
            </div>
          </article>
        `;
      })
      .join("");
  }

  async function refreshStatuses() {
    await Promise.all(
      pcs.map(async (pc) => {
        try {
          const st = await api(`/api/pcs/${encodeURIComponent(pc.id)}/status`);
          statusMap[pc.id] = st;
        } catch (err) {
          statusMap[pc.id] = { error: err.message || "取得に失敗しました" };
        }
      })
    );
    renderPcs();
  }

  async function loadPcs() {
    try {
      const data = await api("/api/pcs");
      $("authWarning").classList.add("hidden");
      $("connSummary").textContent = `登録PC: ${data.pcs.length}台（15秒ごとに自動更新）`;
      pcs = data.pcs || [];
      renderPcs();
      if (pcs.length) await refreshStatuses();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function openAddModal() {
    $("pcModalTitle").textContent = "PCを追加";
    $("pcId").value = "";
    $("pcName").value = "";
    $("pcMac").value = "";
    $("pcIp").value = "";
    $("pcBroadcast").value = "255.255.255.255";
    $("pcWolPort").value = "9";
    $("pcAgentPort").value = "8765";
    $("pcAgentToken").value = "";
    openModal("pcModal");
  }

  function openEditModal(pc) {
    $("pcModalTitle").textContent = `PCを編集（${pc.name}）`;
    $("pcId").value = pc.id;
    $("pcName").value = pc.name;
    $("pcMac").value = pc.mac;
    $("pcIp").value = pc.ip || "";
    $("pcBroadcast").value = pc.broadcast || "255.255.255.255";
    $("pcWolPort").value = String(pc.wol_port || 9);
    $("pcAgentPort").value = String(pc.agent_port ?? 8765);
    $("pcAgentToken").value = "";
    openModal("pcModal");
  }

  function requestConfirm(title, message, btnText, onConfirm) {
    $("confirmTitle").textContent = title;
    $("confirmMessage").textContent = message;
    $("confirmOkBtn").textContent = btnText;
    pendingConfirmAction = onConfirm;
    openModal("confirmModal");
  }

  async function runPowerAction(pc, action) {
    try {
      const res = await api(`/api/pcs/${encodeURIComponent(pc.id)}/${action}`, { method: "POST" });
      showToast(res.message || "実行しました");
      setTimeout(() => refreshStatuses(), 2500);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  document.addEventListener("click", (ev) => {
    const closeId = ev.target?.dataset?.close;
    if (closeId) {
      closeModal(closeId);
      return;
    }
    if (ev.target.classList?.contains("modal-backdrop")) {
      ev.target.classList.add("hidden");
      return;
    }
    const action = ev.target?.dataset?.action;
    const id = ev.target?.dataset?.id;
    if (!action || !id) return;
    const pc = pcs.find((item) => item.id === id);
    if (!pc) return;
    if (action === "wake") {
      runPowerAction(pc, "wake");
    } else if (action === "reboot") {
      requestConfirm("再起動の確認", `「${pc.name}」を再起動しますか？`, "再起動する", () => runPowerAction(pc, "reboot"));
    } else if (action === "shutdown") {
      requestConfirm("シャットダウンの確認", `「${pc.name}」をシャットダウンしますか？`, "電源を切る", () => runPowerAction(pc, "shutdown"));
    } else if (action === "edit") {
      openEditModal(pc);
    } else if (action === "delete") {
      requestConfirm("削除の確認", `「${pc.name}」を一覧から削除しますか？`, "削除する", async () => {
        try {
          await api(`/api/pcs/${encodeURIComponent(pc.id)}`, { method: "DELETE" });
          delete statusMap[pc.id];
          showToast("削除しました");
          await loadPcs();
        } catch (err) {
          showToast(err.message, true);
        }
      });
    }
  });

  $("confirmOkBtn").addEventListener("click", async () => {
    const fn = pendingConfirmAction;
    pendingConfirmAction = null;
    closeModal("confirmModal");
    if (fn) await fn();
  });

  $("authBtn").addEventListener("click", () => {
    $("tokenInput").value = getToken();
    openModal("authModal");
  });

  $("authForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    setToken($("tokenInput").value);
    closeModal("authModal");
    await loadPcs();
  });

  $("addBtn").addEventListener("click", openAddModal);
  $("emptyAddBtn").addEventListener("click", openAddModal);
  $("refreshBtn").addEventListener("click", () => loadPcs());

  $("pcForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const id = $("pcId").value.trim();
    const payload = {
      name: $("pcName").value.trim(),
      mac: $("pcMac").value.trim(),
      ip: $("pcIp").value.trim(),
      broadcast: $("pcBroadcast").value.trim() || "255.255.255.255",
      wol_port: Number($("pcWolPort").value || 9),
      agent_port: Number($("pcAgentPort").value || 8765),
      agent_token: $("pcAgentToken").value.trim(),
    };
    try {
      if (id) {
        await api(`/api/pcs/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(payload) });
        showToast("更新しました");
      } else {
        await api("/api/pcs", { method: "POST", body: JSON.stringify(payload) });
        showToast("PCを追加しました");
      }
      closeModal("pcModal");
      await loadPcs();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  loadPcs();
  setInterval(() => {
    if (document.visibilityState === "visible" && pcs.length && $("authWarning").classList.contains("hidden")) {
      refreshStatuses();
    }
  }, 15000);
})();
