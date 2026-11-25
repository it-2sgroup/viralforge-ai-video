/**
 * FLOW STUDIO — Research panel (pure renderer, no network).
 * Shows the research phase of ONE final video, live: the steps the AI agent is going through, an activity feed, and
 * everything it has written so far (sources, sample-video analysis, brief, plan with every prompt, scene by scene).
 * Blocks are <details> so the person opens only what they want; open/closed state survives the live refresh, and the
 * block of the step being worked on opens by itself until the person opens or closes something manually.
 */

import { escAttr, escHtml, icon } from "./api.js?v=20261127";
import { timeAgo } from "./campaigns.js?v=20261127";

const STEP_PILL = {
  running: ["Đang chạy", "running"],
  done: ["Xong", "done"],
  error: ["Lỗi", "error"],
  skipped: ["Bỏ qua", "draft"],
  stale: ["Không còn cập nhật", "stale"],
  pending: ["Chờ", "draft"],
};
const STEP_ICON = { running: "refresh", done: "check", error: "alert", skipped: "chevron-right", stale: "clock", pending: "clock" };
const STEP_BLOCK = { init: "sources", sources: "sources", analysis: "analysis", brief: "brief", plan: "plan", validate: "plan" };
const SEARCH_LABEL = {
  tiktok_vn: "TikTok VN", douyin_cn: "Douyin", facebook_reels: "Facebook Reels", youtube_shorts: "YouTube Shorts",
  xiaohongshu: "Xiaohongshu", shopee_video: "Shopee Video", google_web_trends: "Google Web",
};

// per container: { open: Map(key -> bool), auto: bool, sig: string }
const memory = new WeakMap();

function mem(container) {
  let m = memory.get(container);
  if (!m) {
    m = { open: new Map(), auto: true, sig: "", bound: false };
    memory.set(container, m);
  }
  return m;
}

function clock(ts) {
  const d = new Date(Number(ts || 0) * 1000);
  return d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function pill(status) {
  const [label, cls] = STEP_PILL[status] || STEP_PILL.pending;
  return `<span class="st-pill ${cls}">${escHtml(label)}</span>`;
}

/** Voice-over text with the ElevenLabs emotion tags `[excited gasp]` shown as chips. */
function voiceHtml(text) {
  return escHtml(text).replace(/\[([^\]]{1,40})\]/g, '<em class="tag">[$1]</em>');
}

/** Links come from files the agent wrote: only http(s) may become clickable (never `javascript:` / `data:`). */
function safeUrl(u) {
  const s = String(u || "").trim();
  return /^https?:\/\//i.test(s) ? s : "";
}

function link(u, text, cls = "") {
  const href = safeUrl(u);
  const shown = escHtml(text ?? u);
  return href ? `<a ${cls ? `class="${cls}" ` : ""}href="${escAttr(href)}" target="_blank" rel="noopener noreferrer">${shown}</a>` : `<span class="rp-muted">${shown}</span>`;
}

function copyBtn(text, label = "Sao chép") {
  return `<button type="button" class="btn-ghost btn-sm" data-copy="${escAttr(text)}">${icon("copy")}${escHtml(label)}</button>`;
}

function list(items) {
  return items.length ? `<ul class="rp-list">${items.map((x) => `<li>${escHtml(x)}</li>`).join("")}</ul>` : `<p class="rp-muted">Chưa có.</p>`;
}

function block(key, title, count, bodyHtml, { tone = "", hint = "" } = {}) {
  return `
    <details class="rp-block ${tone}" data-key="${key}">
      <summary>
        <span class="rp-block-title">${escHtml(title)}</span>
        ${count !== null && count !== undefined ? `<span class="rp-count">${escHtml(String(count))}</span>` : ""}
        ${hint ? `<span class="rp-hint">${escHtml(hint)}</span>` : ""}
        <span class="rp-chev">${icon("chevron-down")}</span>
      </summary>
      <div class="rp-block-body">${bodyHtml}</div>
    </details>`;
}

function emptyBlock(text, running) {
  return `<p class="rp-muted">${running ? `<span class="rp-live"></span>` : ""}${escHtml(text)}</p>`;
}

/* ---------- progress: steps + feed ---------- */

