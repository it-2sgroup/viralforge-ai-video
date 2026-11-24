"""Matching finished Flow cards to scenes (network sniffer, prompt signatures) and account sharding."""
from __future__ import annotations

import os
import re
import time
from typing import Any
from typing import Dict
from typing import List
from typing import Optional


DEFAULT_PARALLEL_WINDOW = int(os.environ.get("FLOW_PARALLEL_WINDOW", "5") or "5")


def _unique_prompt_signature(prompt: str) -> str:
    """Strip the shared `[CONSISTENCY LOCK: ...]` prefix so only the scene-unique action text remains."""
    raw = (prompt or "").split("--ar")[0].strip()
    stripped = re.sub(r"^\s*\[CONSISTENCY\s+LOCK:[^\]]*\]\s*", "", raw, flags=re.IGNORECASE).strip()
    norm = re.sub(r"\s+", " ", stripped or raw).strip().lower()
    return norm


def _prompt_match_score(candidate_text: str, scene_prompt: str) -> float:
    """Return a similarity score in [0.0, 1.0] between a DOM card / payload text and a scene's unique prompt."""
    sig = _unique_prompt_signature(scene_prompt)
    cand = re.sub(r"\s+", " ", (candidate_text or "")).strip().lower()
    if not sig or not cand or len(cand) < 12:
        return 0.0
    if sig in cand:
        return 1.0
    # Check distinctive head / middle / tail 36-char slices (handles UI ellipsis truncation)
    head = sig[:42]
    mid = sig[len(sig) // 3 : len(sig) // 3 + 42] if len(sig) > 60 else sig
    tail = sig[-42:] if len(sig) > 42 else sig
    slice_hits = sum(1 for sl in (head, mid, tail) if len(sl) >= 18 and sl in cand)
    if slice_hits >= 2:
        return 0.90
    if slice_hits == 1:
        return 0.75

    # Token Jaccard / coverage on distinctive words (>= 4 chars)
    stop = {"with", "from", "into", "that", "this", "same", "shot", "video", "commercial", "vertical", "floor", "white"}
    sig_tokens = {w for w in re.findall(r"[a-z0-9_à-ỹ]{4,}", sig) if w not in stop}
    if not sig_tokens:
        return 0.0
    cand_tokens = set(re.findall(r"[a-z0-9_à-ỹ]{4,}", cand))
    overlap = len(sig_tokens & cand_tokens) / float(len(sig_tokens))
    return overlap if overlap >= 0.45 else 0.0


class FlowNetworkSniffer:
    """Playwright network response interceptor (`page.on('response', sniffer.on_response)`) that captures
    Google Flow async generation `operation` IDs at submission time and maps completed `fifeUrl` video/image
    streams back to the exact `scene_id` even when 5 scenes render concurrently out of order."""

    def __init__(self) -> None:
        self.current_submitting_sc_id: Optional[int] = None
        self.last_submit_ack_ts: float = 0.0
        self.scene_prompts: Dict[int, str] = {}
        self.op_to_scene_id: Dict[str, int] = {}
        self.completed_video_urls: Dict[int, str] = {}
        self.failed_scenes: Dict[int, str] = {}

    def register_scene(self, sc_id: int, prompt: str) -> None:
        self.scene_prompts[int(sc_id)] = prompt or ""
        self.current_submitting_sc_id = int(sc_id)

    def _match_scene_by_text(self, text: str) -> Optional[int]:
        if not text:
            return None
        best_sid: Optional[int] = None
        best_score = 0.0
        for sid, pr in self.scene_prompts.items():
            sc = _prompt_match_score(text, pr)
            if sc > best_score:
                best_score = sc
                best_sid = sid
        return best_sid if best_score >= 0.55 else None

    @staticmethod
    def _extract_video_url_from_op(op_entry: dict) -> str:
        if not isinstance(op_entry, dict):
            return ""
        meta_vid = ((op_entry.get("operation") or {}).get("metadata") or {}).get("video") or {}
        direct_vid = op_entry.get("video") or {}
        for cand in (
            meta_vid.get("fifeUrl"),
            meta_vid.get("uri"),
            meta_vid.get("videoUrl"),
            direct_vid.get("fifeUrl"),
            direct_vid.get("uri"),
            direct_vid.get("videoUrl"),
            op_entry.get("fifeUrl"),
        ):
            if isinstance(cand, str) and cand.startswith("http"):
                return cand
        return ""

    def ingest_payload(self, data: Any, request_post_data: str = "", url: str = "") -> None:
        """Process a parsed JSON response dictionary from Google Flow / AISandbox."""
        if not isinstance(data, dict):
            return
        ops = data.get("operations")
        if not isinstance(ops, list) or not ops:
            return

        req_sc_id = self._match_scene_by_text(request_post_data) or self.current_submitting_sc_id
        is_submit_url = any(k in (url or "") for k in ("GenerateVideo", "GenerateImage", "batchAsyncGenerate"))

        for op_entry in ops:
            if not isinstance(op_entry, dict):
                continue
            op_name = str(((op_entry.get("operation") or {}).get("name") or op_entry.get("name") or "")).strip()
            embedded_prompt = str(((op_entry.get("textInput") or {}).get("prompt") or "")).strip()
            entry_sc_id = self._match_scene_by_text(embedded_prompt) if embedded_prompt else None

            if op_name and op_name not in self.op_to_scene_id:
                mapped_sid = entry_sc_id or req_sc_id
                if mapped_sid is not None:
                    self.op_to_scene_id[op_name] = int(mapped_sid)
                    if is_submit_url or not op_entry.get("status"):
                        self.last_submit_ack_ts = time.time()

            target_sid = self.op_to_scene_id.get(op_name) or entry_sc_id
            status = str(op_entry.get("status") or "")
            vid_url = self._extract_video_url_from_op(op_entry)
            if vid_url and target_sid is not None:
                self.completed_video_urls[int(target_sid)] = vid_url
            elif any(err in status for err in ("FAILED", "FILTERED", "BLOCKED", "ERROR")) and target_sid is not None:
                self.failed_scenes[int(target_sid)] = status

    def on_response(self, response) -> None:
        try:
            if response.status != 200:
                return
            url = response.url or ""
            if not any(d in url for d in ("googleapis.com", "flow.google.com", "labs.google")):
                return
            ctype = (response.headers.get("content-type") or "").lower()
            if "json" not in ctype and "video:" not in url:
                return
            post_data = ""
            try:
                post_data = response.request.post_data or ""
            except Exception:
                pass
            data = response.json()
            self.ingest_payload(data, request_post_data=post_data, url=url)
        except Exception:
            pass


def match_completed_cards_to_scenes(
    pending_scenes: List[dict],
    unclaimed_cards: List[dict],
    sniffer: Optional[FlowNetworkSniffer] = None,
    all_wave_settled: bool = False,
) -> Dict[int, str]:
    """Deterministically match newly completed video URLs to their exact `scene_id` across a parallel wave:
      1. Tier 1: Network Sniffer (`operationId -> scene_id`) from Google Flow RPC responses.
      2. Tier 2: DOM Card Unique Prompt Signature match (stripping `[CONSISTENCY LOCK: ...]`).
      3. Tier 3: Gallery Card Index reverse-submission mapping once the wave settles (`card_index` 0 is newest/last submitted)."""
    matched: Dict[int, str] = {}
    used_urls: set = set()

    # Tier 1: Exact Network Operation ID match
    if sniffer is not None:
        for sc in pending_scenes:
            sid = int(sc["id"])
            u = sniffer.completed_video_urls.get(sid)
            if u and u not in used_urls:
                matched[sid] = u
                used_urls.add(u)

    # Tier 2: Unique Prompt Signature match on DOM cards
    for sc in pending_scenes:
        sid = int(sc["id"])
        if sid in matched:
            continue
        pr = sc.get("video_prompt") or sc.get("description_vi") or ""
        best_url = ""
        best_score = 0.0
        for card in unclaimed_cards:
            u = card.get("src") or ""
            if not u or u in used_urls:
                continue
            score = _prompt_match_score(card.get("prompt_text") or card.get("title") or "", pr)
            if score > best_score:
                best_score = score
                best_url = u
        if best_url and best_score >= 0.45:
            matched[sid] = best_url
            used_urls.add(best_url)

    # Tier 3: Deterministic Gallery Card Index mapping once all cards in the wave have settled
    rem_scenes = [sc for sc in pending_scenes if int(sc["id"]) not in matched]
    rem_cards = [c for c in unclaimed_cards if (c.get("src") or "") and c["src"] not in used_urls]
    if rem_scenes and rem_cards and all_wave_settled:
        n_take = min(len(rem_scenes), len(rem_cards))
        # Take the top `n_take` newest cards in the gallery (lowest `card_index` = topmost/newest)
        top_new_cards = sorted(rem_cards, key=lambda c: int(c.get("card_index", 0)))[:n_take]
        # Reverse to chronological submission order (oldest of wave first -> newest of wave last)
        chronological_cards = list(reversed(top_new_cards))
        for sc, card in zip(rem_scenes[:n_take], chronological_cards):
            sid = int(sc["id"])
            matched[sid] = card["src"]
            used_urls.add(card["src"])

    return matched


def shard_scenes_across_accounts(scene_ids: List[int], account_ids: List[int]) -> Dict[int, List[int]]:
    """Split a single project's `scene_ids` into contiguous chunks across multiple usable Google Flow accounts
    so all accounts render different parts of the same project simultaneously."""
    clean_scenes = [int(s) for s in scene_ids]
    clean_accs = [int(a) for a in account_ids]
    if not clean_scenes or not clean_accs:
        return {}
    n_workers = min(len(clean_accs), len(clean_scenes))
    chosen_accs = clean_accs[:n_workers]
    base, rem = divmod(len(clean_scenes), n_workers)
    shards: Dict[int, List[int]] = {}
    cursor = 0
    for idx, acc_id in enumerate(chosen_accs):
        size = base + (1 if idx < rem else 0)
        shards[acc_id] = clean_scenes[cursor : cursor + size]
        cursor += size
    return {k: v for k, v in shards.items() if v}
