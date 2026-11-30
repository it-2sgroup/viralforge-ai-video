/**
 * Keyed Reactive DOM Reconciler for Dynamic Scene Cards & Quick Playground.
 * Prevents full-list `innerHTML` teardown so:
 *  - Playing <video> tags never reload/flicker while other scenes finish in parallel.
 *  - Focused <input>/<textarea> fields never lose cursor or unsaved keystrokes during polling.
 *  - Active scenes in a 5-scene parallel wave highlight live (`rendering` -> `done`).
 */

import { escAttr, escHtml, fmtClock, fmtFull, icon } from "./api.js?v=20261130";

/**
 * Parse `/api/job-status` logs to detect which scene orders (#01..#NN) are currently
 * submitted/rendering on Google Flow in the active job wave.
 */
export function parseRenderingSceneOrders(jobStatus) {
  const active = new Set();
  if (!jobStatus || jobStatus.status !== "running" || !Array.isArray(jobStatus.logs)) {
    return active;
  }
  for (const line of jobStatus.logs) {
    const match = line.match(/\[Cảnh\s*#(\d+)\]/i);
    if (!match) continue;
    const order = parseInt(match[1], 10);
    if (line.includes("🎉") || line.includes("Đã tải xong") || line.includes("❌") || line.includes("⚠️")) {
      active.delete(order);
    } else if (line.includes("📎") || line.includes("🚀") || line.includes("Đang")) {
      active.add(order);
    }
  }
  return active;
}

function setSlotMedia(slotEl, kind, url, fallbackHtml, extraAttrs = "") {
  const key = url ? `${kind}:${url}` : `empty:${fallbackHtml}`;
  if (slotEl.dataset.mediaKey === key) {
    return; // Unchanged: keep existing <img>/<video> node untouched!
  }
  slotEl.dataset.mediaKey = key;
  if (!url) {
    slotEl.innerHTML = `<div class="media-empty">${fallbackHtml}</div>`;
  } else if (kind === "video") {
    slotEl.innerHTML = `<video src="${escAttr(url)}" controls loop preload="metadata" ${extraAttrs}></video>`;
  } else {
    slotEl.innerHTML = `<img src="${escAttr(url)}" loading="lazy" ${extraAttrs} />`;
  }
}

function setFieldIfUnfocused(el, nextVal, isCardDirty) {
  if (!el || document.activeElement === el || isCardDirty) return;
  const normalized = nextVal == null ? "" : String(nextVal);
  if (el.value !== normalized) {
    el.value = normalized;
  }
}

function buildRefSelectOptions(referenceAssets, currentRelpath) {
  const list = referenceAssets || [];
  if (!list.length) {
    return `<option value="${escAttr(currentRelpath || "")}">Ảnh sản phẩm mặc định</option>`;
  }
  const normalizedCurrent = currentRelpath || "";
  let found = false;
  const opts = list.map((url) => {
    const rel = url.replace(/^\/media\//, "");
    const sel = rel === normalizedCurrent ? "selected" : "";
    if (sel) found = true;
    return `<option value="${escAttr(rel)}" ${sel}>${escHtml(rel.split("/").pop())}</option>`;
  });
  if (normalizedCurrent && !found) {
    opts.unshift(`<option value="${escAttr(normalizedCurrent)}" selected>${escHtml(normalizedCurrent.split("/").pop())}</option>`);
  }
  return opts.join("");
}

function createSceneCardSkeleton(scId) {
  const card = document.createElement("div");
  card.className = "scene-card";
  card.id = `scene-card-${scId}`;
  card.dataset.sceneId = String(scId);
  card.innerHTML = `
    <div class="scene-top">
      <div class="scene-head-left">
        <span class="scene-badge" data-role="badge"></span>
        <span class="scene-timeline" data-role="timeline"></span>
        <span class="scene-state-pill" data-role="statePill"></span>
        <span class="scene-model-pill" data-role="modelPill" hidden></span>
      </div>
      <div class="scene-actions">
        <button type="button" class="btn-ghost icon-btn btn-sm" title="Chuyển cảnh lên" aria-label="Chuyển cảnh lên" data-action="move-up">${icon("arrow-up")}</button>
        <button type="button" class="btn-ghost icon-btn btn-sm" title="Chuyển cảnh xuống" aria-label="Chuyển cảnh xuống" data-action="move-down">${icon("arrow-down")}</button>
        <button type="button" class="btn-ghost icon-btn btn-sm" title="Nhân bản cảnh này" aria-label="Nhân bản cảnh này" data-action="duplicate">${icon("copy")}</button>
        <button type="button" class="btn-danger icon-btn btn-sm" title="Xóa cảnh này" aria-label="Xóa cảnh này" data-action="delete">${icon("trash")}</button>
      </div>
    </div>

    <div class="field-row">
      <div class="field-col">
        <label for="sc_phase_${scId}">Nhãn cảnh</label>
        <input type="text" id="sc_phase_${scId}" data-field="phase" />
      </div>
      <div class="field-col">
        <label for="sc_dur_${scId}">Độ dài (s)</label>
        <input type="number" step="0.5" min="1" max="15" id="sc_dur_${scId}" data-field="dur" />
      </div>
      <div class="field-col">
        <label for="sc_cam_${scId}">Chuyển động camera</label>
        <input type="text" id="sc_cam_${scId}" data-field="cam" />
      </div>
    </div>

    <div class="media-pair">
      <div class="media-slot">
        <div class="media-slot-head">
          <span class="head-l">${icon("scan", "ic-sm")}Keyframe / ảnh SP</span>
          <span class="tag">Gốc</span>
        </div>
        <div class="media-preview" data-slot="keyframe"></div>
        <div class="ref-picker-bar">
          <img data-role="refThumb" alt="" style="display:none;" />
          <select id="sc_ref_${scId}" data-action="change-ref" aria-label="Ảnh tham chiếu"></select>
        </div>
      </div>

      <div class="media-slot">
        <div class="media-slot-head">
          <span class="head-l">${icon("image", "ic-sm")}<span data-role="imgTitle">Ảnh AI</span></span>
          <span class="tag">Nano Banana</span>
        </div>
        <div class="media-preview" data-slot="image"></div>
        <div class="slot-time" data-role="imgTime"></div>
        <button type="button" class="btn-secondary btn-sm btn-block" data-action="gen-image">${icon("image", "ic-sm")}Tạo ảnh (+ảnh SP)</button>
      </div>

      <div class="media-slot">
        <div class="media-slot-head">
          <span class="head-l">${icon("video", "ic-sm")}<span data-role="vidTitle">Video AI</span></span>
          <span class="tag is-accent" data-role="vidMeta">Omni / Veo 3</span>
        </div>
        <div class="media-preview" data-slot="video"></div>
        <div class="slot-time" data-role="vidTime"></div>
        <div class="model-picker">
          <label for="sc_model_${scId}">${icon("bolt", "ic-sm")}Model tạo video</label>
          <select id="sc_model_${scId}" data-field="vmodel" aria-label="Model tạo video của cảnh"></select>
          <label class="key-check" title="Cảnh quyết định video viral (hook, khoảnh khắc chứng minh, cảnh sản phẩm rõ bao bì): tự dùng Veo 3 Quality khi model để Tự động">
            <input type="checkbox" id="sc_key_${scId}" data-field="key" /><span>Cảnh quan trọng (viral)</span>
          </label>
          <div class="model-used" data-role="modelUsed" hidden></div>
        </div>
        <button type="button" class="btn-secondary btn-sm btn-block" data-action="retry-video">${icon("refresh", "ic-sm")}<span data-role="retryLabel"></span></button>
      </div>
    </div>

    <div class="field-row-2">
      <div class="field-col">
        <label for="sc_desc_${scId}">Mô tả hành động (Tiếng Việt)</label>
        <input type="text" id="sc_desc_${scId}" data-field="desc" placeholder="Mô tả hành động trong cảnh..." />
      </div>
      <div class="field-col">
        <label for="sc_ost_${scId}">Chữ nổi màn hình</label>
        <input type="text" id="sc_ost_${scId}" data-field="ost" placeholder="Chữ hiển thị ngắn gọn (tuỳ chọn)..." />
      </div>
    </div>

    <div class="field-col">
      <label for="sc_vo_${scId}">${icon("mic", "ic-sm")}Lời thoại biểu cảm ElevenLabs v3</label>
      <input type="text" id="sc_vo_${scId}" data-field="vo" placeholder="VD: [excitedly] Câu thoại của cảnh, kèm thẻ cảm xúc..." />
    </div>

    <div class="field-col">
      <label for="sc_imgp_${scId}">${icon("image", "ic-sm")}Image prompt · Nano Banana</label>
      <textarea id="sc_imgp_${scId}" data-field="imgp"></textarea>
    </div>

    <div class="field-col">
      <label for="sc_vidp_${scId}">${icon("video", "ic-sm")}Video motion prompt · Flow Omni / Veo</label>
      <textarea id="sc_vidp_${scId}" data-field="vidp"></textarea>
    </div>

    <div class="scene-footer">
      <button type="button" class="btn-secondary btn-sm" data-action="save-scene">${icon("save", "ic-sm")}<span data-role="saveLabel"></span></button>
      <button type="button" class="btn-primary btn-sm" data-action="gen-both">${icon("bolt", "ic-sm")}<span data-role="bothLabel"></span></button>
    </div>
  `;

  card.addEventListener("input", (ev) => {
    if (ev.target && ev.target.matches("input, textarea, select")) {
      card.classList.add("dirty");
      const pill = card.querySelector('[data-role="statePill"]');
      if (pill && !card.classList.contains("rendering")) {
        pill.className = "scene-state-pill dirty";
        pill.textContent = "Chưa lưu thay đổi";
      }
    }
  });

  return card;
}

/** Model combobox + "key scene" checkbox + the pill in the header; never overwrites unsaved edits of the card. */
function patchModelPicker(card, sc, project, isDirty) {
  const sel = card.querySelector('[data-field="vmodel"]');
  const key = card.querySelector('[data-field="key"]');
  const models = project.video_models || [];
  const sig = models.map((m) => m.key).join("|");
  if (sel && sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.innerHTML = models.map((m) => `<option value="${escAttr(m.key)}" title="${escAttr(m.hint || "")}">${escHtml(m.label)}</option>`).join("");
  }
  if (!isDirty) {
    if (sel && sel.value !== (sc.video_model || "auto")) sel.value = sc.video_model || "auto";
    if (key) key.checked = Boolean(sc.key_scene);
  }
  const eff = sc.video_model_effective || "omni-flash";
  const premium = eff === "veo3-quality";
  const pill = card.querySelector('[data-role="modelPill"]');
  if (pill) {
    pill.hidden = !premium;
    pill.textContent = premium ? `★ ${sc.video_model_effective_label || "Veo 3 Quality"}` : "";
    pill.title = premium ? (sc.key_reason ? `Cảnh quan trọng: ${sc.key_reason}` : "Cảnh này render bằng model cao cấp") : "";
  }
  card.classList.toggle("is-key", premium);
  const used = card.querySelector('[data-role="modelUsed"]');
  if (used) {
    const text = sc.video_model_used ? `Clip hiện tại tạo bằng: ${sc.video_model_used}` : "";
    used.hidden = !text;
    if (used.textContent !== text) used.textContent = text;
  }
}

function setSlotTime(el, ts, label) {
  if (!el) return;
  const text = ts ? `${label} ${fmtClock(ts)}` : "";
  if (el.textContent !== text) el.textContent = text;
  el.title = ts ? fmtFull(ts) : "";
  el.hidden = !ts;
}

function patchSceneCard(card, sc, project, isRendering, filterMode) {
  const scId = sc.id;
  const orderPad = String(sc.scene_order).padStart(2, "0");
  const isDone = Boolean(sc.video_clip_url);
  const isDirty = card.classList.contains("dirty");

  card.dataset.sceneOrder = String(sc.scene_order);
  card.classList.toggle("done", isDone && !isRendering);
  card.classList.toggle("rendering", isRendering);

  // Filter visibility without unmounting DOM nodes
  let visible = true;
  if (filterMode === "pending") visible = !isDone;
  else if (filterMode === "rendering") visible = isRendering;
  else if (filterMode === "done") visible = isDone;
  card.classList.toggle("hidden-by-filter", !visible);

  card.querySelector('[data-role="badge"]').textContent = `CẢNH ${orderPad}`;
  card.querySelector('[data-role="timeline"]').textContent = `${Number(sc.start_time || 0).toFixed(1)}s → ${Number(sc.end_time || 0).toFixed(1)}s`;

  const statePill = card.querySelector('[data-role="statePill"]');
  if (isRendering) {
    statePill.className = "scene-state-pill rendering";
    statePill.textContent = "Đang render song song";
  } else if (isDirty) {
    statePill.className = "scene-state-pill dirty";
    statePill.textContent = "Chưa lưu thay đổi";
  } else if (isDone) {
    statePill.className = "scene-state-pill done";
    statePill.textContent = "Đã có video";
  } else {
    statePill.className = "scene-state-pill";
    statePill.textContent = "Chưa render";
  }

  card.querySelector('[data-role="imgTitle"]').textContent = `Ảnh AI · ${project.aspect_ratio}`;
  card.querySelector('[data-role="vidTitle"]').textContent = `Video AI · ${project.speed_multiplier || 1.55}x`;
  card.querySelector('[data-role="vidMeta"]').textContent = sc.video_size_kb ? `${sc.video_size_kb} KB` : (sc.video_model_effective_label || "Omni 1.2 Flash");
  card.querySelector('[data-role="retryLabel"]').textContent = `Retry video #${sc.scene_order}`;
  card.querySelector('[data-role="saveLabel"]').textContent = `Lưu cảnh #${sc.scene_order}`;
  card.querySelector('[data-role="bothLabel"]').textContent = `Tạo ảnh + video #${sc.scene_order}`;

  patchModelPicker(card, sc, project, isDirty);
  setSlotTime(card.querySelector('[data-role="imgTime"]'), sc.first_frame_at, "Ảnh tạo lúc");
  setSlotTime(card.querySelector('[data-role="vidTime"]'), sc.video_clip_at, "Video tạo lúc");

  // Patch 3 media slots surgically
  const kfUrl = sc.ref_keyframe_url || sc.ref_image_url || "";
  const kfTitle = sc.ref_keyframe_url ? 'title="Khung hình khóa từ video mẫu"' : 'title="Ảnh sản phẩm tham chiếu"';
  setSlotMedia(card.querySelector('[data-slot="keyframe"]'), "image", kfUrl, `${icon("scan")}Chưa có keyframe / ảnh mẫu`, kfTitle);
  setSlotMedia(card.querySelector('[data-slot="image"]'), "image", sc.first_frame_url || "", `${icon("image")}Chưa có ảnh first-frame<br/>Nano Banana`);
  setSlotMedia(card.querySelector('[data-slot="video"]'), "video", sc.video_clip_url || "", `${icon("video")}Chưa có video AI<br/>Omni / Veo · ${escHtml(project.aspect_ratio)}`);

  // Reference thumbnail & select options
  const refThumb = card.querySelector('[data-role="refThumb"]');
  if (sc.ref_image_url) {
    if (refThumb.dataset.src !== sc.ref_image_url) {
      refThumb.src = sc.ref_image_url;
      refThumb.dataset.src = sc.ref_image_url;
    }
    refThumb.style.display = "block";
  } else {
    refThumb.style.display = "none";
  }

  const refSelect = document.getElementById(`sc_ref_${scId}`);
  if (refSelect && document.activeElement !== refSelect) {
    const nextOpts = buildRefSelectOptions(project.reference_assets, sc.ref_image_relpath);
    if (refSelect.dataset.optsSig !== nextOpts) {
      refSelect.innerHTML = nextOpts;
      refSelect.dataset.optsSig = nextOpts;
    }
  }

  // Patch text inputs only if user is not actively editing them
  setFieldIfUnfocused(document.getElementById(`sc_phase_${scId}`), sc.phase_label, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_dur_${scId}`), sc.duration_sec, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_cam_${scId}`), sc.camera_move, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_desc_${scId}`), sc.description_vi, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_ost_${scId}`), sc.on_screen_text, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_vo_${scId}`), sc.voiceover_vi, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_imgp_${scId}`), sc.image_prompt, isDirty);
  setFieldIfUnfocused(document.getElementById(`sc_vidp_${scId}`), sc.video_prompt, isDirty);
}

