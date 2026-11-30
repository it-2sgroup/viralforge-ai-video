/**
 * FLOW STUDIO — Campaign views (pure renderers, no network, no global state).
 * Hierarchy: Campaign  ->  Video (final)  ->  Pipeline (the Bàn dựng screen).
 * Each renderer only writes to the DOM when its output changed, so the 2-4 s live refresh never flickers or resets
 * hover / scroll / focus.
 */

import { escAttr, escHtml, fmtClock, fmtDuration, fmtFull, icon } from "./api.js?v=20261130";

const STATUS = {
  running: ["Đang chạy", "running"],
  research: ["Đang nghiên cứu", "progress"],
  progress: ["Đang làm", "progress"],
  done: ["Hoàn tất", "done"],
  draft: ["Nháp", "draft"],
  empty: ["Chưa có video", "draft"],
};

const STEP_ICON = { research: "search", script: "file-text", images: "image", videos: "video", voice: "mic", merge: "layers" };

export function statusPill(status) {
  const [label, cls] = STATUS[status] || STATUS.draft;
  return `<span class="st-pill ${cls}">${escHtml(label)}</span>`;
}

export function timeAgo(ts) {
  const sec = Math.max(0, Math.round(Date.now() / 1000 - Number(ts || 0)));
  if (!ts || sec < 45) return "vừa xong";
  if (sec < 3600) return `${Math.round(sec / 60)} phút trước`;
  if (sec < 86400) return `${Math.round(sec / 3600)} giờ trước`;
  return `${Math.round(sec / 86400)} ngày trước`;
}

function setHtml(el, html) {
  if (!el) return;
  if (el.dataset.sig === html) return;
  el.dataset.sig = html;
  el.innerHTML = html;
}

function bgStyle(url) {
  return url ? ` style="background-image:url('${escAttr(url)}')"` : "";
}

/* ---------- Campaign overview ---------- */

export function filterCampaigns(list, filter, query) {
  const q = String(query || "").trim().toLowerCase();
  return list.filter((c) => {
    if (filter === "running" && !(c.videos_running > 0)) return false;
    if (filter === "progress" && !(c.status === "progress" || c.status === "running")) return false;
    if (filter === "done" && c.status !== "done") return false;
    if (!q) return true;
    return [c.title, c.topic_or_product, c.author_name].some((s) => String(s || "").toLowerCase().includes(q));
  });
}

function campaignCardHtml(c) {
  const thumbs = [0, 1, 2]
    .map((i) => {
      const url = (c.thumb_urls || [])[i];
      return `<div class="camp-thumb${url ? "" : " is-empty"}"${bgStyle(url)}>${url ? "" : icon("film")}</div>`;
    })
    .join("");
  const running = c.videos_running > 0;
  return `
    <article class="campaign-card${running ? " is-running" : ""}" role="button" tabindex="0" data-campaign-id="${c.id}" aria-label="Mở chiến dịch ${escAttr(c.title)}">
      <div class="camp-thumbs">${thumbs}</div>
      <div class="camp-top">
        <h3 class="camp-title" title="${escAttr(c.title)}">${escHtml(c.title)}</h3>
        ${statusPill(c.status)}
      </div>
      <div class="camp-topic">${escHtml(c.topic_or_product || "Chưa ghi sản phẩm")}</div>
      <div class="camp-stats">
        <span><strong>${c.video_count}</strong> video</span>
        <span><strong>${c.videos_done}</strong> hoàn tất</span>
        ${running ? `<span class="is-live"><strong>${c.videos_running}</strong> đang chạy</span>` : ""}
        ${c.videos_researching ? `<span><strong>${c.videos_researching}</strong> đang nghiên cứu</span>` : ""}
        <span><strong>${c.scene_total}</strong> cảnh</span>
      </div>
      <div class="mini-bar" title="${c.progress_pct}%"><span style="width:${c.progress_pct}%"></span></div>
      <div class="camp-foot">
        <span>${escHtml(c.author_name || "")} · ${timeAgo(c.last_activity)}</span>
        ${
          c.video_count === 1 && (c.video_ids || []).length
            ? `<button type="button" class="btn-ghost btn-sm" data-action="move-video" data-video-id="${c.video_ids[0]}" data-video-title="${escAttr(c.title)}" data-campaign-id-from="${c.id}" title="Đưa video này vào chiến dịch khác">${icon("swap")}Chuyển</button>`
            : ""
        }
      </div>
    </article>`;
}