function stepsHtml(steps) {
  return `<ol class="rp-steps">${steps
    .map((s) => {
      const shownStatus = s.optional && s.status === "pending" ? "pending" : s.status;
      const optional = s.optional && s.status === "pending" ? `<span class="rp-opt">Tuỳ chọn</span>` : "";
      const jump = STEP_BLOCK[s.key];
      return `<li class="rp-step is-${shownStatus}">
        <span class="rp-dot">${icon(STEP_ICON[shownStatus] || "clock")}</span>
        <div class="rp-step-body">
          <div class="rp-step-head">
            <strong>${escHtml(s.label)}</strong>${pill(shownStatus)}${optional}
            ${s.inferred && s.status === "done" ? `<span class="rp-opt" title="Agent chưa báo bước này; hệ thống nhận ra từ file đã có">tự nhận từ file</span>` : ""}
            ${s.updated_at ? `<time>${timeAgo(s.updated_at)}</time>` : ""}
          </div>
          <p class="rp-step-desc">${escHtml(s.description)}</p>
          ${s.note ? `<p class="rp-step-note">${escHtml(s.note)}</p>` : ""}
          ${s.status === "done" || s.status === "running" ? `<button type="button" class="rp-jump" data-rp-jump="${jump}">Xem nội dung</button>` : ""}
        </div>
      </li>`;
    })
    .join("")}</ol>`;
}

function feedHtml(feed, steps) {
  if (!feed.length) return `<p class="rp-muted">Chưa có hoạt động nào. Khi AI Agent chạy <code>vf step</code> hoặc các lệnh nghiên cứu, nhật ký hiện ở đây.</p>`;
  const label = Object.fromEntries(steps.map((s) => [s.key, s.label]));
  return `<ul class="rp-feed">${[...feed]
    .reverse()
    .map(
      (e) => `<li class="is-${escAttr(e.status)}"><time>${clock(e.created_at)}</time>
        <span class="rp-feed-step">${escHtml(label[e.step_key] || e.step_key || "")}</span>
        <span class="rp-feed-msg">${escHtml(e.message)}</span></li>`,
    )
    .join("")}</ul>`;
}

function headline(r) {
  const cur = r.current;
  if (r.phase === "ready") return ["done", "Hoàn tất nghiên cứu · sẵn sàng tạo ảnh và video"];
  if (r.phase === "error") return ["error", `Có lỗi ở bước: ${cur ? cur.label : "—"}`];
  if (r.running && cur) return ["running", `Đang chạy: ${cur.label}`];
  if (cur && cur.status === "stale") return ["stale", `Agent không còn cập nhật ở bước: ${cur.label}`];
  return ["draft", cur ? `Chờ AI Agent: ${cur.label}` : "Chờ AI Agent bắt đầu"];
}

/* ---------- content blocks ---------- */