/**
 * Reconcile the entire scenes grid by `sc.id` with zero unnecessary DOM teardown.
 */
export function reconcileScenesGrid(container, project, renderingOrders, filterMode = "all") {
  if (!project || !Array.isArray(project.scenes) || project.scenes.length === 0) {
    container.innerHTML = `<div class="empty-state">${icon("film")}Dự án này chưa có phân cảnh nào. Bấm <strong>Thêm cảnh</strong> để bắt đầu.</div>`;
    return;
  }

  const emptyEl = container.querySelector(".empty-state");
  if (emptyEl) emptyEl.remove();

  const existingById = new Map();
  container.querySelectorAll(".scene-card[data-scene-id]").forEach((el) => {
    existingById.set(Number(el.dataset.sceneId), el);
  });

  const wantedIds = new Set(project.scenes.map((s) => s.id));
  for (const [id, el] of existingById.entries()) {
    if (!wantedIds.has(id)) {
      el.remove();
      existingById.delete(id);
    }
  }

  project.scenes.forEach((sc, idx) => {
    let card = existingById.get(sc.id);
    if (!card) {
      card = createSceneCardSkeleton(sc.id);
      existingById.set(sc.id, card);
    }
    const currentAtIdx = container.children[idx];
    if (currentAtIdx !== card) {
      container.insertBefore(card, currentAtIdx || null);
    }
    patchSceneCard(card, sc, project, renderingOrders.has(sc.scene_order), filterMode);
  });
}