export function renderCampaignGrid(container, campaigns, { filter = "all", query = "" } = {}) {
  const shown = filterCampaigns(campaigns, filter, query);
  let html;
  if (!campaigns.length) {
    html = `<div class="empty-state wide">${icon("folder")}
      <p>Chưa có chiến dịch nào. Mỗi chiến dịch gom các video final của cùng một sản phẩm hoặc đợt quảng cáo.</p>
      <button type="button" class="btn-primary" data-ui="openNewCampaignModal">${icon("plus")}Tạo chiến dịch đầu tiên</button></div>`;
  } else if (!shown.length) {
    html = `<div class="empty-state wide">${icon("search")}<p>Không có chiến dịch nào khớp bộ lọc.</p></div>`;
  } else {
    html = shown.map(campaignCardHtml).join("");
  }
  setHtml(container, html);
}

/* ---------- One campaign: its videos and their pipelines ---------- */

function stageCount(s) {
  if (s.state === "skipped") return "—";
  if (s.state === "error") return "Lỗi";
  if (s.state === "stale") return "Dừng";
  if (["research", "script", "images", "videos"].includes(s.key)) return s.total ? `${s.done}/${s.total}` : "—";
  if (s.draft) return "Bản tạm";
  return s.state === "done" ? "Xong" : s.state === "running" ? "Đang chạy" : "Chờ";
}

/** Time shown under a step icon: when it finished, or when its newest output landed while it is still unfinished. */
export function stageTime(s) {
  if (s.state === "skipped") return { text: "", tip: "" };
  if (s.finished_at) return { text: fmtClock(s.finished_at), tip: `Xong lúc ${fmtFull(s.finished_at)}${s.span_sec ? ` · mất ${fmtDuration(s.span_sec)}` : ""}` };
  if (s.last_at) return { text: fmtClock(s.last_at), tip: `Kết quả mới nhất lúc ${fmtFull(s.last_at)}${s.state === "running" ? " (đang chạy)" : " (chưa xong)"}`, live: true };
  return { text: "", tip: "" };
}

function pipelineHtml(stages) {
  return `<div class="pipe" role="list">${stages
    .map((s) => {
      const count = stageCount(s);
      const t = stageTime(s);
      return `<div class="pipe-step is-${s.state}" role="listitem" title="${escAttr(s.label)}: ${escAttr(count)}${t.tip ? ` · ${escAttr(t.tip)}` : ""}">
        <span class="pipe-dot">${icon(STEP_ICON[s.key] || "layers")}</span>
        <span class="pipe-label">${escHtml(s.label)}</span>
        <span class="pipe-count">${escHtml(count)}</span>
        <span class="pipe-time${t.live ? " is-live" : ""}">${t.text ? escHtml(t.text) : "&nbsp;"}</span>
      </div>`;
    })
    .join("")}</div>`;
}

/** One line under the video title: when it was created, when it finished and how long the whole thing took. */
function timingLine(v) {
  const t = v.timing || {};
  const parts = [];
  if (t.created_at) parts.push(`Tạo lúc <strong>${escHtml(fmtClock(t.created_at))}</strong>`);
  if (t.finished_at) {
    parts.push(`Xong lúc <strong>${escHtml(fmtClock(t.finished_at))}</strong>`);
    const from = t.first_at || t.created_at;
    if (from && t.finished_at > from) parts.push(`mất <strong>${escHtml(fmtDuration(t.finished_at - from))}</strong>`);
  } else if (t.last_at) {
    parts.push(`hoạt động gần nhất <strong>${escHtml(fmtClock(t.last_at))}</strong>`);
  }
  return parts.length ? `<div class="v-times" title="${escAttr(t.created_at ? `Tạo ${fmtFull(t.created_at)}` : "")}">${icon("clock")}${parts.join(" · ")}</div>` : "";
}

