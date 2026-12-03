/**
 * Keyed Reactive DOM Reconciler for Dynamic Scene Cards & Quick Playground.
 * Prevents full-list `innerHTML` teardown so:
 *  - Playing <video> tags never reload/flicker while other scenes finish in parallel.
 *  - Focused <input>/<textarea> fields never lose cursor or unsaved keystrokes during polling.
 *  - Active scenes in a 5-scene parallel wave highlight live (`rendering` -> `done`).
 */

import { escAttr, escHtml, fmtClock, fmtFull, icon } from "./api.js?v=20261204";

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

function splitRefRelpaths(raw) {
  return String(raw || "")
    .split("|")
    .map((x) => x.trim())
    .filter(Boolean);
}

function buildAddRefOptions(referenceAssets, selectedRelpaths, maxRefs = 5) {
  const list = referenceAssets || [];
  const chosen = new Set(selectedRelpaths);
  if (!list.length) {
    return `<option value="">Chưa tải lên ảnh SP mẫu</option>`;
  }
  if (selectedRelpaths.length >= maxRefs) {
    return `<option value="">Đã đủ tối đa ${maxRefs}/${maxRefs} ảnh tham chiếu</option>`;
  }
  const placeholder = `<option value="">+ Gắn ảnh tham chiếu (${selectedRelpaths.length}/${maxRefs})...</option>`;
  const opts = list
    .map((url) => url.replace(/^\/media\//, ""))
    .filter((rel) => !chosen.has(rel))
    .map((rel) => `<option value="${escAttr(rel)}">${escHtml(rel.split("/").pop())}</option>`);
  return placeholder + opts.join("");
}

function buildFrameSlotOptions(referenceAssets, currentRelpath, autoLabel) {
  const list = (referenceAssets || []).map((u) => u.replace(/^\/media\//, ""));
  const cur = String(currentRelpath || "").trim();
  const opts = [`<option value="" ${cur === "" ? "selected" : ""}>${escHtml(autoLabel)}</option>`];
  let matched = cur === "";
  for (const rel of list) {
    const sel = rel === cur ? "selected" : "";
    if (sel) matched = true;
    opts.push(`<option value="${escAttr(rel)}" ${sel}>${escHtml(rel.split("/").pop())}</option>`);
  }
  if (cur && !matched) {
    opts.splice(1, 0, `<option value="${escAttr(cur)}" selected>${escHtml(cur.split("/").pop())}</option>`);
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
        <span class="scene-frames-pill" data-role="framesPill" hidden>Đầu → Cuối</span>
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
        <label for="sc_dur_${scId}">Độ dài (s · ≤ 6s)</label>
        <input type="number" step="0.5" min="1.5" max="6" id="sc_dur_${scId}" data-field="dur" />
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
          <span class="tag" data-role="refCountTag">Tối đa 5</span>
        </div>
        <div class="media-preview" data-slot="keyframe"></div>
        <input type="hidden" id="sc_ref_${scId}" data-field="refs" />
        <div class="ref-chips-wrap" data-role="refChipList"></div>
        <div class="ref-picker-bar">
          <select id="sc_addref_${scId}" data-action="add-ref" aria-label="Thêm ảnh tham chiếu (tối đa 5)"></select>
        </div>
      </div>

      <div class="media-slot">
        <div class="media-slot-head">
          <span class="head-l">${icon("image", "ic-sm")}<span data-role="imgTitle">Ảnh AI</span></span>
          <span class="tag" data-role="imgMeta">Nano Banana</span>
        </div>
        <div class="media-preview" data-slot="image"></div>
        <div class="slot-time" data-role="imgTime"></div>
        <div class="model-picker">
          <label for="sc_imodel_${scId}">${icon("image", "ic-sm")}Model tạo ảnh</label>
          <select id="sc_imodel_${scId}" data-field="imodel" aria-label="Model tạo ảnh của cảnh"></select>
          <div class="model-used" data-role="imgModelUsed" hidden></div>
        </div>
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
          <label for="sc_inmode_${scId}">${icon("sliders", "ic-sm")}Chế độ đầu vào Flow</label>
          <select id="sc_inmode_${scId}" data-field="inmode" aria-label="Chế độ đầu vào video (Thành phần hoặc Đầu-Cuối)"></select>
          <label class="key-check" title="Cảnh quyết định video viral (hook, khoảnh khắc chứng minh, cảnh sản phẩm rõ bao bì): tự dùng Veo 3 Quality khi model để Tự động">
            <input type="checkbox" id="sc_key_${scId}" data-field="key" /><span>Cảnh quan trọng (viral)</span>
          </label>
          <div class="model-used" data-role="modelUsed" hidden></div>
        </div>
        <div class="video-slot-actions">
          <button type="button" class="btn-secondary btn-sm" data-action="retry-video">${icon("refresh", "ic-sm")}<span data-role="retryLabel"></span></button>
          <button type="button" class="btn-ghost btn-sm" data-action="upscale-scene" title="Nâng chất lượng clip cảnh này từ 720p lên 1080p Full HD">${icon("zap", "ic-sm")}1080p</button>
        </div>
      </div>
    </div>

    <div class="frames-box" data-role="framesBox" hidden>
      <div class="frames-box-head">
        <strong>${icon("layers", "ic-sm")}Chế độ Khung hình Đầu → Cuối (cảnh khó / biến đổi vật lý)</strong>
        <span class="hint">Khóa chính xác trạng thái Bắt đầu và Kết thúc trên Google Flow (≤ 6s)</span>
      </div>
      <div class="frames-pair-grid">
        <div class="frame-mini-slot">
          <label for="sc_sframe_${scId}">Khung hình Bắt đầu (Start)</label>
          <div class="frame-mini-preview" data-slot="startFrame"></div>
          <select id="sc_sframe_${scId}" data-field="sframe"></select>
        </div>
        <div class="frame-mini-slot">
          <label for="sc_eframe_${scId}">Khung hình Kết thúc (End)</label>
          <div class="frame-mini-preview" data-slot="endFrame"></div>
          <select id="sc_eframe_${scId}" data-field="eframe"></select>
        </div>
      </div>
      <div class="field-col">
        <label for="sc_eimgp_${scId}">${icon("image", "ic-sm")}End image prompt · Tự sinh khung hình cuối đồng nhất <span class="hint">(tuỳ chọn khi chưa chọn ảnh End có sẵn)</span></label>
        <textarea id="sc_eimgp_${scId}" data-field="eimgp" placeholder="[CONSISTENCY LOCK: ...] Mô tả khung hình kết thúc sau khi biến đổi vật lý..."></textarea>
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
      <label for="sc_imgp_${scId}">${icon("image", "ic-sm")}Image prompt · Nano Banana / Nano Banana Pro</label>
      <textarea id="sc_imgp_${scId}" data-field="imgp"></textarea>
    </div>

    <div class="field-col">
      <label for="sc_vidp_${scId}">${icon("video", "ic-sm")}Video motion prompt · Flow Omni / Veo (≤ 6s)</label>
      <textarea id="sc_vidp_${scId}" data-field="vidp"></textarea>
    </div>

    <div class="scene-footer">
      <button type="button" class="btn-secondary btn-sm" data-action="save-scene">${icon("save", "ic-sm")}<span data-role="saveLabel"></span></button>
      <button type="button" class="btn-primary btn-sm" data-action="gen-both">${icon("bolt", "ic-sm")}<span data-role="bothLabel"></span></button>
    </div>
  `;

  const markDirty = (ev) => {
    if (ev.target && ev.target.matches("input, textarea, select") && !ev.target.matches('[data-action="add-ref"]')) {
      card.classList.add("dirty");
      const pill = card.querySelector('[data-role="statePill"]');
      if (pill && !card.classList.contains("rendering")) {
        pill.className = "scene-state-pill dirty";
        pill.textContent = "Chưa lưu thay đổi";
      }
      if (ev.target.matches('[data-field="inmode"]')) {
        const fbox = card.querySelector('[data-role="framesBox"]');
        const eimgp = card.querySelector('[data-field="eimgp"]');
        const eframe = card.querySelector('[data-field="eframe"]');
        if (fbox) {
          fbox.hidden = ev.target.value !== "frames" && !(eframe && eframe.value) && !(eimgp && eimgp.value.trim());
        }
      }
    }
  };
  card.addEventListener("input", markDirty);
  card.addEventListener("change", markDirty);

  return card;
}

/** Model comboboxes (image + video) + input mode + "key scene" checkbox + header pills. */
function patchModelPicker(card, sc, project, isDirty) {
  const sel = card.querySelector('[data-field="vmodel"]');
  const isel = card.querySelector('[data-field="imodel"]');
  const msel = card.querySelector('[data-field="inmode"]');
  const key = card.querySelector('[data-field="key"]');

  const models = project.video_models || [];
  const sig = models.map((m) => m.key).join("|");
  if (sel && sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.innerHTML = models.map((m) => `<option value="${escAttr(m.key)}" title="${escAttr(m.hint || "")}">${escHtml(m.label)}</option>`).join("");
  }

  const imgModels = project.image_models || [];
  const imgSig = imgModels.map((m) => m.key).join("|");
  if (isel && isel.dataset.sig !== imgSig) {
    isel.dataset.sig = imgSig;
    isel.innerHTML = imgModels.map((m) => `<option value="${escAttr(m.key)}" title="${escAttr(m.hint || "")}">${escHtml(m.label)}</option>`).join("");
  }

  const inModes = project.video_input_modes || [];
  const inSig = inModes.map((m) => m.key).join("|");
  if (msel && msel.dataset.sig !== inSig) {
    msel.dataset.sig = inSig;
    msel.innerHTML = inModes.map((m) => `<option value="${escAttr(m.key)}" title="${escAttr(m.hint || "")}">${escHtml(m.label)}</option>`).join("");
  }

  if (!isDirty) {
    if (sel && sel.value !== (sc.video_model || "auto")) sel.value = sc.video_model || "auto";
    if (isel && isel.value !== (sc.image_model || "auto")) isel.value = sc.image_model || "auto";
    if (msel && msel.value !== (sc.video_input_mode || "auto")) msel.value = sc.video_input_mode || "auto";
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
  const framesPill = card.querySelector('[data-role="framesPill"]');
  if (framesPill) {
    framesPill.hidden = !sc.uses_frames_mode;
  }
  card.classList.toggle("is-key", premium);

  const used = card.querySelector('[data-role="modelUsed"]');
  if (used) {
    const text = sc.video_model_used ? `Clip hiện tại tạo bằng: ${sc.video_model_used}` : "";
    used.hidden = !text;
    if (used.textContent !== text) used.textContent = text;
  }
  const imgUsed = card.querySelector('[data-role="imgModelUsed"]');
  if (imgUsed) {
    const text = sc.image_model_used ? `Ảnh hiện tại: ${sc.image_model_used}` : "";
    imgUsed.hidden = !text;
    if (imgUsed.textContent !== text) imgUsed.textContent = text;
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
  card.querySelector('[data-role="imgMeta"]').textContent = sc.image_model_effective_label || "Nano Banana";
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
  setSlotMedia(card.querySelector('[data-slot="image"]'), "image", sc.first_frame_url || "", `${icon("image")}Chưa có ảnh first-frame<br/>${escHtml(sc.image_model_effective_label || "Nano Banana")}`);
  setSlotMedia(card.querySelector('[data-slot="video"]'), "video", sc.video_clip_url || "", `${icon("video")}Chưa có video AI<br/>Omni / Veo · ≤ 6s`);

  // Multi-reference chips & picker (up to 5 reference images)
  const maxRefs = Number(project.max_ref_images || 5);
  const refHidden = document.getElementById(`sc_ref_${scId}`);
  if (refHidden && !isDirty) {
    refHidden.value = sc.ref_image_relpath || "";
  }
  const activeRefs = splitRefRelpaths(refHidden ? refHidden.value : sc.ref_image_relpath);
  const refCountTag = card.querySelector('[data-role="refCountTag"]');
  if (refCountTag) {
    refCountTag.textContent = `${activeRefs.length}/${maxRefs} ảnh`;
  }
  const chipWrap = card.querySelector('[data-role="refChipList"]');
  if (chipWrap) {
    const chipsSig = activeRefs.join("|");
    if (chipWrap.dataset.sig !== chipsSig) {
      chipWrap.dataset.sig = chipsSig;
      chipWrap.innerHTML = activeRefs
        .map(
          (rel, rIdx) =>
            `<span class="ref-mini-chip" title="${escAttr(rel)}">` +
            `<img src="${escAttr(`/media/${rel}`)}" alt="" loading="lazy" />` +
            `<span>#${rIdx + 1}</span>` +
            `<button type="button" data-action="remove-ref" data-ref="${escAttr(rel)}" title="Gỡ ảnh tham chiếu này" aria-label="Gỡ ảnh tham chiếu">×</button>` +
            `</span>`,
        )
        .join("");
    }
  }
  const addRefSel = document.getElementById(`sc_addref_${scId}`);
  if (addRefSel && document.activeElement !== addRefSel) {
    const nextAddOpts = buildAddRefOptions(project.reference_assets, activeRefs, maxRefs);
    if (addRefSel.dataset.optsSig !== nextAddOpts) {
      addRefSel.innerHTML = nextAddOpts;
      addRefSel.dataset.optsSig = nextAddOpts;
    }
  }

  // Frames (Start -> End) box
  const framesBox = card.querySelector('[data-role="framesBox"]');
  const sframeSel = document.getElementById(`sc_sframe_${scId}`);
  const eframeSel = document.getElementById(`sc_eframe_${scId}`);
  if (sframeSel && document.activeElement !== sframeSel && !isDirty) {
    const nextSf = buildFrameSlotOptions(project.reference_assets, sc.start_frame_relpath, "Tự động (Ảnh AI first-frame / Ảnh SP #1)");
    if (sframeSel.dataset.optsSig !== nextSf) {
      sframeSel.innerHTML = nextSf;
      sframeSel.dataset.optsSig = nextSf;
    }
    sframeSel.value = sc.start_frame_relpath || "";
  }
  if (eframeSel && document.activeElement !== eframeSel && !isDirty) {
    const nextEf = buildFrameSlotOptions(project.reference_assets, sc.end_frame_relpath, "Tự sinh từ End image prompt bên dưới");
    if (eframeSel.dataset.optsSig !== nextEf) {
      eframeSel.innerHTML = nextEf;
      eframeSel.dataset.optsSig = nextEf;
    }
    eframeSel.value = sc.end_frame_relpath || "";
  }
  const startPreviewUrl = sc.start_frame_url || sc.first_frame_url || sc.ref_image_url || "";
  const endPreviewUrl = sc.end_frame_url || "";
  setSlotMedia(card.querySelector('[data-slot="startFrame"]'), "image", startPreviewUrl, "Khung Bắt đầu");
  setSlotMedia(card.querySelector('[data-slot="endFrame"]'), "image", endPreviewUrl, sc.end_image_prompt ? "Sẽ tự sinh từ End prompt" : "Chưa có khung Kết thúc");

  if (framesBox && !isDirty) {
    const inModeVal = sc.video_input_mode || "auto";
    framesBox.hidden = !(inModeVal === "frames" || sc.uses_frames_mode || sc.end_frame_relpath || sc.end_image_prompt);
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
  setFieldIfUnfocused(document.getElementById(`sc_eimgp_${scId}`), sc.end_image_prompt || "", isDirty);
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
