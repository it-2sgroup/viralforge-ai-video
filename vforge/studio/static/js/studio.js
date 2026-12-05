/**
 * FLOW STUDIO — Main Application Controller (ES Module, Zero-Build).
 * Connects UI events, modals, multi-account controls, and live parallel scene reconciliation.
 */

import { apiCall, escAttr, escHtml, fmtClock, fmtDuration, fmtFull, getAuthToken, icon, setAuthToken, showToast } from "./api.js?v=20261205";
import { parseRenderingSceneOrders, reconcileQuickGallery, reconcileScenesGrid } from "./dom.js?v=20261205";
import { renderCampaignDetail, renderCampaignGrid, renderVideoSwitch, stageTime } from "./campaigns.js?v=20261205";
import { renderResearch } from "./research.js?v=20261205";

const state = {
  currentUser: null,
  genresList: [],
  flowAccounts: [],
  currentProject: null,
  campaigns: [],
  currentCampaign: null, // the campaign (with its videos) of the open campaign page / open video
  campaignScope: "all",
  campaignFilter: "all",
  campaignSearch: "",
  newVideoCampaignId: null,
  moveVideo: null, // { id, title, fromCampaignId } while the "move video" dialog is open
  openResearch: new Set(), // video ids whose research panel is expanded on the campaign page
  researchCache: new Map(), // video id -> last /research payload (repainted at once after a re-render)
  researchFetchedAt: new Map(),
  studioTab: "media", // "research" | "media" for the open video
  studioTabFor: 0, // video id the tab was chosen for (so a reload of the same video keeps the person's tab)
  routeSeq: 0,
  lastOverviewAt: 0,
  sceneFilter: "all",
  lastJobStatus: "idle",
  lastCompletedSteps: 0,
  renderingOrders: new Set(),
  pollTimer: null,
  mediaTimer: null,
  mediaSig: "",
  mediaSigFor: 0,
  mediaPolling: false,
  lastMediaSeq: 0,
  flowSessionTimer: null,
  editReqTimer: null,
  flowDeadNotified: false,
  flowBadgeBase: null,
};

/* ---------- Modal & View Navigation ---------- */

export function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
}

export function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
}

export function switchView(viewId, btn, tabView) {
  document.querySelectorAll(".view-section").forEach((s) => s.classList.remove("active"));
  const section = document.getElementById(viewId);
  if (section) section.classList.add("active");

  document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
  if (btn) {
    btn.classList.add("active");
  } else {
    const matchBtn = document.querySelector(`.nav-tab[data-view="${tabView || viewId}"]`);
    if (matchBtn) matchBtn.classList.add("active");
  }

  if (viewId === "quickView") loadQuickGallery();
  if (viewId === "flowAccountsView") loadFlowAccounts();
  if (viewId === "usersView") loadUsersList();
}

function selectedRenderAccountId() {
  const sel = document.getElementById("renderAccountSelect");
  if (!sel || !sel.value) return null;
  const parsed = parseInt(sel.value, 10);
  return Number.isFinite(parsed) ? parsed : null;
}

/* ---------- Bootstrap & Auth ---------- */

