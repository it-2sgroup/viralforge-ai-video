"""Matching finished Flow cards to scenes (network sniffer, prompt signatures) and account sharding."""
from __future__ import annotations

import os
import re
import time
from typing import Any
from typing import Dict
from typing import List
from typing import Optional


def _default_window() -> int:
    """Scenes submitted at once. 1 (one at a time) unless FLOW_PARALLEL_WINDOW / `parallel_window` says otherwise: with
    several renders in flight Flow's results were seen going to the wrong scene, so safe is the default."""
    try:
        return max(1, int(os.environ.get("FLOW_PARALLEL_WINDOW", "1") or "1"))
    except ValueError:
        return 1


DEFAULT_PARALLEL_WINDOW = _default_window()
CONFIDENT_MATCH = 0.6  # a prompt score from which a card is accepted as THIS scene's result
AMBIGUITY_MARGIN = 0.15  # the best scene must beat the runner-up by this much, else the card is left unclaimed


def url_key(url: str) -> str:
    """Identity of a media URL without its signature: Flow re-signs the same clip (a new `?...` query) every time its card is
    mounted, so comparing whole URLs let an already saved clip come back as "new" and be given to the next scene."""
    return str(url or "").split("#", 1)[0].split("?", 1)[0]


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
    stop = {"with", "from", "into", "that", "this", "same", "shot", "video", "commercial", "vertical"}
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
        self.wave_size: int = 1  # scenes in flight together; the "last submitted scene" guess is only valid at 1

    def begin_wave(self, size: int) -> None:
        """Call before submitting a wave of `size` scenes. With more than one in flight a response can arrive after the
        next scene was registered, so an operation whose prompt cannot be read is left unmapped (collected later)
        instead of being credited to whichever scene was submitted last."""
        self.wave_size = max(1, int(size))

    def register_scene(self, sc_id: int, prompt: str) -> None:
        self.scene_prompts[int(sc_id)] = prompt or ""
        self.current_submitting_sc_id = int(sc_id)

    def _fallback_scene_id(self) -> Optional[int]:
        return self.current_submitting_sc_id if self.wave_size <= 1 else None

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

        req_sc_id = self._match_scene_by_text(request_post_data) or self._fallback_scene_id()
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
    exclude_urls: Optional[set] = None,
    all_scenes: Optional[List[dict]] = None,
) -> Dict[int, str]:
    """Match newly completed video URLs to the exact `scene_id` they belong to; an uncertain card stays unmatched:
      1. Tier 1: Network Sniffer (`operationId -> scene_id`) from Google Flow RPC responses.
      2. Tier 2: DOM Card Unique Prompt Signature match (stripping `[CONSISTENCY LOCK: ...]`), only when one scene
         clearly owns the card.
      3. Tier 3: card order, only for the 1-scene / 1-card case (position proves nothing when renders overlap).
    `exclude_urls`: URLs (compared without their signature) that are already known or already saved for a scene; never handed
    out a second time. `all_scenes`: every scene of the run, saved ones included: a card whose text is the prompt of ANOTHER
    scene is never given to this one (a finished clip of scene 1 was once handed to scene 2 as "the only new card")."""
    matched: Dict[int, str] = {}
    used_urls: set = {url_key(u) for u in (exclude_urls or ())}
    known_scenes = list(all_scenes) if all_scenes else list(pending_scenes)

    # Tier 1: Exact Network Operation ID match
    if sniffer is not None:
        for sc in pending_scenes:
            sid = int(sc["id"])
            u = sniffer.completed_video_urls.get(sid)
            if u and url_key(u) not in used_urls:
                matched[sid] = u
                used_urls.add(url_key(u))

    # Tier 2: Unique Prompt Signature match on DOM cards. A card is taken only when ONE scene clearly owns it.
    for sc in pending_scenes:
        sid = int(sc["id"])
        if sid in matched:
            continue
        pr = sc.get("video_prompt") or sc.get("description_vi") or ""
        best_url = ""
        best_score = 0.0
        for card in unclaimed_cards:
            u = card.get("src") or ""
            if not u or url_key(u) in used_urls:
                continue
            score = _prompt_match_score(card.get("prompt_text") or card.get("title") or "", pr)
            if score > best_score:
                best_score = score
                best_url = u
        if best_url and best_score >= 0.45 and _card_belongs_to(best_url, sid, known_scenes, unclaimed_cards):
            matched[sid] = best_url
            used_urls.add(url_key(best_url))

    # Tier 3: card order. Only safe when it is a 1-to-1 question (one scene waiting, one new card), because the position
    # of a card in the gallery says nothing about WHICH scene it belongs to once several renders overlap. Every other
    # case stays unmatched on purpose: a late card is collected by `flow-collect`, a wrong card cannot be undone.
    rem_scenes = [sc for sc in pending_scenes if int(sc["id"]) not in matched]
    rem_cards = [c for c in unclaimed_cards if (c.get("src") or "") and url_key(c["src"]) not in used_urls]
    if all_wave_settled and len(rem_scenes) == 1 and len(rem_cards) == 1 and len(pending_scenes) == 1:
        card = rem_cards[0]
        sc = rem_scenes[0]
        if not _belongs_elsewhere(card, int(sc["id"]), known_scenes):
            matched[int(sc["id"])] = card["src"]
            used_urls.add(url_key(card["src"]))

    return matched