function videoRowHtml(v, open) {
  const merged = v.merged_video_url
    ? `<a class="btn-secondary btn-sm" href="${escAttr(v.merged_video_url)}" target="_blank" rel="noopener" title="Xem video final">${icon("play")}Xem</a>`
    : "";
  const rs = v.research || {};
  const where = rs.tracked && rs.phase !== "ready" && rs.current ? `<div class="v-where">${icon("search")}Đang ở: ${escHtml(rs.current.label)}${rs.current.note ? ` — ${escHtml(rs.current.note)}` : ""}</div>` : "";
  return `
    <div class="video-item${open ? " is-open" : ""}" data-video-item="${v.id}">
    <article class="video-row is-${v.status}" role="button" tabindex="0" data-video-id="${v.id}" aria-label="Mở pipeline ${escAttr(v.title)}">
      <div class="video-thumb${v.thumb_url ? "" : " is-empty"}"${bgStyle(v.thumb_url)}>${v.thumb_url ? "" : icon("video")}</div>
      <div class="v-main">
        <div class="v-title-row">
          <h3 class="v-title" title="${escAttr(v.title)}">${escHtml(v.title)}</h3>
          ${statusPill(v.status)}
        </div>
        <div class="v-meta">${v.scene_total} cảnh · ${v.target_duration}s · ${escHtml(v.aspect_ratio)}${v.author_name ? ` · ${escHtml(v.author_name)}` : ""}</div>
        ${where}
        ${timingLine(v)}
        <div class="v-progress"><div class="mini-bar"><span style="width:${v.progress_pct}%"></span></div><span class="v-pct">${v.progress_pct}%</span></div>
      </div>
      ${pipelineHtml(v.stages)}
      <div class="v-actions">
        ${merged}
        <button type="button" class="btn-secondary btn-sm" data-action="toggle-research" aria-expanded="${open ? "true" : "false"}" title="Xem nội dung nghiên cứu, brief, kịch bản và prompt của video này">${icon("file-text")}Nghiên cứu${icon("chevron-down", "chev")}</button>
        ${v.status === "done" ? `<button type="button" class="btn-secondary btn-sm" data-action="open-editor" title="Mở video trong editor để cắt, ghép, thêm chữ và xuất">${icon("pencil")}Mở editor</button>` : ""}
        <button type="button" class="btn-ghost icon-btn btn-sm" data-action="move-video" data-video-title="${escAttr(v.title)}" title="Chuyển sang chiến dịch khác" aria-label="Chuyển sang chiến dịch khác">${icon("swap")}</button>
        <button type="button" class="btn-ghost icon-btn btn-sm" data-action="duplicate-video" title="Nhân bản video (giữ kịch bản, bỏ media)" aria-label="Nhân bản video">${icon("copy")}</button>
        <button type="button" class="btn-primary btn-sm" data-action="open-video">Mở pipeline${icon("chevron-right")}</button>
      </div>
    </article>
    <div class="video-research" data-video-research="${v.id}"${open ? "" : " hidden"}></div>
    </div>`;
}

/** Each campaign renders in its own Google Flow project; show the link, or say it is created on the first render. */
function flowProjectChip(campaign) {
  const fps = campaign.flow_projects || [];
  if (!fps.length) {
    return `<span class="meta-chip" title="Mỗi chiến dịch có một dự án Google Flow riêng để ảnh của các sản phẩm không lẫn nhau. Dự án được tạo tự động khi chạy lần đầu.">Dự án Flow <strong>tự tạo khi chạy</strong></span>`;
  }
  const links = fps
    .map((p) => `<a href="${escAttr(p.project_url)}" target="_blank" rel="noopener" title="${escAttr(p.project_title || p.project_url)}">${escHtml(fps.length > 1 ? p.account_label || `TK #${p.account_id}` : "Mở")}</a>`)
    .join(" · ");
  return `<span class="meta-chip is-ok" title="Dự án Google Flow riêng của chiến dịch này">Dự án Flow riêng <strong>${links}</strong></span>`;
}

export function renderCampaignDetail(campaign, els, openIds = new Set()) {
  els.crumb.textContent = campaign.title;
  els.title.textContent = campaign.title;
  const parts = [campaign.topic_or_product, campaign.notes].filter(Boolean);
  els.sub.textContent = parts.length ? parts.join(" · ") : `Tạo bởi ${campaign.author_name || "—"}`;

  const chips = [
    `<span class="meta-chip">Video <strong>${campaign.video_count}</strong></span>`,
    `<span class="meta-chip">Hoàn tất <strong>${campaign.videos_done}/${campaign.video_count}</strong></span>`,
    campaign.videos_running ? `<span class="meta-chip is-progress">Đang chạy <strong>${campaign.videos_running}</strong></span>` : "",
    campaign.videos.some((v) => v.status === "research") ? `<span class="meta-chip">Đang nghiên cứu <strong>${campaign.videos.filter((v) => v.status === "research").length}</strong></span>` : "",
    `<span class="meta-chip">Tiến độ chung <strong>${campaign.progress_pct}%</strong></span>`,
    flowProjectChip(campaign),
    `<span class="meta-chip">Người tạo <strong>${escHtml(campaign.author_name || "—")}</strong></span>`,
  ].join("");
  setHtml(els.stats, chips);

  const html = campaign.videos.length
    ? campaign.videos.map((v) => videoRowHtml(v, openIds.has(v.id))).join("")
    : `<div class="empty-state wide">${icon("video")}
        <p>Chiến dịch này chưa có video nào. Mỗi video là một luồng riêng: kịch bản → ảnh → video → giọng → ghép.</p>
        <button type="button" class="btn-primary" data-ui="openNewVideoFromCampaign">${icon("plus")}Tạo video đầu tiên</button></div>`;
  setHtml(els.list, html);
}

/* ---------- Studio breadcrumb: switch between sibling videos without going back ---------- */

export function renderVideoSwitch(select, videos, currentId, currentTitle) {
  const options = videos.length ? videos : [{ id: currentId, title: currentTitle }];
  const html = options.map((v) => `<option value="${v.id}">${escHtml(v.title)}</option>`).join("");
  if (select.dataset.sig !== html) {
    select.dataset.sig = html;
    select.innerHTML = html;
  }
  select.value = String(currentId);
}