/**
 * Reconcile Quick Playground cards by item `id` so completed renders mount cleanly without resetting other videos.
 */
export function reconcileQuickGallery(container, items) {
  if (!items || items.length === 0) {
    container.innerHTML = `<div class="empty-state">${icon("zap")}Chưa có lịch sử tạo nhanh. Nhập prompt ở trên để thử ảnh Nano Banana hoặc video Veo.</div>`;
    return;
  }
  const emptyEl = container.querySelector(".empty-state");
  if (emptyEl) emptyEl.remove();

  const existing = new Map();
  container.querySelectorAll(".card[data-quick-id]").forEach((el) => {
    existing.set(Number(el.dataset.quickId), el);
  });

  const wanted = new Set(items.map((it) => it.id));
  for (const [id, el] of existing.entries()) {
    if (!wanted.has(id)) el.remove();
  }

  items.forEach((it, idx) => {
    let card = existing.get(it.id);
    if (!card) {
      card = document.createElement("div");
      card.className = "card quick-card";
      card.dataset.quickId = String(it.id);
      card.innerHTML = `
        <h3 data-role="head"></h3>
        <div class="media-preview" style="height:280px; margin-bottom:12px;" data-slot="media"></div>
        <div class="hint" data-role="prompt"></div>
      `;
    }
    const currentAtIdx = container.children[idx];
    if (currentAtIdx !== card) {
      container.insertBefore(card, currentAtIdx || null);
    }
    card.querySelector('[data-role="head"]').innerHTML =
      `<span class="h-title"><span class="scene-badge">#${it.id}</span>${escHtml((it.media_type || "").toUpperCase())} · ${escHtml(it.aspect_ratio)}</span>` +
      `<span class="hint">${icon("user", "ic-sm")} ${escHtml(it.author_name)}</span>`;
    card.querySelector('[data-role="prompt"]').innerHTML = `${escHtml(it.prompt)}`;
    setSlotMedia(
      card.querySelector('[data-slot="media"]'),
      it.media_type === "image" ? "image" : "video",
      it.output_url || "",
      `Trạng thái Google Flow<br/><strong>${escHtml(it.status)}</strong>`,
    );
  });
}