def _card_text(card: dict) -> str:
    return card.get("prompt_text") or card.get("title") or ""


def _scene_prompt(sc: dict) -> str:
    return sc.get("video_prompt") or sc.get("description_vi") or ""


def _card_belongs_to(url: str, sid: int, scenes: List[dict], cards: List[dict]) -> bool:
    """True when `sid` is the clear owner of the card at `url`: the card holds its whole prompt (and no other scene's), or no
    other scene scores within `AMBIGUITY_MARGIN`."""
    card = next((c for c in cards if c.get("src") == url), None)
    if card is None:
        return False
    text = _card_text(card)
    mine = 0.0
    other = 0.0
    for sc in scenes:
        score = _prompt_match_score(text, _scene_prompt(sc))
        if int(sc["id"]) == sid:
            mine = score
        else:
            other = max(other, score)
    if mine >= 1.0 and other < 1.0:  # the card holds this scene's whole prompt and no other scene's whole prompt
        return True
    return mine - other >= AMBIGUITY_MARGIN or other == 0.0


def _belongs_elsewhere(card: dict, sid: int, scenes: List[dict]) -> bool:
    text = _card_text(card)
    mine = next((_prompt_match_score(text, _scene_prompt(sc)) for sc in scenes if int(sc["id"]) == sid), 0.0)
    other = max((_prompt_match_score(text, _scene_prompt(sc)) for sc in scenes if int(sc["id"]) != sid), default=0.0)
    return other >= 0.45 and other > mine


def match_cards_for_collect(
    scenes: List[dict],
    cards: List[dict],
    frame_distance=None,
) -> Dict[int, str]:
    """Match videos already rendered on Flow to the scenes that have no clip yet (`vf flow-collect`).

    1. By prompt: the card text must clearly belong to ONE scene (score >= CONFIDENT_MATCH, ahead of the runner-up by
       AMBIGUITY_MARGIN) and that scene must clearly be the best owner of the card.
    2. By first frame (only when `frame_distance(scene, card) -> int|None` is given, e.g. a perceptual-hash distance to
       the scene's first-frame image): the nearest card within 10 of 64 bits, unique, wins.
    Anything still ambiguous is NOT matched. Returns {scene_id: url}."""
    matched: Dict[int, str] = {}
    used: set = set()
    usable = [c for c in cards if c.get("src")]
    for sc in scenes:
        sid = int(sc["id"])
        scored = sorted(
            ((_prompt_match_score(_card_text(c), _scene_prompt(sc)), c["src"]) for c in usable if c["src"] not in used),
            reverse=True,
        )
        if not scored or scored[0][0] < CONFIDENT_MATCH:
            continue
        if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.05 and scored[1][0] >= CONFIDENT_MATCH:
            continue  # two cards carry the same prompt (an earlier attempt): leave it to the frame comparison
        url = scored[0][1]
        if _card_belongs_to(url, sid, scenes, usable):
            matched[sid] = url
            used.add(url)
    if frame_distance is not None:
        for sc in scenes:
            sid = int(sc["id"])
            if sid in matched:
                continue
            dists = []
            for c in usable:
                if c["src"] in used:
                    continue
                d = frame_distance(sc, c)
                if d is not None:
                    dists.append((d, c["src"]))
            dists.sort()
            if dists and dists[0][0] <= 10 and (len(dists) == 1 or dists[1][0] - dists[0][0] >= 4):
                matched[sid] = dists[0][1]
                used.add(dists[0][1])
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