async function bootstrapApp() {
  // No auto-login: without a valid session token the user signs in explicitly.
  const me = await apiCall("/api/auth/me", "GET", null, { silentError: true });
  if (me.unauthorized || !me.ok) {
    openModal("loginModal");
    return;
  }

  state.currentUser = me.user;
  document.getElementById("currentUserName").textContent = state.currentUser.display_name;
  document.getElementById("currentUserRole").textContent = state.currentUser.role.toUpperCase();
  const avatar = document.getElementById("userAvatar");
  if (avatar) {
    const parts = String(state.currentUser.display_name || state.currentUser.username || "?").trim().split(/\s+/);
    avatar.textContent = ((parts[0] || "?")[0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
  }

  const fb = document.getElementById("flowAccountBadge");
  if (me.flow_account && me.flow_account.cookie_count > 0) {
    fb.className = "pill-flow";
    fb.textContent = `${me.flow_account.label} · ${me.flow_account.cookie_count} cookies`;
  } else {
    fb.className = "pill-flow warn";
    fb.textContent = "Chưa nạp cookie Flow";
  }
  state.flowBadgeBase = { className: fb.className, text: fb.textContent };
  if (!fb.dataset.bound) {
    fb.dataset.bound = "1";
    fb.addEventListener("click", () => {
      if (fb.dataset.dead === "1") triggerInteractiveFlowLogin();
    });
  }
  pollFlowSession();
  if (!state.flowSessionTimer) state.flowSessionTimer = window.setInterval(pollFlowSession, 60000);

  const gRes = await apiCall("/api/genres", "GET", null, { silentError: true });
  state.genresList = gRes.genres || [];
  populateGenresSelect();

  await Promise.all([loadFlowAccounts(), loadQuickGallery(), loadUsersList()]);
  await handleRoute();

  if (!state.pollTimer) {
    state.pollTimer = window.setInterval(pollUserJob, 1200);
  }
  // Live media: the open video refreshes within ~1 s of ANY process saving a picture / clip (this server's own job, or a
  // `vf gen` an agent runs from the CLI, which the in-memory job tracker above cannot see).
  if (!state.mediaTimer) {
    state.mediaTimer = window.setInterval(pollProjectMedia, 1000);
  }
}

async function submitLogin(ev) {
  if (ev) ev.preventDefault();
  const username = document.getElementById("loginUsername").value.trim();
  const password = document.getElementById("loginPassword").value;
  if (!username || !password) {
    showToast("Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu.", "warning");
    return;
  }
  const res = await apiCall("/api/auth/login", "POST", { username, password });
  if (res.ok) {
    setAuthToken(res.token);
    document.getElementById("loginPassword").value = "";
    closeModal("loginModal");
    showToast(`Xin chào ${res.user.display_name}!`, "success");
    await bootstrapApp();
  }
}

async function logoutSession() {
  await apiCall("/api/auth/logout", "POST", {}, { silentError: true });
  setAuthToken("");
  state.currentUser = null;
  showToast("Đã đăng xuất phiên làm việc.", "info");
  openModal("loginModal");
}

async function submitChangePassword(ev) {
  if (ev) ev.preventDefault();
  const oldPassword = document.getElementById("cpOldPassword").value;
  const newPassword = document.getElementById("cpNewPassword").value;
  if (newPassword.length < 8) {
    showToast("Mật khẩu mới phải có ít nhất 8 ký tự.", "warning");
    return;
  }
  const res = await apiCall("/api/auth/change-password", "POST", {
    old_password: oldPassword,
    new_password: newPassword,
  });
  if (res.ok) {
    document.getElementById("cpOldPassword").value = "";
    document.getElementById("cpNewPassword").value = "";
    closeModal("changePasswordModal");
    showToast("Đã đổi mật khẩu thành công!", "success");
  }
}

/* ---------- Genres & Projects ---------- */

function populateGenresSelect() {
  const sel = document.getElementById("npGenre");
  if (!sel) return;
  sel.innerHTML = "";
  state.genresList.forEach((g) => {
    const opt = document.createElement("option");
    opt.value = g.id;
    opt.textContent = String(g.name || g.id).replace(/^[^\p{L}\p{N}]+/u, ""); // drop decorative leading emoji
    sel.appendChild(opt);
  });
  onGenreChange();
}

function onGenreChange() {
  const gid = document.getElementById("npGenre").value;
  const g = state.genresList.find((x) => x.id === gid);
  if (g) {
    document.getElementById("npSceneCount").value = g.default_scenes;
    document.getElementById("npDuration").value = g.default_duration;
    document.getElementById("npRatio").value = g.default_ratio;
    document.getElementById("genreDescNote").textContent = g.description;
  }
}

/* ---------- Routing: #/campaigns  ·  #/campaign/<id>  ·  #/video/<id> ---------- */

function parseHash() {
  const [kind, id] = location.hash.replace(/^#\/?/, "").split("/");
  const num = Number(id);
  return { kind: kind || "campaigns", id: Number.isFinite(num) && num > 0 ? num : null };
}

export function navigate(hash) {
  if (location.hash === hash) handleRoute();
  else location.hash = hash;
}

async function handleRoute() {
  if (!state.currentUser) return;
  const { kind, id } = parseHash();
  if (kind === "campaign" && id) await showCampaign(id);
  else if (kind === "video" && id) await openVideo(id);
  else if (kind === "campaigns") await showCampaigns();
}

function campaignsTab() {
  return document.querySelector('.nav-tab[data-view="campaignsView"]');
}

async function loadCampaigns() {
  const res = await apiCall(`/api/campaigns?scope=${encodeURIComponent(state.campaignScope)}`);
  state.lastOverviewAt = Date.now();
  if (!res.ok) return;
  state.campaigns = res.campaigns || [];
  renderCampaigns();
}

function renderCampaigns() {
  renderCampaignGrid(document.getElementById("campaignGrid"), state.campaigns, {
    filter: state.campaignFilter,
    query: state.campaignSearch,
  });
}

async function showCampaigns() {
  state.routeSeq += 1;
  switchView("campaignsView");
  await loadCampaigns();
}

async function fetchCampaign(id) {
  const res = await apiCall(`/api/campaigns/${id}`, "GET", null, { silentError: true });
  state.lastOverviewAt = Date.now();
  return res.ok ? res.campaign : null;
}

function renderCampaignPage() {
  if (!state.currentCampaign) return;
  renderCampaignDetail(state.currentCampaign, {
    crumb: document.getElementById("cdCrumbTitle"),
    title: document.getElementById("cdTitle"),
    sub: document.getElementById("cdSub"),
    stats: document.getElementById("cdStats"),
    list: document.getElementById("videoList"),
  }, state.openResearch);
  state.currentCampaign.videos.forEach((v) => paintCampaignResearch(v.id));
}

async function showCampaign(id) {
  const seq = ++state.routeSeq;
  const campaign = await fetchCampaign(id);
  if (seq !== state.routeSeq) return;
  if (!campaign) {
    showToast("Không tìm thấy chiến dịch.", "warning");
    navigate("#/campaigns");
    return;
  }
  state.currentCampaign = campaign;
  switchView("campaignDetailView", null, "campaignsView");
  renderCampaignPage();
}

async function openVideo(id) {
  const seq = ++state.routeSeq;
  const res = await apiCall(`/api/projects/${id}`, "GET", null, { silentError: true });
  if (seq !== state.routeSeq) return;
  if (!res.ok || !res.project) {
    showToast("Không tìm thấy video.", "warning");
    navigate("#/campaigns");
    return;
  }
  const switchedProject = !state.currentProject || state.currentProject.id !== res.project.id;
  state.currentProject = res.project;
  if (switchedProject) document.getElementById("scenesContainer").innerHTML = "";
  switchView("studioView");
  renderCurrentProject();
  if (state.studioTabFor !== res.project.id) {
    state.studioTabFor = res.project.id;
    const rs = res.project.research || {};
    // while the agent is still researching (or there are no scenes yet) the research tab is the one to watch
    setStudioTab(rs.tracked && rs.phase !== "ready" || !res.project.scenes.length ? "research" : "media");
  } else {
    setStudioTab(state.studioTab);
  }
  await refreshStudioCrumbs();
}

/* ---------- Research phase (live): the video page tab and the accordion of every video on the campaign page ---------- */

async function fetchResearch(pid) {
  const res = await apiCall(`/api/projects/${pid}/research`, "GET", null, { silentError: true });
  state.researchFetchedAt.set(pid, Date.now());
  if (!res.ok) return null;
  state.researchCache.set(pid, res.research);
  return res.research;
}

function paintCampaignResearch(pid) {
  const el = document.querySelector(`[data-video-research="${pid}"]`);
  const data = state.researchCache.get(pid);
  if (el && !el.hidden && data) renderResearch(el, data);
}

async function toggleVideoResearch(pid) {
  const panel = document.querySelector(`[data-video-research="${pid}"]`);
  const item = document.querySelector(`[data-video-item="${pid}"]`);
  if (!panel || !item) return;
  const open = !state.openResearch.has(pid);
  if (open) state.openResearch.add(pid);
  else state.openResearch.delete(pid);
  panel.hidden = !open;
  item.classList.toggle("is-open", open);
  const btn = item.querySelector('[data-action="toggle-research"]');
  if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
  if (!open) return;
  if (state.researchCache.has(pid)) paintCampaignResearch(pid);
  else panel.innerHTML = `<p class="rp-muted">Đang tải nội dung nghiên cứu…</p>`;
  await fetchResearch(pid);
  paintCampaignResearch(pid);
}

function setStudioTab(tab) {
  state.studioTab = tab;
  const research = tab === "research";
  document.getElementById("studioResearch").hidden = !research;
  document.getElementById("studioMedia").hidden = research;
  document.querySelector("#studioView .project-toolbar").classList.toggle("is-research", research);
  document.querySelectorAll(".studio-tab").forEach((b) => b.classList.toggle("active", b.dataset.studioTab === tab));
  if (research && state.currentProject) {
    const pid = state.currentProject.id;
    if (state.researchCache.has(pid)) renderResearch(document.getElementById("studioResearch"), state.researchCache.get(pid));
    fetchResearch(pid).then((r) => {
      if (r && state.currentProject && state.currentProject.id === pid && state.studioTab === "research") renderResearch(document.getElementById("studioResearch"), r);
    });
  }
}

/** Poll the research panels that are on screen: every ~1.5 s while the agent is running, every ~3 s otherwise. */
async function refreshResearchPanels() {
  const targets = [];
  if (document.getElementById("campaignDetailView").classList.contains("active")) targets.push(...state.openResearch);
  if (document.getElementById("studioView").classList.contains("active") && state.studioTab === "research" && state.currentProject) {
    targets.push(state.currentProject.id);
  }
  for (const pid of new Set(targets)) {
    const cached = state.researchCache.get(pid);
    const every = cached && cached.running ? 1500 : 3000;
    if (Date.now() - (state.researchFetchedAt.get(pid) || 0) < every) continue;
    const data = await fetchResearch(pid);
    if (!data) continue;
    if (state.studioTab === "research" && state.currentProject && state.currentProject.id === pid && document.getElementById("studioView").classList.contains("active")) {
      renderResearch(document.getElementById("studioResearch"), data);
    }
    paintCampaignResearch(pid);
  }
}

async function refreshStudioCrumbs() {
  const p = state.currentProject;
  if (!p) return;
  const cid = p.campaign ? p.campaign.id : null;
  if (cid && (!state.currentCampaign || state.currentCampaign.id !== cid || !state.currentCampaign.videos.some((v) => v.id === p.id))) {
    const campaign = await fetchCampaign(cid);
    if (campaign) state.currentCampaign = campaign;
  }
  const crumb = document.getElementById("crumbCampaign");
  crumb.textContent = p.campaign ? p.campaign.title : "Chiến dịch";
  crumb.href = cid ? `#/campaign/${cid}` : "#/campaigns";
  const videos = state.currentCampaign && state.currentCampaign.id === cid ? state.currentCampaign.videos : [];
  renderVideoSwitch(document.getElementById("videoSwitch"), videos, p.id, p.title);
}

/** Reload the open video (scenes, master) in place, without touching the view or the route. */
async function loadSelectedProject() {
  if (!state.currentProject) return;
  const res = await apiCall(`/api/projects/${state.currentProject.id}`, "GET", null, { silentError: true });
  if (res.ok && res.project && state.currentProject && state.currentProject.id === res.project.id) {
    state.currentProject = res.project;
    renderCurrentProject();
  }
}

/** Live refresh of whichever overview page is on screen (campaign grid / campaign page). */
async function refreshOverview(force = false) {
  const gridVisible = document.getElementById("campaignsView").classList.contains("active");
  const pageVisible = document.getElementById("campaignDetailView").classList.contains("active");
  if (!gridVisible && !pageVisible) return;
  const live = gridVisible
    ? state.campaigns.some((c) => c.videos_running > 0)
    : Boolean(state.currentCampaign && state.currentCampaign.videos_running > 0);
  if (!force && Date.now() - state.lastOverviewAt < (live ? 2500 : 4000)) return;
  state.lastOverviewAt = Date.now();
  if (gridVisible) {
    await loadCampaigns();
  } else if (state.currentCampaign) {
    const campaign = await fetchCampaign(state.currentCampaign.id);
    if (campaign && document.getElementById("campaignDetailView").classList.contains("active")) {
      state.currentCampaign = campaign;
      renderCampaignPage();
    }
  }
}

/** "Tạo lúc / Hoàn thành lúc" chips and the per-step completion list of the sidebar. */
function renderStageTimes(p) {
  const pipe = p.pipeline || { stages: [], timing: {} };
  const t = pipe.timing || {};
  const setChip = (id, ts) => {
    const chip = document.getElementById(`${id}Chip`);
    if (!chip) return;
    chip.hidden = !ts;
    document.getElementById(id).textContent = fmtClock(ts);
    chip.title = fmtFull(ts);
  };
  setChip("metaCreated", t.created_at);
  setChip("metaFinished", t.finished_at);
  const box = document.getElementById("stageTimes");
  if (!box) return;
  const rows = (pipe.stages || [])
    .filter((s) => s.state !== "skipped")
    .map((s) => {
      const tm = stageTime(s);
      const extra = s.finished_at && s.span_sec ? ` · ${fmtDuration(s.span_sec)}` : "";
      const right = tm.text ? `${escHtml(tm.text)}${extra}` : "—";
      const note = s.draft ? " (bản tạm)" : s.state === "running" ? " (đang chạy)" : s.state === "partial" ? ` (${s.done}/${s.total})` : "";
      return `<div class="st-row is-${s.state}" title="${escAttr(tm.tip)}"><span class="st-name">${escHtml(s.label)}${escHtml(note)}</span><span class="st-at${tm.live ? " is-live" : ""}">${right}</span></div>`;
    });
  if (t.finished_at && (t.first_at || t.created_at) && t.finished_at > (t.first_at || t.created_at)) {
    rows.push(`<div class="st-row is-total"><span class="st-name">Tổng thời gian</span><span class="st-at">${escHtml(fmtDuration(t.finished_at - (t.first_at || t.created_at)))}</span></div>`);
  }
  const html = rows.join("");
  if (box.dataset.sig !== html) {
    box.dataset.sig = html;
    box.innerHTML = html;
  }
}

function renderCurrentProject() {
  const p = state.currentProject;
  if (!p) return;

  const liveDot = document.querySelector("#studioTabResearch .live-dot");
  if (liveDot) liveDot.hidden = !(p.research && p.research.running);
  const doneCount = (p.scenes || []).filter((s) => Boolean(s.video_clip_url)).length;
  const editorBtn = document.getElementById("openEditorBtn");
  if (editorBtn) {
    const ready = p.scenes.length > 0 && doneCount === p.scenes.length;
    editorBtn.disabled = !ready;
    editorBtn.title = ready ? "Mở video này trong editor (OpenCut) để cắt, ghép, thêm chữ và xuất" : `Cần đủ clip cho mọi cảnh (đang có ${doneCount}/${p.scenes.length})`;
  }
  document.getElementById("metaGenre").textContent = p.video_genre;
  document.getElementById("metaRatio").textContent = p.aspect_ratio;
  document.getElementById("metaSceneCount").textContent = `${doneCount}/${p.scenes.length} cảnh xong`;
  document.getElementById("metaDuration").textContent = `${p.target_duration}s`;
  document.getElementById("metaAuthor").textContent = p.author_name || "Admin";

  renderStageTimes(p);
  renderEditRequest(p.edit_request, p.scenes.length > 0 && doneCount === p.scenes.length, doneCount, p.scenes.length);
  const premiumChip = document.getElementById("metaPremiumChip");
  if (premiumChip) {
    const n = (p.scenes || []).filter((s) => s.video_model_effective === "veo3-quality").length;
    const budget = p.premium_budget || 0;
    document.getElementById("metaPremium").textContent = `${n}/${budget}`;
    premiumChip.classList.toggle("is-warn", n > budget);
    premiumChip.title = n > budget ? "Vượt mức khuyến nghị: Veo 3 Quality tốn nhiều credit Flow" : "Số cảnh dùng Veo 3 Quality / mức khuyến nghị";
  }

  const speedSel = document.getElementById("speedMultiplierInput");
  if (speedSel && p.speed_multiplier && document.activeElement !== speedSel) {
    const spdStr = String(p.speed_multiplier);
    if ([...speedSel.options].some((o) => o.value === spdStr)) {
      speedSel.value = spdStr;
    }
  }

  const m1080 = document.getElementById("master1080pLink");
  if (m1080) {
    if (p.merged_1080p_url) {
      m1080.href = p.merged_1080p_url;
      m1080.hidden = false;
    } else {
      m1080.hidden = true;
    }
  }
  const mv = document.getElementById("masterVideoPlayer");
  const me = document.getElementById("masterVideoEmpty");
  if (p.merged_video_url) {
    if (mv.dataset.src !== p.merged_video_url) {
      mv.src = p.merged_video_url;
      mv.dataset.src = p.merged_video_url;
    }
    mv.style.display = "block";
    me.style.display = "none";
  } else {
    mv.removeAttribute("src");
    mv.dataset.src = "";
    mv.style.display = "none";
    me.style.display = "block";
  }

  // Reference product images
  const abox = document.getElementById("projectAssetsBox");
  const assetsSig = JSON.stringify(p.reference_assets || []);
  if (abox.dataset.sig !== assetsSig) {
    abox.dataset.sig = assetsSig;
    abox.innerHTML = "";
    (p.reference_assets || []).forEach((url) => {
      const img = document.createElement("img");
      img.src = url;
      img.className = "asset-thumb";
      img.title = url.split("/").pop();
      abox.appendChild(img);
    });
  }

  reconcileScenesGrid(
    document.getElementById("scenesContainer"),
    p,
    state.renderingOrders,
    state.sceneFilter,
  );
}

/* ---------- Scene CRUD & Parallel Generation ---------- */

async function saveScene(scId, { reload = true, toast = true } = {}) {
  const refEl = document.getElementById(`sc_ref_${scId}`);
  const ostEl = document.getElementById(`sc_ost_${scId}`);
  const modelEl = document.getElementById(`sc_model_${scId}`);
  const imgModelEl = document.getElementById(`sc_imodel_${scId}`);
  const inModeEl = document.getElementById(`sc_inmode_${scId}`);
  const sFrameEl = document.getElementById(`sc_sframe_${scId}`);
  const eFrameEl = document.getElementById(`sc_eframe_${scId}`);
  const eImgPromptEl = document.getElementById(`sc_eimgp_${scId}`);
  const keyEl = document.getElementById(`sc_key_${scId}`);
  const maxDur = (state.currentProject && state.currentProject.max_scene_duration_sec) || 6;
  const rawDur = parseFloat(document.getElementById(`sc_dur_${scId}`).value || "3");
  const clampedDur = Math.min(maxDur, Math.max(1.5, Number.isFinite(rawDur) ? rawDur : 3));
  document.getElementById(`sc_dur_${scId}`).value = String(clampedDur);

  const res = await apiCall(`/api/scenes/${scId}`, "PUT", {
    phase_label: document.getElementById(`sc_phase_${scId}`).value,
    duration_sec: clampedDur,
    camera_move: document.getElementById(`sc_cam_${scId}`).value,
    description_vi: document.getElementById(`sc_desc_${scId}`).value,
    on_screen_text: ostEl ? ostEl.value : undefined,
    voiceover_vi: document.getElementById(`sc_vo_${scId}`).value,
    image_prompt: document.getElementById(`sc_imgp_${scId}`).value,
    video_prompt: document.getElementById(`sc_vidp_${scId}`).value,
    end_image_prompt: eImgPromptEl ? eImgPromptEl.value : undefined,
    ref_image_relpath: refEl ? refEl.value : undefined,
    start_frame_relpath: sFrameEl ? sFrameEl.value : undefined,
    end_frame_relpath: eFrameEl ? eFrameEl.value : undefined,
    image_model: imgModelEl ? imgModelEl.value : undefined,
    video_model: modelEl ? modelEl.value : undefined,
    video_input_mode: inModeEl ? inModeEl.value : undefined,
    key_scene: keyEl ? keyEl.checked : undefined,
  });
  if (res.ok) {
    const card = document.getElementById(`scene-card-${scId}`);
    if (card) card.classList.remove("dirty");
    if (toast) showToast("Đã lưu cài đặt phân cảnh.", "success", 2000);
    if (reload) await loadSelectedProject();
  }
}

async function retrySingleScene(scId) {
  if (!state.currentProject) return;
  if (document.getElementById(`sc_imgp_${scId}`)) {
    await saveScene(scId, { reload: false, toast: false });
  }
  const ffToggle = document.getElementById("useFirstFrameToggle");
  const useFF = ffToggle ? ffToggle.checked : true;
  const res = await apiCall(`/api/projects/${state.currentProject.id}/generate`, "POST", {
    scene_ids: [scId],
    gen_mode: "video",
    use_first_frame: useFF,
    force_regenerate: true,
    account_id: selectedRenderAccountId(),
  });
  if (res.ok) {
    showToast("Đã đưa cảnh vào hàng đợi Retry trên Google Flow!", "info");
    pollUserJob();
  }
}

async function generateScenes(sceneIds, mode) {
  if (!state.currentProject || !sceneIds.length) return;
  for (const id of sceneIds) {
    const card = document.getElementById(`scene-card-${id}`);
    if (card && card.classList.contains("dirty")) {
      await saveScene(id, { reload: false, toast: false });
    }
  }
  const useFF = document.getElementById("useFirstFrameToggle").checked;
  const res = await apiCall(`/api/projects/${state.currentProject.id}/generate`, "POST", {
    scene_ids: sceneIds,
    gen_mode: mode,
    use_first_frame: useFF,
    account_id: selectedRenderAccountId(),
  });
  if (res.ok) {
    showToast(`Đã bắn ${sceneIds.length} cảnh lên hàng đợi song song Google Flow!`, "info");
    pollUserJob();
  }
}

async function generateAllScenes(mode) {
  if (!state.currentProject || !state.currentProject.scenes.length) return;
  await generateScenes(state.currentProject.scenes.map((s) => s.id), mode);
}

async function assembleProjectMaster() {
  if (!state.currentProject) return;
  const spd = parseFloat(document.getElementById("speedMultiplierInput").value || "1.55");
  const resSel = document.getElementById("renderResolutionSelect");
  const resolution = resSel ? resSel.value : "720p";
  showToast(`Đang ghép & tăng tốc ${spd}x (${resolution})...`, "info", 2400);
  const res = await apiCall(`/api/projects/${state.currentProject.id}/assemble`, "POST", {
    speed_multiplier: spd,
    resolution,
  });
  if (res.ok) {
    showToast(`Đã ghép xong Video Master (${res.resolution || resolution})!`, "success");
    await loadSelectedProject();
  }
}

async function upscaleProjectMaster1080p() {
  if (!state.currentProject) return;
  const presetEl = document.getElementById("upscalePresetSelect");
  const preset = presetEl ? presetEl.value : "crisp";
  const res = await apiCall(`/api/projects/${state.currentProject.id}/upscale`, "POST", {
    preset,
    include_scenes: false,
  });
  if (res.ok) {
    showToast(`Đang nâng chất lượng Video Master từ 720p → 1080p Full HD (${preset})...`, "info", 3200);
    pollUserJob();
  }
}

async function upscaleSingleScene1080p(scId) {
  const presetEl = document.getElementById("upscalePresetSelect");
  const preset = presetEl ? presetEl.value : "crisp";
  showToast("Đang nâng chất lượng clip cảnh lên 1080p Full HD...", "info", 2200);
  const res = await apiCall(`/api/scenes/${scId}/upscale?preset=${encodeURIComponent(preset)}`, "POST", {});
  if (res.ok) {
    showToast(`Đã nâng clip lên ${res.to_resolution || "1080p"}!`, "success");
    await loadSelectedProject();
  }
}

async function generateElevenLabsVoice() {
  if (!state.currentProject) return;
  const res = await apiCall(`/api/projects/${state.currentProject.id}/elevenlabs-voice`, "POST", {});
  if (res.ok) {
    showToast("Đang tạo giọng đọc biểu cảm ElevenLabs v3 & khớp thời lượng...", "info");
    pollUserJob();
  }
}

async function uploadProjectAsset(input) {
  if (!input.files || !input.files[0] || !state.currentProject) return;
  const fd = new FormData();
  fd.append("file", input.files[0]);
  const res = await apiCall(`/api/projects/${state.currentProject.id}/upload-asset`, "POST", fd);
  input.value = "";
  if (res.ok) {
    showToast("Đã tải lên ảnh sản phẩm tham chiếu!", "success");
    await loadSelectedProject();
  }
}

/** Open the "new video" dialog for a campaign (the video is always created inside a campaign). */
function openNewVideoModal(campaign) {
  if (!campaign) {
    showToast("Hãy chọn hoặc tạo một chiến dịch trước.", "warning");
    return;
  }
  state.newVideoCampaignId = campaign.id;
  document.getElementById("npCampaignLabel").textContent = campaign.title;
  openModal("newProjectModal");
}

async function submitNewProject() {
  if (!state.newVideoCampaignId) return;
  const body = {
    campaign_id: state.newVideoCampaignId,
    title: document.getElementById("npTitle").value,
    video_genre: document.getElementById("npGenre").value,
    aspect_ratio: document.getElementById("npRatio").value,
    topic_or_product: document.getElementById("npTopic").value,
    scene_count: parseInt(document.getElementById("npSceneCount").value || "5", 10),
    target_duration: parseFloat(document.getElementById("npDuration").value || "20"),
    custom_script: document.getElementById("npCustomScript").value,
    viral_url: document.getElementById("npViralUrl").value,
  };
  closeModal("newProjectModal");
  const res = await apiCall("/api/projects", "POST", body);
  if (res.ok) {
    showToast("Đã tạo video mới!", "success");
    navigate(`#/video/${res.project_id}`);
  }
}

async function deleteCurrentProject() {
  if (!state.currentProject) return;
  if (!confirm(`Xóa video "${state.currentProject.title}"? Thao tác này không thể hoàn tác.`)) return;
  const campaign = state.currentProject.campaign;
  const res = await apiCall(`/api/projects/${state.currentProject.id}`, "DELETE");
  if (res.ok) {
    showToast("Đã xóa video.", "info");
    state.currentProject = null;
    state.currentCampaign = null;
    navigate(campaign ? `#/campaign/${campaign.id}` : "#/campaigns");
  }
}

/** Dialog to put a video into another (or a brand-new) campaign. */
async function openMoveVideoModal(video) {
  const res = await apiCall("/api/campaigns?scope=all");
  if (!res.ok) return;
  state.moveVideo = video;
  document.getElementById("mvVideoLabel").textContent = video.title;
  const sel = document.getElementById("mvCampaign");
  const others = (res.campaigns || []).filter((c) => c.id !== video.fromCampaignId);
  sel.innerHTML =
    others.map((c) => `<option value="${c.id}">${escHtml(c.title)} · ${c.video_count} video</option>`).join("") +
    `<option value="new">+ Tạo chiến dịch mới…</option>`;
  sel.value = others.length ? String(others[0].id) : "new";
  document.getElementById("mvNewTitle").value = video.title;
  onMoveTargetChange();
  openModal("moveVideoModal");
}

function onMoveTargetChange() {
  const isNew = document.getElementById("mvCampaign").value === "new";
  document.getElementById("mvNewWrap").hidden = !isNew;
}

async function submitMoveVideo() {
  const mv = state.moveVideo;
  if (!mv) return;
  let target = document.getElementById("mvCampaign").value;
  if (target === "new") {
    const title = document.getElementById("mvNewTitle").value.trim();
    if (!title) {
      showToast("Vui lòng nhập tên chiến dịch mới.", "warning");
      return;
    }
    const created = await apiCall("/api/campaigns", "POST", { title });
    if (!created.ok) return;
    target = String(created.campaign_id);
  }
  const res = await apiCall(`/api/projects/${mv.id}`, "PUT", { campaign_id: Number(target) });
  if (!res.ok) return;
  closeModal("moveVideoModal");
  state.moveVideo = null;
  state.currentCampaign = null;
  showToast("Đã chuyển video sang chiến dịch mới.", "success");
  const inGrid = document.getElementById("campaignsView").classList.contains("active");
  if (inGrid) await loadCampaigns();
  else if (document.getElementById("campaignDetailView").classList.contains("active")) navigate(`#/campaign/${target}`);
  else await openVideo(mv.id); // studio: reload this video so the breadcrumb shows its new campaign
}

/* ---------- "Nhờ AI dựng": a request to an agent, shown as a button + a status chip ---------- */

const EDIT_REQ_TEXT = { pending: "đã gửi, chờ Agent nhận", claimed: "Agent đang dựng", done: "xong", failed: "lỗi", cancelled: "đã hủy" };

function renderEditRequest(req, ready, clips, total) {
  state.editRequest = req || null;
  const btn = document.getElementById("askEditBtn");
  const label = document.getElementById("askEditLabel");
  const chip = document.getElementById("metaEditReqChip");
  const val = document.getElementById("metaEditReq");
  if (!btn || !label || !chip || !val) return;
  const status = req ? req.status : "";
  btn.classList.toggle("is-cancel", status === "pending");
  if (status === "pending") {
    btn.disabled = false;
    label.textContent = "Hủy yêu cầu dựng";
    btn.title = "Agent chưa nhận: bấm để hủy yêu cầu";
  } else if (status === "claimed") {
    btn.disabled = true;
    label.textContent = "Agent đang dựng...";
    btn.title = `${req.agent || "Agent"} đang lập kế hoạch và dựng video này`;
  } else {
    btn.disabled = !ready;
    label.textContent = "Nhờ AI dựng";
    btn.title = ready ? "Gửi yêu cầu để Agent lập kế hoạch dựng video này bằng short-video-kit" : `Cần đủ clip cho mọi cảnh (đang có ${clips}/${total})`;
  }
  if (req) {
    chip.hidden = false;
    let text = EDIT_REQ_TEXT[req.status] || req.status;
    if (req.status === "claimed" && req.agent) text = `${req.agent} đang dựng`;
    if ((req.status === "done" || req.status === "failed") && req.result_note) text += `: ${req.result_note}`;
    val.textContent = text.length > 90 ? `${text.slice(0, 87)}...` : text;
    chip.title = req.result_note || req.note || "";
    chip.classList.toggle("is-ok", req.status === "done");
    chip.classList.toggle("is-warn", req.status === "failed");
  } else {
    chip.hidden = true;
  }
  const open = status === "pending" || status === "claimed";
  if (open && !state.editReqTimer) state.editReqTimer = window.setInterval(pollEditRequest, 6000);
  if (!open && state.editReqTimer) {
    window.clearInterval(state.editReqTimer);
    state.editReqTimer = null;
  }
}

async function pollEditRequest() {
  const p = state.currentProject;
  if (!p || !getAuthToken()) return;
  const r = await apiCall(`/api/projects/${p.id}/edit-request`, "GET", null, { silentError: true });
  if (!r || !r.ok) return;
  const before = state.editRequest && state.editRequest.status;
  renderEditRequest(r.request, r.ready, r.clips, r.scenes);
  const after = r.request && r.request.status;
  if (before && after && before !== after) {
    if (after === "claimed") showToast(`${r.request.agent || "Agent"} đã nhận yêu cầu dựng video này.`, "info", 6000);
    else if (after === "done") showToast("Agent đã dựng xong video này. Xem ghi chú ở huy hiệu \"Dựng bằng AI\".", "success", 12000);
    else if (after === "failed") showToast(`Agent báo lỗi khi dựng: ${r.request.result_note || "không rõ lý do"}`, "error", 12000);
  }
}

async function askAgentEdit() {
  const req = state.editRequest;
  if (req && req.status === "pending") {
    const res = await apiCall(`/api/edit-requests/${req.id}/cancel`, "POST", {});
    if (res.ok) {
      showToast("Đã hủy yêu cầu dựng.", "info");
      await pollEditRequest();
    }
    return;
  }
  document.getElementById("askEditNote").value = "";
  openModal("askEditModal");
}

async function submitEditRequest() {
  if (!state.currentProject) return;
  const note = document.getElementById("askEditNote").value.trim();
  closeModal("askEditModal");
  const res = await apiCall(`/api/projects/${state.currentProject.id}/edit-request`, "POST", { note });
  if (res.ok) {
    showToast("Đã gửi yêu cầu. Agent sẽ nhận được và bắt đầu lên kế hoạch dựng.", "success", 7000);
    renderEditRequest(res.request, true, 0, 0);
    await pollEditRequest();
  }
}

/** Open the external editor (OpenCut) on this video: starts it when needed, then it loads the clips in scene order. */
async function openEditor(videoId) {
  const win = window.open("about:blank", "_blank"); // reserve the tab inside the click, before any await (popup blockers)
  const fail = (message) => {
    if (win) win.close();
    showToast(message, "error", 9000);
  };
  let st = await apiCall("/api/editor/status", "GET", null, { silentError: true });
  if (!st.ok) return fail("Không hỏi được trạng thái editor từ Web Studio.");
  if (!st.configured || !st.installed) return fail(st.hint || "Editor chưa được cài.");
  if (!st.running) {
    showToast(
      st.needs_build ? "Đang build editor (lần đầu hoặc sau khi cập nhật, khoảng 1 đến 3 phút)..." : "Đang khởi động editor (vài chục giây)...",
      "info",
      15000,
    );
    const started = await apiCall("/api/editor/start", "POST", {}, { silentError: true });
    if (!started.ok || !started.running) return fail(started.error || "Không khởi động được editor.");
    st = started;
  }
  const target = `${st.url}/studio-import#api=${encodeURIComponent(window.location.origin)}&project=${videoId}&token=${encodeURIComponent(getAuthToken())}`;
  if (win) win.location.href = target;
  else window.location.href = target; // popups blocked: open the editor in this tab instead
}

async function duplicateVideo(videoId) {
  const res = await apiCall(`/api/projects/${videoId}/duplicate`, "POST", {});
  if (res.ok) {
    showToast("Đã nhân bản video (giữ kịch bản, bỏ media).", "success");
    navigate(`#/video/${res.project_id}`);
  }
}

/* ---------- Campaign actions ---------- */

async function submitNewCampaign() {
  const title = document.getElementById("ncTitle").value.trim();
  const topic = document.getElementById("ncTopic").value.trim();
  if (!title && !topic) {
    showToast("Vui lòng nhập tên chiến dịch.", "warning");
    return;
  }
  const res = await apiCall("/api/campaigns", "POST", {
    title,
    topic_or_product: topic,
    notes: document.getElementById("ncNotes").value,
  });
  if (res.ok) {
    closeModal("newCampaignModal");
    ["ncTitle", "ncTopic", "ncNotes"].forEach((id) => (document.getElementById(id).value = ""));
    showToast("Đã tạo chiến dịch. Thêm video đầu tiên nhé!", "success");
    navigate(`#/campaign/${res.campaign_id}`);
  }
}

function openEditCampaignModal() {
  const c = state.currentCampaign;
  if (!c) return;
  document.getElementById("ecTitle").value = c.title;
  document.getElementById("ecTopic").value = c.topic_or_product || "";
  document.getElementById("ecNotes").value = c.notes || "";
  openModal("editCampaignModal");
}

async function submitEditCampaign() {
  const c = state.currentCampaign;
  if (!c) return;
  const res = await apiCall(`/api/campaigns/${c.id}`, "PUT", {
    title: document.getElementById("ecTitle").value,
    topic_or_product: document.getElementById("ecTopic").value,
    notes: document.getElementById("ecNotes").value,
  });
  if (res.ok) {
    closeModal("editCampaignModal");
    showToast("Đã lưu chiến dịch.", "success");
    await showCampaign(c.id);
  }
}

async function deleteCurrentCampaign() {
  const c = state.currentCampaign;
  if (!c) return;
  const n = c.video_count;
  if (!confirm(`Xóa chiến dịch "${c.title}" cùng ${n} video và toàn bộ cảnh bên trong? Thao tác này không thể hoàn tác.`)) return;
  const res = await apiCall(`/api/campaigns/${c.id}`, "DELETE");
  if (res.ok) {
    closeModal("editCampaignModal");
    state.currentCampaign = null;
    if (state.currentProject && state.currentProject.campaign && state.currentProject.campaign.id === c.id) state.currentProject = null;
    showToast("Đã xóa chiến dịch.", "info");
    navigate("#/campaigns");
  }
}

async function submitAddScene() {
  if (!state.currentProject) return;
  const maxDur = state.currentProject.max_scene_duration_sec || 6;
  const rawDur = parseFloat(document.getElementById("asDuration").value || "3");
  const clampedDur = Math.min(maxDur, Math.max(1.5, Number.isFinite(rawDur) ? rawDur : 3));
  const body = {
    phase_label: document.getElementById("asPhase").value,
    duration_sec: clampedDur,
    camera_move: document.getElementById("asCamera").value,
    description_vi: document.getElementById("asDesc").value,
    on_screen_text: document.getElementById("asOst").value,
    voiceover_vi: document.getElementById("asVo").value,
    image_prompt: document.getElementById("asImgPrompt").value,
    video_prompt: document.getElementById("asVidPrompt").value,
  };
  closeModal("addSceneModal");
  const res = await apiCall(`/api/projects/${state.currentProject.id}/scenes`, "POST", body);
  if (res.ok) {
    showToast("Đã thêm cảnh mới vào cuối Timeline.", "success");
    await loadSelectedProject();
  }
}

function openStyleBibleModal() {
  if (!state.currentProject) return;
  const b = state.currentProject.style_bible || {};
  document.getElementById("sbProduct").value = b.product_anchor || "";
  document.getElementById("sbEnv").value = b.environment_anchor || "";
  document.getElementById("sbChar").value = b.character_anchor || "";
  document.getElementById("sbCam").value = b.camera_style || "";
  openModal("styleBibleModal");
}

async function saveStyleBible() {
  if (!state.currentProject) return;
  const res = await apiCall(`/api/projects/${state.currentProject.id}`, "PUT", {
    style_bible: {
      product_anchor: document.getElementById("sbProduct").value,
      environment_anchor: document.getElementById("sbEnv").value,
      character_anchor: document.getElementById("sbChar").value,
      camera_style: document.getElementById("sbCam").value,
    },
  });
  if (res.ok) {
    closeModal("styleBibleModal");
    showToast("Đã lưu Hồ Sơ Đồng Nhất!", "success");
    await loadSelectedProject();
  }
}

/* ---------- Quick Playground ---------- */

async function loadQuickGallery() {
  const res = await apiCall("/api/quick", "GET", null, { silentError: true });
  if (res.ok) {
    reconcileQuickGallery(document.getElementById("quickGalleryGrid"), res.items || []);
  }
}

async function submitQuickCreation() {
  const input = document.getElementById("quickPromptInput");
  const prompt = input.value.trim();
  if (!prompt) {
    showToast("Vui lòng nhập Prompt trước khi tạo.", "warning");
    return;
  }
  const mediaType = document.getElementById("quickMediaType").value;
  const imgModelEl = document.getElementById("quickImageModel");
  const res = await apiCall("/api/quick", "POST", {
    media_type: mediaType,
    aspect_ratio: document.getElementById("quickAspectRatio").value,
    prompt,
    image_model: mediaType === "image" && imgModelEl ? imgModelEl.value : "",
  });
  if (res.ok) {
    input.value = "";
    showToast("Đã gửi lệnh tạo nhanh lên Google Flow!", "info");
    await loadQuickGallery();
  }
}

/* ---------- Flow Accounts Pool ---------- */

function syncRenderAccountDropdown() {
  const sel = document.getElementById("renderAccountSelect");
  if (!sel) return;
  const prev = sel.value;
  sel.innerHTML = `<option value="">Tự động phân tải (${state.flowAccounts.length || 1} TK Flow)</option>`;
  state.flowAccounts.forEach((a) => {
    const opt = document.createElement("option");
    opt.value = String(a.id);
    opt.textContent = `TK #${a.id}: ${a.label} (${a.cookie_count} cookies)`;
    sel.appendChild(opt);
  });
  if ([...sel.options].some((o) => o.value === prev)) sel.value = prev;
}

async function loadFlowAccounts() {
  const res = await apiCall("/api/flow-accounts", "GET", null, { silentError: true });
  state.flowAccounts = res.accounts || [];
  syncRenderAccountDropdown();

  const tb = document.getElementById("flowAccountsTableBody");
  tb.innerHTML = "";
  state.flowAccounts.forEach((a) => {
    const tr = document.createElement("tr");
    tr.dataset.accountId = String(a.id);
    tr.dataset.accountLabel = a.label;
    tr.dataset.accountUrl = a.project_url;
    tr.innerHTML = `
      <td>#${a.id}</td>
      <td><strong>${escHtml(a.label)}</strong></td>
      <td>${escHtml(a.owner_name)}</td>
      <td class="mono hint">${escHtml((a.project_url || "").slice(0, 54))}</td>
      <td><span class="pill-flow ${a.cookie_count > 0 ? "" : "warn"}">${a.cookie_count} cookies</span></td>
      <td>${a.is_shared ? "Cả team" : "Cá nhân"} · ${a.headless ? "Chạy ngầm" : "Hiện Chrome"}</td>
      <td><div class="cell-actions">
        <button type="button" class="btn-primary btn-sm" data-action="login-flow-acc">${icon("globe", "ic-sm")}Login Chrome</button>
        <button type="button" class="btn-secondary btn-sm" data-action="rotate-flow-acc">${icon("refresh", "ic-sm")}Xoay cookie</button>
        <button type="button" class="btn-ghost btn-sm" data-action="edit-flow-acc">${icon("pencil", "ic-sm")}Sửa</button>
      </div></td>
    `;
    tb.appendChild(tr);
  });
  await loadCookieRotationStatus();
}

/** The header badge shows whether the Google Flow session is really alive (the keep-alive logs the account out of the
 *  "28 cookies" count otherwise): red and clickable when a keep-alive found it logged out, with a one-time toast. */
async function pollFlowSession() {
  const fb = document.getElementById("flowAccountBadge");
  if (!fb || !getAuthToken()) return;
  const r = await apiCall("/api/flow-accounts/rotation-status", "GET", null, { silentError: true });
  if (!r || !r.ok || !r.rotation) return;
  const rot = r.rotation;
  if (rot.needs_login) {
    fb.className = "pill-flow warn is-dead";
    fb.textContent = "Phiên Flow đã hết · bấm để đăng nhập lại";
    fb.title = rot.last_message || "Google Flow đã đăng xuất tài khoản này";
    fb.dataset.dead = "1";
    if (!state.flowDeadNotified) {
      state.flowDeadNotified = true;
      showToast("Phiên Google Flow đã hết hạn: bấm vào huy hiệu đỏ ở đầu trang để đăng nhập lại (tạo ảnh và video đang bị chặn).", "error", 20000);
    }
  } else if (fb.dataset.dead === "1" && state.flowBadgeBase) {
    fb.className = state.flowBadgeBase.className;
    fb.textContent = state.flowBadgeBase.text;
    fb.title = "";
    fb.dataset.dead = "";
    state.flowDeadNotified = false;
    showToast("Phiên Google Flow đã sống lại.", "success", 4000);
  }
}

async function loadCookieRotationStatus() {
  const banner = document.getElementById("cookieRotationBanner");
  if (!banner) return;
  const r = await apiCall("/api/flow-accounts/rotation-status", "GET", null, { silentError: true });
  if (r && r.ok && r.rotation) {
    const rot = r.rotation;
    const badge = rot.last_status === "alive"
      ? "Đang sống & tự xoay vòng"
      : rot.last_status === "expired"
        ? "Cần đăng nhập lại 1 lần"
        : "Đang chờ chu kỳ";
    banner.innerHTML =
      `${icon("shield", "ic-lg")}<span><strong>Hồ sơ Chrome cố định · keep-alive ${Math.round((rot.interval_sec || 900) / 60)} phút/lần:</strong> ` +
      `${badge}${rot.last_message ? " · " + escHtml(rot.last_message) : ""}</span>`;
  }
}

async function triggerRotateFlowCookieNow(accountId = null) {
  const banner = document.getElementById("cookieRotationBanner");
  if (banner) banner.innerHTML = `${icon("refresh", "ic-lg")}<span>Đang mở hồ sơ Chrome cố định để xoay vòng <code>__Secure-1PSIDTS</code> và làm mới cookie...</span>`;
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const r = await apiCall(`/api/flow-accounts/rotate-now${qs}`, "POST", {});
  if (r.ok) {
    showToast("Đã xoay vòng & làm mới Cookie Google Flow!", "success");
  }
  await loadFlowAccounts();
}

async function triggerInteractiveFlowLogin(accountId = null) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const r = await apiCall(`/api/flow-accounts/interactive-login${qs}`, "POST", {});
  if (r.ok) {
    showToast("Đang mở cửa sổ Chrome Hồ Sơ Cố Định — hãy đăng nhập Google Flow!", "info");
    const studioBtn = document.querySelector('.nav-tab[data-view="studioView"]');
    if (studioBtn) switchView("studioView", studioBtn);
  }
}

function openFlowAccountModal() {
  // "Add" creates a NEW account with an empty id (never overwrites account #1).
  document.getElementById("faId").value = "";
  document.getElementById("faLabel").value = "";
  document.getElementById("faUrl").value = "https://flow.google.com";
  document.getElementById("faCookies").value = "";
  openModal("flowAccountModal");
}

function editFlowAccount(id, label, url) {
  document.getElementById("faId").value = String(id);
  document.getElementById("faLabel").value = label || "";
  document.getElementById("faUrl").value = url || "https://flow.google.com";
  document.getElementById("faCookies").value = "";
  openModal("flowAccountModal");
}

async function submitFlowAccount() {
  const idVal = document.getElementById("faId").value;
  const res = await apiCall("/api/flow-accounts", "POST", {
    id: idVal ? parseInt(idVal, 10) : null,
    label: document.getElementById("faLabel").value,
    project_url: document.getElementById("faUrl").value,
    cookies_raw: document.getElementById("faCookies").value,
    is_shared: document.getElementById("faShared").value === "true",
    headless: document.getElementById("faHeadless").value === "true",
  });
  if (res.ok) {
    closeModal("flowAccountModal");
    showToast("Đã lưu tài khoản Google Flow!", "success");
    await bootstrapApp();
  }
}

async function triggerCleanupFlowCloud() {
  if (!confirm("Thao tác này sao lưu rồi XOÁ TOÀN BỘ ảnh, video, tệp tải lên và thùng rác trên Google Flow. KHÔNG THỂ HOÀN TÁC. Tiếp tục?")) return;
  const res = await apiCall("/api/flow-accounts/cleanup-cloud", "POST", {});
  if (res.ok) {
    showToast("Đang sao lưu & dọn dẹp dữ liệu trên Google Flow Cloud...", "warning");
    const studioBtn = document.querySelector('.nav-tab[data-view="studioView"]');
    if (studioBtn) switchView("studioView", studioBtn);
  }
}

/* ---------- Users Management ---------- */

async function loadUsersList() {
  const res = await apiCall("/api/users", "GET", null, { silentError: true });
  const tb = document.getElementById("usersTableBody");
  tb.innerHTML = "";
  const isAdmin = state.currentUser && state.currentUser.role === "admin";

  (res.users || []).forEach((u) => {
    const canDelete = isAdmin && u.id !== 1;
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>#${u.id}</td>
      <td><code>${escHtml(u.username)}</code></td>
      <td><strong>${escHtml(u.display_name)}</strong></td>
      <td><span class="role-chip ${u.role === "admin" ? "admin" : ""}">${escHtml((u.role || "").toUpperCase())}</span></td>
      <td>${u.project_count} dự án</td>
      <td>${canDelete ? `<button type="button" class="btn-danger btn-sm" data-action="delete-user" data-user-id="${escAttr(u.id)}" data-username="${escAttr(u.username)}">${icon("trash", "ic-sm")}Xóa</button>` : ""}</td>
    `;
    tb.appendChild(tr);
  });
}

async function submitAddUser() {
  const res = await apiCall("/api/users", "POST", {
    username: document.getElementById("nuUsername").value,
    display_name: document.getElementById("nuDisplayName").value,
    password: document.getElementById("nuPassword").value,
    role: document.getElementById("nuRole").value,
  });
  if (res.ok) {
    document.getElementById("nuUsername").value = "";
    document.getElementById("nuDisplayName").value = "";
    document.getElementById("nuPassword").value = "";
    closeModal("addUserModal");
    showToast("Đã tạo tài khoản thành viên mới!", "success");
    await loadUsersList();
  }
}

/* ---------- Live Parallel Polling ---------- */

async function pollProjectMedia() {
  if (!getAuthToken() || document.hidden || state.mediaPolling || !state.currentProject) return;
  if (!document.getElementById("studioView").classList.contains("active")) return;
  const pid = state.currentProject.id;
  state.mediaPolling = true;
  try {
    const res = await apiCall(`/api/projects/${pid}/media-state`, "GET", null, { silentError: true });
    if (!res || !res.ok || !state.currentProject || state.currentProject.id !== pid) return;
    if (state.mediaSigFor !== pid) {
      state.mediaSigFor = pid; // first look at this video: remember, do not reload
      state.mediaSig = res.sig;
    } else if (res.sig !== state.mediaSig) {
      state.mediaSig = res.sig;
      await loadSelectedProject();
    }
  } finally {
    state.mediaPolling = false;
  }
}

async function pollUserJob() {
  if (!getAuthToken()) return;
  const st = await apiCall("/api/job-status", "GET", null, { silentError: true });
  if (!st || st.unauthorized || st.networkError) return;

  const status = st.status || "idle";
  const badge = document.getElementById("jobBadge");
  badge.textContent = status.toUpperCase();
  badge.className = `job-badge ${status}`;

  const completed = Number(st.completed_steps || 0);
  const total = Number(st.total_steps || 0);
  const pct = total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0;
  document.getElementById("jobProgress").style.width = `${status === "running" ? Math.max(10, pct) : pct}%`;

  const cbox = document.getElementById("consoleLogs");
  if (Array.isArray(st.logs) && st.logs.length > 0) {
    const sig = `${st.logs.length}:${st.logs[st.logs.length - 1]}`;
    if (cbox.dataset.sig !== sig) {
      cbox.dataset.sig = sig;
      cbox.innerHTML = st.logs.map((l) => `<div>${escHtml(l)}</div>`).join("");
      cbox.scrollTop = cbox.scrollHeight;
    }
  }

  state.renderingOrders = parseRenderingSceneOrders(st);

  // Incremental reactive refresh: as EACH scene in a 5-scene wave completes, patch just that card immediately!
  const mediaSeq = Number(st.media_seq || 0);
  const assetSaved = mediaSeq > state.lastMediaSeq;
  state.lastMediaSeq = mediaSeq;
  const stepAdvanced = (status === "running" && completed > state.lastCompletedSteps) || assetSaved;
  const justFinished = state.lastJobStatus === "running" && status !== "running";

  state.lastJobStatus = status;
  state.lastCompletedSteps = completed;

  if (stepAdvanced || justFinished) {
    await loadSelectedProject();
    if (justFinished) {
      await refreshOverview(true);
      await loadQuickGallery();
      showToast(
        status === "error" ? "Tiến trình kết thúc có cảnh báo/lỗi. Xem nhật ký Flow." : "Hoàn tất tiến trình tạo Media!",
        status === "error" ? "warning" : "success",
      );
    }
  } else if (state.currentProject) {
    reconcileScenesGrid(
      document.getElementById("scenesContainer"),
      state.currentProject,
      state.renderingOrders,
      state.sceneFilter,
    );
  }

  // Campaign grid / campaign page: live progress of every video (several can run at once on different accounts)
  await refreshOverview();
  await refreshResearchPanels();
}

/* ---------- Event Wiring (Clean Delegation, Zero Inline Globals) ---------- */

function bindEvents() {
  // Navbar tabs
  document.querySelectorAll(".nav-tab[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      if (view === "campaignsView") navigate("#/campaigns");
      else if (view === "studioView") navigate(state.currentProject ? `#/video/${state.currentProject.id}` : "#/campaigns");
      else switchView(view, btn);
    });
  });
  window.addEventListener("hashchange", handleRoute);

  // Modal close buttons & backdrop click
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
  });
  document.querySelectorAll(".modal-backdrop").forEach((bd) => {
    bd.addEventListener("click", (ev) => {
      if (ev.target === bd && bd.id !== "loginModal") closeModal(bd.id);
    });
  });

  // Top-level action buttons
  const actions = {
    openLoginModal: () => openModal("loginModal"),
    openChangePasswordModal: () => openModal("changePasswordModal"),
    logoutSession,
    openNewCampaignModal: () => openModal("newCampaignModal"),
    submitNewCampaign,
    openEditCampaignModal,
    submitEditCampaign,
    deleteCurrentCampaign,
    openNewVideoFromCampaign: () => openNewVideoModal(state.currentCampaign),
    openNewVideoFromStudio: () => openNewVideoModal(state.currentProject && state.currentProject.campaign),
    openMoveVideoFromStudio: () =>
      state.currentProject &&
      openMoveVideoModal({
        id: state.currentProject.id,
        title: state.currentProject.title,
        fromCampaignId: state.currentProject.campaign ? state.currentProject.campaign.id : null,
      }),
    submitMoveVideo,
    duplicateCurrentVideo: () => state.currentProject && duplicateVideo(state.currentProject.id),
    openEditorFromStudio: () => state.currentProject && openEditor(state.currentProject.id),
    askAgentEdit,
    submitEditRequest,
    deleteCurrentProject,
    openAddSceneModal: () => openModal("addSceneModal"),
    openStyleBibleModal,
    genAllImages: () => generateAllScenes("image"),
    genAllVideos: () => generateAllScenes("video"),
    genAllBoth: () => generateAllScenes("both"),
    assembleMaster: assembleProjectMaster,
    upscaleMaster1080p: upscaleProjectMaster1080p,
    genVoice: generateElevenLabsVoice,
    submitNewProject,
    submitAddScene,
    saveStyleBible,
    submitLogin,
    submitChangePassword,
    submitQuickCreation,
    interactiveFlowLogin: () => triggerInteractiveFlowLogin(null),
    rotateFlowCookieNow: () => triggerRotateFlowCookieNow(null),
    cleanupFlowCloud: triggerCleanupFlowCloud,
    openFlowAccountModal,
    submitFlowAccount,
    openAddUserModal: () => openModal("addUserModal"),
    submitAddUser,
  };

  document.addEventListener("click", async (ev) => {
    const trigger = ev.target.closest("[data-ui]");
    if (trigger && actions[trigger.dataset.ui]) {
      actions[trigger.dataset.ui](ev);
      return;
    }

    // Campaign overview: filter pills, campaign cards, video rows
    const campFilter = ev.target.closest(".filter-pill[data-camp-filter]");
    if (campFilter) {
      campFilter.parentElement.querySelectorAll(".filter-pill").forEach((b) => b.classList.remove("active"));
      campFilter.classList.add("active");
      state.campaignFilter = campFilter.dataset.campFilter;
      renderCampaigns();
      return;
    }
    const researchBtn = ev.target.closest('[data-action="toggle-research"]');
    if (researchBtn) {
      const item = researchBtn.closest("[data-video-item]");
      if (item) await toggleVideoResearch(Number(item.dataset.videoItem));
      return;
    }
    const studioTab = ev.target.closest("[data-studio-tab]");
    if (studioTab) {
      setStudioTab(studioTab.dataset.studioTab);
      return;
    }
    const moveBtn = ev.target.closest('[data-action="move-video"]');
    if (moveBtn) {
      const row = moveBtn.closest(".video-row");
      await openMoveVideoModal({
        id: Number(moveBtn.dataset.videoId || (row && row.dataset.videoId)),
        title: moveBtn.dataset.videoTitle || "",
        fromCampaignId: Number(moveBtn.dataset.campaignIdFrom || (state.currentCampaign && state.currentCampaign.id) || 0) || null,
      });
      return;
    }
    const campCard = ev.target.closest(".campaign-card[data-campaign-id]");
    if (campCard) {
      navigate(`#/campaign/${campCard.dataset.campaignId}`);
      return;
    }
    const videoRow = ev.target.closest(".video-row[data-video-id]");
    if (videoRow) {
      if (ev.target.closest("a")) return; // "Xem" link opens the final video in a new tab
      const vid = Number(videoRow.dataset.videoId);
      if (ev.target.closest('[data-action="duplicate-video"]')) await duplicateVideo(vid);
      else if (ev.target.closest('[data-action="open-editor"]')) await openEditor(vid);
      else navigate(`#/video/${vid}`);
      return;
    }

    // Scene filter pills
    const filterBtn = ev.target.closest(".filter-pill[data-filter]");
    if (filterBtn) {
      filterBtn.parentElement.querySelectorAll(".filter-pill").forEach((b) => b.classList.remove("active"));
      filterBtn.classList.add("active");
      state.sceneFilter = filterBtn.dataset.filter;
      if (state.currentProject) renderCurrentProject();
      return;
    }

    // Delegated actions inside Scene Cards
    const scAction = ev.target.closest(".scene-card [data-action]");
    if (scAction) {
      const card = scAction.closest(".scene-card");
      const scId = Number(card.dataset.sceneId);
      const act = scAction.dataset.action;
      if (act === "save-scene") await saveScene(scId);
      else if (act === "retry-video") await retrySingleScene(scId);
      else if (act === "upscale-scene") await upscaleSingleScene1080p(scId);
      else if (act === "gen-image") await generateScenes([scId], "image");
      else if (act === "gen-both") await generateScenes([scId], "both");
      else if (act === "remove-ref") {
        const refInput = document.getElementById(`sc_ref_${scId}`);
        const target = scAction.dataset.ref || "";
        if (refInput && target) {
          const parts = refInput.value.split("|").map((x) => x.trim()).filter((x) => x && x !== target);
          refInput.value = parts.join("|");
          await saveScene(scId);
        }
      } else if (act === "move-up") {
        await apiCall(`/api/scenes/${scId}/move`, "POST", { direction: "up" });
        await loadSelectedProject();
      } else if (act === "move-down") {
        await apiCall(`/api/scenes/${scId}/move`, "POST", { direction: "down" });
        await loadSelectedProject();
      } else if (act === "duplicate") {
        await apiCall(`/api/scenes/${scId}/duplicate`, "POST");
        await loadSelectedProject();
      } else if (act === "delete") {
        if (!confirm("Xóa phân cảnh này khỏi dự án?")) return;
        await apiCall(`/api/scenes/${scId}`, "DELETE");
        await loadSelectedProject();
      }
      return;
    }

    // Delegated actions inside Flow Accounts table
    const accBtn = ev.target.closest("#flowAccountsTableBody [data-action]");
    if (accBtn) {
      const tr = accBtn.closest("tr");
      const accId = Number(tr.dataset.accountId);
      if (accBtn.dataset.action === "login-flow-acc") await triggerInteractiveFlowLogin(accId);
      else if (accBtn.dataset.action === "rotate-flow-acc") await triggerRotateFlowCookieNow(accId);
      else if (accBtn.dataset.action === "edit-flow-acc") {
        editFlowAccount(accId, tr.dataset.accountLabel, tr.dataset.accountUrl);
      }
      return;
    }

    // Delegated delete user button
    const delUserBtn = ev.target.closest('[data-action="delete-user"]');
    if (delUserBtn) {
      const uid = Number(delUserBtn.dataset.userId);
      const uname = delUserBtn.dataset.username;
      if (!confirm(`Xóa tài khoản thành viên "${uname}"?`)) return;
      const res = await apiCall(`/api/users/${uid}`, "DELETE");
      if (res.ok) {
        showToast(`Đã xóa tài khoản ${uname}.`, "info");
        await loadUsersList();
      }
    }
  });

  // Select & File input change handlers
  document.getElementById("mvCampaign").addEventListener("change", onMoveTargetChange);
  document.getElementById("videoSwitch").addEventListener("change", (ev) => navigate(`#/video/${ev.target.value}`));
  document.getElementById("campaignScopeSelect").addEventListener("change", (ev) => {
    state.campaignScope = ev.target.value;
    loadCampaigns();
  });
  document.getElementById("campaignSearch").addEventListener("input", (ev) => {
    state.campaignSearch = ev.target.value;
    renderCampaigns();
  });
  // Keyboard: Enter / Space on a focused campaign card or video row opens it
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    const el = ev.target.closest && ev.target.closest(".campaign-card, .video-row");
    if (!el || ev.target !== el) return;
    ev.preventDefault();
    el.click();
  });
  document.getElementById("npGenre").addEventListener("change", onGenreChange);
  document.getElementById("assetUploadInput").addEventListener("change", (ev) => uploadProjectAsset(ev.target));
  document.getElementById("scenesContainer").addEventListener("change", async (ev) => {
    if (ev.target.matches('[data-action="add-ref"]')) {
      const card = ev.target.closest(".scene-card");
      const chosen = (ev.target.value || "").trim();
      ev.target.value = "";
      if (!card || !chosen) return;
      const scId = Number(card.dataset.sceneId);
      const refInput = document.getElementById(`sc_ref_${scId}`);
      if (!refInput) return;
      const maxRefs = (state.currentProject && state.currentProject.max_ref_images) || 5;
      const parts = refInput.value.split("|").map((x) => x.trim()).filter(Boolean);
      if (!parts.includes(chosen)) {
        if (parts.length >= maxRefs) {
          showToast(`Tối đa ${maxRefs} ảnh tham chiếu mỗi cảnh.`, "warning");
          return;
        }
        parts.push(chosen);
        refInput.value = parts.join("|");
        await saveScene(scId);
      }
    }
  });

  const qMedia = document.getElementById("quickMediaType");
  const qImgWrap = document.getElementById("quickImageModelWrap");
  if (qMedia && qImgWrap) {
    const syncQuickImg = () => {
      qImgWrap.hidden = qMedia.value !== "image";
    };
    qMedia.addEventListener("change", syncQuickImg);
    syncQuickImg();
  }

  // Enter key on Login & Quick Prompt
  document.getElementById("loginPassword").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") submitLogin(ev);
  });
  document.getElementById("quickPromptInput").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") submitQuickCreation();
  });
}

window.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  bootstrapApp();
});