function sourcesBlock(c, running) {
  const niche = c.niche;
  const items = c.sources || [];
  let body = "";
  if (niche && Object.keys(niche.search_links || {}).length) {
    body += `<div class="rp-sub"><h4>Link khảo sát theo nền tảng${niche.idea ? ` · ${escHtml(niche.idea)}` : ""}</h4><div class="rp-links">${Object.entries(niche.search_links)
      .map(
        ([k, urls]) =>
          `<div><span class="rp-platform">${escHtml(SEARCH_LABEL[k] || k)}</span>${urls
            .map((u) => link(u, safeUrl(u) ? u.replace(/^https?:\/\//, "").slice(0, 70) : u))
            .join("")}</div>`,
      )
      .join("")}</div></div>`;
  }
  if (niche && niche.structures && niche.structures.length) {
    body += `<div class="rp-sub"><h4>Cấu trúc video viral gợi ý</h4>${list(niche.structures.map((s) => `${s.name_vi || s.structure_id || ""} (${s.recommended_scenes || "?"} cảnh, ${s.recommended_duration_sec || "?"}s)`))}</div>`;
  }
  if (items.length) {
    body += `<div class="rp-sub"><h4>Nguồn đã thu thập</h4><div class="rp-cards">${items
      .map(
        (s) => `<article class="rp-card">
          <div class="rp-card-head"><strong>${escHtml(s.title)}</strong>${s.platform ? `<span class="rp-platform">${escHtml(s.platform)}</span>` : ""}</div>
          ${(s.urls || []).map((u) => link(u, u, "rp-url")).join("")}
          ${s.author ? `<p class="rp-muted">Tác giả: ${escHtml(s.author)}</p>` : ""}
          ${s.note ? `<p>${escHtml(s.note)}</p>` : ""}
          ${Object.keys(s.fields || {}).length ? `<dl class="rp-fields">${Object.entries(s.fields).map(([k, v]) => `<dt>${escHtml(k)}</dt><dd>${escHtml(String(v))}</dd>`).join("")}</dl>` : ""}
          ${s.transcript ? `<details class="rp-inline"><summary>Lời thoại gốc của video mẫu</summary><p class="rp-pre">${escHtml(s.transcript)}</p></details>` : ""}
          ${s.added_at ? `<time class="rp-muted">${escHtml(s.added_at)}</time>` : ""}
        </article>`,
      )
      .join("")}</div></div>`;
  }
  const count = items.length + (niche ? 1 : 0);
  return block("sources", "Nguồn tham khảo", count || null, body || emptyBlock("Agent chưa ghi nguồn nào vào sources.jsonl.", running));
}

function analysisBlock(c, running) {
  const a = c.analysis;
  const kf = c.keyframes || { frames: [], contact_sheet: null };
  if (!a && !kf.frames.length) {
    return block("analysis", "Video mẫu và khung hình khóa", null, emptyBlock("Chưa có video mẫu. Bước này chỉ dùng khi có link video viral để sao chép.", running));
  }
  let body = "";
  if (a && a.error) body += `<p class="rp-error">${escHtml(a.error)}</p>`;
  if (a && !a.error) {
    body += `<div class="proj-meta">${a.title ? `<span class="meta-chip">Tiêu đề <strong>${escHtml(a.title)}</strong></span>` : ""}${a.author ? `<span class="meta-chip">Tác giả <strong>${escHtml(a.author)}</strong></span>` : ""}${a.duration ? `<span class="meta-chip">Dài <strong>${Number(a.duration).toFixed(1)}s</strong></span>` : ""}<span class="meta-chip">Số khung <strong>${a.shots.length}</strong></span></div>`;
    body += `<div class="rp-shots">${a.shots
      .map(
        (s) => `<article class="rp-shot">
          ${s.keyframe_url ? `<a href="${escAttr(s.keyframe_url)}" target="_blank" rel="noopener"><img src="${escAttr(s.keyframe_url)}" alt="Khung ${s.order}" loading="lazy" /></a>` : `<div class="rp-noimg">${icon("image")}</div>`}
          <div class="rp-shot-info">
            <strong>#${String(s.order).padStart(2, "0")} ${escHtml(s.role)}</strong>
            <span class="rp-muted">${s.start ?? "?"}s–${s.end ?? "?"}s${s.duration ? ` · AI ${s.duration}s` : ""} · ${escHtml(s.framing)} · ${escHtml(s.camera)}</span>
            ${s.spoken ? `<p>“${escHtml(s.spoken)}”</p>` : ""}
            ${s.observation ? `<p class="rp-obs"><b>Quan sát:</b> ${escHtml(s.observation)}</p>` : `<p class="rp-muted">Agent chưa ghi quan sát hình ảnh cho khung này.</p>`}
          </div>
        </article>`,
      )
      .join("")}</div>`;
    if (a.transcript) body += `<details class="rp-inline"><summary>Toàn bộ lời thoại video mẫu</summary><p class="rp-pre">${escHtml(a.transcript)}</p></details>`;
  } else if (kf.frames.length) {
    body += `<div class="rp-frames">${kf.frames.map((f) => `<a href="${escAttr(f.url)}" target="_blank" rel="noopener"><img src="${escAttr(f.url)}" alt="${escAttr(f.name)}" loading="lazy" /></a>`).join("")}</div>`;
  }
  if (kf.contact_sheet) body += `<p><a class="rp-url" href="${escAttr(kf.contact_sheet)}" target="_blank" rel="noopener">Mở bảng tổng hợp khung hình (contact sheet)</a></p>`;
  return block("analysis", "Video mẫu và khung hình khóa", `${(a && a.shots.length) || kf.frames.length} khung`, body);
}

function briefBlock(c, running) {
  const b = c.brief;
  if (!b || b.state === "missing") return block("brief", "Brief nội dung", null, emptyBlock("Agent chưa viết brief.json.", running));
  if (b.error) return block("brief", "Brief nội dung", null, `<p class="rp-error">${escHtml(b.error)}</p>`, { tone: "is-error" });
  const anchors = b.visual_anchors || {};
  const anchorLabel = { character_anchor: "Nhân vật", environment_anchor: "Bối cảnh", product_anchor: "Sản phẩm", camera_style: "Phong cách camera" };
  let body = "";
  if (b.state === "template") body += `<p class="rp-warn">Đây vẫn là brief mẫu do <code>vf new</code> tạo, Agent chưa chỉnh sửa.</p>`;
  body += `<div class="proj-meta"><span class="meta-chip">Sản phẩm <strong>${escHtml(b.product_name_vi || "—")}</strong></span><span class="meta-chip">Thể loại <strong>${escHtml(b.category || "—")}</strong></span>${b.mode ? `<span class="meta-chip">Chế độ <strong>${escHtml(b.mode)}</strong></span>` : ""}</div>`;
  body += `<div class="rp-grid-2"><div class="rp-sub"><h4>Điểm mạnh cốt lõi (USP)</h4>${list(b.usps || [])}</div><div class="rp-sub"><h4>Nỗi đau khách hàng</h4>${list(b.pain_points || [])}</div></div>`;
  body += `<div class="rp-sub"><h4>Điểm nổ thị giác (visual triggers)</h4>${list(b.visual_triggers || [])}</div>`;
  body += `<div class="rp-sub"><h4>Neo hình ảnh (giữ đồng nhất mọi cảnh)</h4><div class="rp-anchors">${Object.entries(anchors)
    .map(([k, v]) => `<div class="rp-anchor"><span>${escHtml(anchorLabel[k] || k)}</span><p>${escHtml(v)}</p></div>`)
    .join("") || `<p class="rp-muted">Chưa có.</p>`}</div></div>`;
  if ((b.reference_images || []).length) {
    body += `<div class="rp-sub"><h4>Ảnh tham chiếu</h4><div class="rp-frames">${b.reference_images
      .map((r) => (r.url ? `<a href="${escAttr(r.url)}" target="_blank" rel="noopener"><img src="${escAttr(r.url)}" alt="${escAttr(r.path)}" loading="lazy" /></a>` : `<span class="rp-muted">${escHtml(r.path)} (không thấy file)</span>`))
      .join("")}</div></div>`;
  }
  if (Object.keys(b.extra || {}).length) {
    body += `<dl class="rp-fields">${Object.entries(b.extra).map(([k, v]) => `<dt>${escHtml(k)}</dt><dd>${escHtml(String(v))}</dd>`).join("")}</dl>`;
  }
  return block("brief", "Brief nội dung", b.state === "template" ? "mẫu" : "đã viết", body);
}

function sceneHtml(s) {
  const refs = (s.refs || []).filter((r) => r.url);
  const chips = [
    s.image_done !== undefined ? `<span class="rp-chip ${s.image_done ? "ok" : ""}">${icon("image")}${s.image_done ? "Ảnh đã tạo" : "Chưa có ảnh"}</span>` : "",
    s.video_done !== undefined ? `<span class="rp-chip ${s.video_done ? "ok" : ""}">${icon("video")}${s.video_done ? "Clip đã tạo" : "Chưa có clip"}</span>` : "",
  ].join("");
  const prompt = (label, body, full) =>
    body || full
      ? `<div class="rp-prompt"><div class="rp-prompt-head"><b>${label}</b><span>${copyBtn(body || full, "Sao chép")}${s.lock && body ? copyBtn(full, "Sao chép kèm khóa") : ""}</span></div><p class="rp-pre">${escHtml(body || full)}</p></div>`
      : `<div class="rp-prompt"><div class="rp-prompt-head"><b>${label}</b></div><p class="rp-muted">Chưa có prompt.</p></div>`;
  return `
    <details class="rp-scene" data-key="scene-${s.order}">
      <summary>
        <span class="sc-num">${String(s.order).padStart(2, "0")}</span>
        <span class="sc-phase">${escHtml(s.phase || "SCENE")}</span>
        <span class="sc-title">${escHtml(s.description || "(chưa có mô tả)")}</span>
        <span class="sc-meta">${s.duration ? `${s.duration}s` : ""}${s.framing ? ` · ${escHtml(s.framing)}` : ""}</span>
        <span class="sc-chips">${chips}</span>
        <span class="rp-chev">${icon("chevron-down")}</span>
      </summary>
      <div class="rp-scene-body">
        <div class="rp-grid-2">
          <div class="rp-field"><b>Mô tả cảnh quay</b><p>${escHtml(s.description) || '<span class="rp-muted">—</span>'}</p></div>
          <div class="rp-field"><b>Lời thoại (ElevenLabs v3)</b><p>${s.voiceover ? voiceHtml(s.voiceover) : '<span class="rp-muted">—</span>'}</p></div>
          <div class="rp-field"><b>Chữ trên màn hình</b><p>${escHtml(s.on_screen_text) || '<span class="rp-muted">Không có</span>'}</p></div>
          <div class="rp-field"><b>Camera và chuyển cảnh</b><p>${escHtml([s.camera, s.framing, s.transition].filter(Boolean).join(" · ")) || "—"}</p></div>
        </div>
        ${prompt("Prompt ảnh (first-frame)", s.image_prompt, s.image_prompt_full)}
        ${prompt("Prompt video", s.video_prompt, s.video_prompt_full)}
        ${refs.length || s.keyframe_url ? `<div class="rp-field"><b>Ảnh tham chiếu</b><div class="rp-frames">${s.keyframe_url ? `<a href="${escAttr(s.keyframe_url)}" target="_blank" rel="noopener" title="Khung hình mẫu"><img src="${escAttr(s.keyframe_url)}" alt="Khung mẫu" loading="lazy" /></a>` : ""}${refs.map((r) => `<a href="${escAttr(r.url)}" target="_blank" rel="noopener" title="${escAttr(r.path)}"><img src="${escAttr(r.url)}" alt="${escAttr(r.path)}" loading="lazy" /></a>`).join("")}</div></div>` : ""}
      </div>
    </details>`;
}

function planBlock(c, r, running) {
  const p = c.plan;
  if (!p) return block("plan", "Kịch bản và prompt", null, emptyBlock("Agent chưa viết plan.json.", running));
  if (p.error && !p.scenes.length) return block("plan", "Kịch bản và prompt", null, `<p class="rp-error">${escHtml(p.error)}</p>`, { tone: "is-error" });
  const m = p.meta || {};
  let body = `<div class="proj-meta">
      <span class="meta-chip">Số cảnh <strong>${p.scenes.length}</strong></span>
      <span class="meta-chip">Tổng thời lượng <strong>${p.total_duration}s</strong></span>
      ${m.aspect_ratio ? `<span class="meta-chip">Khung hình <strong>${escHtml(m.aspect_ratio)}</strong></span>` : ""}
      ${m.speed_multiplier ? `<span class="meta-chip">Tốc độ <strong>${escHtml(String(m.speed_multiplier))}x</strong></span>` : ""}
      ${m.video_genre ? `<span class="meta-chip">Thể loại <strong>${escHtml(m.video_genre)}</strong></span>` : ""}
      <span class="meta-chip ${p.synced ? "" : "is-progress"}">Trạng thái <strong>${p.synced ? "Đã đồng bộ vào Studio" : "plan.json của Agent, chưa đồng bộ vào Studio"}</strong></span>
    </div>`;
  if (p.error) body += `<p class="rp-error">${escHtml(p.error)}</p>`;
  if (p.lock) {
    body += `<div class="rp-prompt rp-lock"><div class="rp-prompt-head"><b>Khóa đồng nhất — đứng đầu mọi prompt ảnh và video</b><span>${copyBtn(p.lock, "Sao chép")}</span></div><p class="rp-pre">${escHtml(p.lock)}</p></div>`;
  }
  body += `<div class="rp-scenes-bar"><h4>Từng cảnh (${p.scenes.length})</h4><span><button type="button" class="btn-ghost btn-sm" data-rp-action="expand-scenes">Mở tất cả</button><button type="button" class="btn-ghost btn-sm" data-rp-action="collapse-scenes">Thu gọn</button></span></div>`;
  body += `<div class="rp-scenes">${p.scenes.map(sceneHtml).join("")}</div>`;
  return block("plan", "Kịch bản và prompt", `${p.scenes.length} cảnh · ${p.total_duration}s`, body);
}

/* ---------- panel ---------- */

export function researchHtml(r) {
  const [tone, text] = headline(r);
  const running = Boolean(r.running);
  const c = r.content || {};
  const notTracked = !r.tracked;
  return `
    <section class="rp-progress">
      <header class="rp-head">
        <h3>Tiến trình nghiên cứu</h3>
        <span class="st-pill ${tone}">${escHtml(text)}</span>
      </header>
      ${notTracked ? `<p class="rp-muted">Video này tạo trực tiếp trên Web Studio nên không có giai đoạn nghiên cứu của AI Agent. Kịch bản bên dưới lấy từ các cảnh đã có.</p>` : ""}
      <div class="rp-cols">
        <div>${stepsHtml(r.steps)}</div>
        <div class="rp-feedbox"><h4>Nhật ký hoạt động</h4>${feedHtml(r.feed || [], r.steps)}</div>
      </div>
    </section>
    <section class="rp-content">
      <div class="rp-content-head"><h3>Nội dung đã nghiên cứu</h3><span><button type="button" class="btn-ghost btn-sm" data-rp-action="expand-all">Mở tất cả</button><button type="button" class="btn-ghost btn-sm" data-rp-action="collapse-all">Thu gọn</button></span></div>
      ${sourcesBlock(c, running)}
      ${analysisBlock(c, running)}
      ${briefBlock(c, running)}
      ${planBlock(c, r, running)}
    </section>`;
}

function setOpen(d, value) {
  if (d.open === value) return;
  d._silent = true; // the toggle event this causes is ours, not the person's
  d.open = value;
}

function restore(container, r) {
  const m = mem(container);
  const follow = STEP_BLOCK[(r.current && r.current.key) || ""] || "";
  container.querySelectorAll("details[data-key]").forEach((d) => {
    const key = d.dataset.key;
    if (m.open.has(key)) setOpen(d, m.open.get(key));
    else if (m.auto && key === follow) setOpen(d, true);
  });
}

function bind(container) {
  const m = mem(container);
  if (m.bound) return;
  m.bound = true;
  container.addEventListener(
    "toggle",
    (ev) => {
      const d = ev.target;
      if (!(d instanceof HTMLDetailsElement) || !d.dataset.key) return;
      if (d._silent) {
        d._silent = false;
        return;
      }
      m.open.set(d.dataset.key, d.open);
      if (!d.dataset.key.startsWith("scene-")) m.auto = false; // the person took control of the blocks
    },
    true,
  );
  container.addEventListener("click", async (ev) => {
    const jump = ev.target.closest("[data-rp-jump]");
    if (jump) {
      const d = container.querySelector(`details[data-key="${jump.dataset.rpJump}"]`);
      if (d) {
        d.open = true;
        d.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      return;
    }
    const act = ev.target.closest("[data-rp-action]");
    if (act) {
      const which = act.dataset.rpAction;
      const sel = which.endsWith("scenes") ? "details.rp-scene" : which.endsWith("all") ? "details[data-key]" : "";
      const open = which.startsWith("expand");
      m.auto = false;
      container.querySelectorAll(sel).forEach((d) => {
        d.open = open;
        m.open.set(d.dataset.key, open);
      });
      return;
    }
    const cp = ev.target.closest("[data-copy]");
    if (cp) {
      ev.preventDefault();
      const text = cp.dataset.copy;
      try {
        await navigator.clipboard.writeText(text);
      } catch (_e) {
        const ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      const old = cp.innerHTML;
      cp.textContent = "Đã sao chép";
      window.setTimeout(() => (cp.innerHTML = old), 1200);
    }
  });
}

/** Render (or refresh) the research panel of one video into `container`. Skips the DOM write when nothing changed. */
export function renderResearch(container, research) {
  bind(container);
  const m = mem(container);
  const html = researchHtml(research);
  // timeAgo() text changes every minute: compare without it so an idle panel does not flicker
  const sig = html.replace(/<time[^>]*>[^<]*<\/time>/g, "");
  if (m.sig === sig && container.childElementCount) return;
  m.sig = sig;
  const scroller = document.scrollingElement;
  const keep = scroller ? scroller.scrollTop : 0;
  container.innerHTML = html;
  restore(container, research);
  if (scroller && scroller.scrollTop !== keep) scroller.scrollTop = keep;
}
