"""Unit tests for Parallel Fire-and-Collect Video Generation on Google Flow:
- Unique prompt signature extraction (stripping shared [CONSISTENCY LOCK: ...] prefix)
- FlowNetworkSniffer operation_id -> scene_id mapping and out-of-order fifeUrl capture
- 3-Tier Deterministic Scene Matching (Network Sniffer -> DOM Card Prompt -> Reverse Card Index)
- Multi-Account Scene Sharding across concurrent Flow accounts within a single project

Run: python -m unittest tests.test_flow_parallel_generation -v
"""
from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from vforge.core import database as core_db
from vforge.flow import accounts as flow_accounts, lock as flow_lock, render as flow_render
from vforge.flow import worker as fw
from vforge.media import assemble as media_assemble


SHARED_LOCK = (
    "[CONSISTENCY LOCK: Same young Vietnamese woman (26 years old, natural ponytail hair, wearing beige short-sleeve "
    "linen home set); same sunlit modern Vietnamese apartment with glossy white marble-veined porcelain floor tiles; "
    "same product (BRAND A ULTRA 30 sheets light-blue pastel stand-up zip pouch)] "
)


class ParallelPromptSignatureTests(unittest.TestCase):
    def test_strips_shared_consistency_lock_prefix(self) -> None:
        p1 = SHARED_LOCK + "Scene 01 Hook: Close-up barefoot stepping onto sticky floor tile."
        p2 = SHARED_LOCK + "Scene 07 Dip Mop: Decisive vertical plunge of flat white mop into blue water bucket."

        sig1 = fw._unique_prompt_signature(p1)
        sig2 = fw._unique_prompt_signature(p2)

        self.assertNotIn("CONSISTENCY LOCK", sig1.upper())
        self.assertNotIn("CONSISTENCY LOCK", sig2.upper())
        self.assertTrue(sig1.startswith("scene 01 hook"))
        self.assertTrue(sig2.startswith("scene 07 dip mop"))

    def test_prompt_match_score_distinguishes_scenes_sharing_consistency_lock(self) -> None:
        p1 = SHARED_LOCK + "Scene 01 Hook: Close-up barefoot stepping onto sticky floor tile in living room."
        p2 = SHARED_LOCK + "Scene 02 Pain Point: Heavy plastic bottle of dark chemical cleaner next to messy bucket."
        p3 = SHARED_LOCK + "Scene 07 Dip Mop: Decisive vertical plunge of flat white mop into blue water bucket."

        # Simulated DOM card text on Google Flow (may contain full prompt or truncated unique body)
        card_for_p3 = SHARED_LOCK + "Scene 07 Dip Mop: Decisive vertical plunge of flat white mop into blue water..."

        s1 = fw._prompt_match_score(card_for_p3, p1)
        s2 = fw._prompt_match_score(card_for_p3, p2)
        s3 = fw._prompt_match_score(card_for_p3, p3)

        self.assertGreater(s3, 0.75)
        self.assertLess(s1, 0.35)
        self.assertLess(s2, 0.35)


class FlowNetworkSnifferTests(unittest.TestCase):
    def test_maps_operations_to_scenes_and_captures_out_of_order_completions(self) -> None:
        sniffer = fw.FlowNetworkSniffer()

        # Submit Scene #101, #102, #103 sequentially in a wave
        sniffer.register_scene(101, SHARED_LOCK + "Scene 101 action prompt A")
        sniffer.ingest_payload(
            {"operations": [{"operation": {"name": "op-scene-101"}, "status": "MEDIA_GENERATION_STATUS_PENDING"}]},
            url="https://aisandbox-pa.googleapis.com/v1/video:batchAsyncGenerateVideo",
        )

        sniffer.register_scene(102, SHARED_LOCK + "Scene 102 action prompt B")
        sniffer.ingest_payload(
            {"operations": [{"operation": {"name": "op-scene-102"}, "status": "MEDIA_GENERATION_STATUS_PENDING"}]},
            url="https://aisandbox-pa.googleapis.com/v1/video:batchAsyncGenerateVideo",
        )

        sniffer.register_scene(103, SHARED_LOCK + "Scene 103 action prompt C")
        sniffer.ingest_payload(
            {"operations": [{"operation": {"name": "op-scene-103"}, "status": "MEDIA_GENERATION_STATUS_PENDING"}]},
            url="https://aisandbox-pa.googleapis.com/v1/video:batchAsyncGenerateVideo",
        )
        sniffer.current_submitting_sc_id = None

        # Out-of-order completion: Scene #103 finishes first, Scene #102 fails, Scene #101 finishes last
        sniffer.ingest_payload(
            {
                "operations": [
                    {
                        "operation": {
                            "name": "op-scene-103",
                            "metadata": {"video": {"fifeUrl": "https://storage.googleapis.com/ai-sandbox-videofx/video/clip_103.mp4"}},
                        },
                        "status": "MEDIA_GENERATION_STATUS_SUCCESSFUL",
                    },
                    {
                        "operation": {"name": "op-scene-102"},
                        "status": "MEDIA_GENERATION_STATUS_FAILED",
                    },
                ]
            },
            url="https://aisandbox-pa.googleapis.com/v1/video:batchCheckAsyncVideoGenerationStatus",
        )

        self.assertEqual(
            sniffer.completed_video_urls.get(103),
            "https://storage.googleapis.com/ai-sandbox-videofx/video/clip_103.mp4",
        )
        self.assertIn(102, sniffer.failed_scenes)
        self.assertNotIn(101, sniffer.completed_video_urls)

        # Now Scene #101 finishes
        sniffer.ingest_payload(
            {
                "operations": [
                    {
                        "operation": {
                            "name": "op-scene-101",
                            "metadata": {"video": {"fifeUrl": "https://storage.googleapis.com/ai-sandbox-videofx/video/clip_101.mp4"}},
                        },
                        "status": "MEDIA_GENERATION_STATUS_SUCCESSFUL",
                    }
                ]
            },
            url="https://aisandbox-pa.googleapis.com/v1/video:batchCheckAsyncVideoGenerationStatus",
        )
        self.assertEqual(
            sniffer.completed_video_urls.get(101),
            "https://storage.googleapis.com/ai-sandbox-videofx/video/clip_101.mp4",
        )


class ThreeTierSceneMatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scenes = [
            {
                "id": 1,
                "scene_order": 1,
                "video_prompt": SHARED_LOCK + "Scene 01 Hook: Close-up barefoot stepping onto sticky floor tile.",
            },
            {
                "id": 2,
                "scene_order": 2,
                "video_prompt": SHARED_LOCK + "Scene 02 Pain Point: Heavy plastic bottle of dark chemical cleaner.",
            },
            {
                "id": 3,
                "scene_order": 3,
                "video_prompt": SHARED_LOCK + "Scene 03 Hero Intro: Holding BRAND A ULTRA pouch smiling.",
            },
        ]

    def test_tier1_network_sniffer_matches_out_of_order_scenes(self) -> None:
        sniffer = fw.FlowNetworkSniffer()
        sniffer.completed_video_urls[3] = "https://storage.googleapis.com/videofx/video_sc3.mp4"
        sniffer.completed_video_urls[1] = "https://storage.googleapis.com/videofx/video_sc1.mp4"

        matched = fw.match_completed_cards_to_scenes(
            pending_scenes=self.scenes,
            unclaimed_cards=[],
            sniffer=sniffer,
            all_wave_settled=False,
        )
        self.assertEqual(matched, {
            3: "https://storage.googleapis.com/videofx/video_sc3.mp4",
            1: "https://storage.googleapis.com/videofx/video_sc1.mp4",
        })

    def test_tier2_dom_card_prompt_signature_matches_shuffled_cards(self) -> None:
        sniffer = fw.FlowNetworkSniffer()
        # Cards appear out of order with DOM prompt text
        unclaimed_cards = [
            {
                "src": "https://storage.googleapis.com/videofx/dom_sc2.mp4",
                "card_index": 1,
                "prompt_text": SHARED_LOCK + "Scene 02 Pain Point: Heavy plastic bottle of dark chemical cleaner.",
                "title": "",
            },
            {
                "src": "https://storage.googleapis.com/videofx/dom_sc3.mp4",
                "card_index": 0,
                "prompt_text": SHARED_LOCK + "Scene 03 Hero Intro: Holding BRAND A ULTRA pouch smiling.",
                "title": "",
            },
        ]

        matched = fw.match_completed_cards_to_scenes(
            pending_scenes=self.scenes,
            unclaimed_cards=unclaimed_cards,
            sniffer=sniffer,
            all_wave_settled=False,
        )
        self.assertEqual(matched, {
            2: "https://storage.googleapis.com/videofx/dom_sc2.mp4",
            3: "https://storage.googleapis.com/videofx/dom_sc3.mp4",
        })

    def test_tier3_card_order_is_only_trusted_for_one_scene_and_one_card(self) -> None:
        """Gallery position says nothing about WHICH scene a card belongs to once renders overlap (that is how results were
        saved under the wrong scene), so with several scenes waiting and no prompt text the cards stay unmatched."""
        sniffer = fw.FlowNetworkSniffer()
        unclaimed_cards = [
            {"src": "https://storage.googleapis.com/videofx/newest_sc3.mp4", "card_index": 0, "prompt_text": "", "title": ""},
            {"src": "https://storage.googleapis.com/videofx/middle_sc2.mp4", "card_index": 1, "prompt_text": "", "title": ""},
            {"src": "https://storage.googleapis.com/videofx/oldest_sc1.mp4", "card_index": 2, "prompt_text": "", "title": ""},
        ]
        for settled in (False, True):
            self.assertEqual({}, fw.match_completed_cards_to_scenes(
                pending_scenes=self.scenes, unclaimed_cards=unclaimed_cards, sniffer=sniffer, all_wave_settled=settled))

        # One scene waiting, one new card, wave settled: that is a 1-to-1 question and is answered.
        one = fw.match_completed_cards_to_scenes(
            pending_scenes=self.scenes[:1], unclaimed_cards=unclaimed_cards[:1], sniffer=sniffer, all_wave_settled=True)
        self.assertEqual({self.scenes[0]["id"]: unclaimed_cards[0]["src"]}, one)
        # ...but not before the wave settled
        self.assertEqual({}, fw.match_completed_cards_to_scenes(
            pending_scenes=self.scenes[:1], unclaimed_cards=unclaimed_cards[:1], sniffer=sniffer, all_wave_settled=False))

    def test_a_url_that_is_already_known_is_never_handed_out_again(self) -> None:
        sniffer = fw.FlowNetworkSniffer()
        sniffer.completed_video_urls[self.scenes[0]["id"]] = "https://x/already_saved.mp4"
        got = fw.match_completed_cards_to_scenes(
            pending_scenes=self.scenes[:1], unclaimed_cards=[], sniffer=sniffer, exclude_urls={"https://x/already_saved.mp4"})
        self.assertEqual({}, got)


class MultiAccountSceneShardingTests(unittest.TestCase):
    def test_shard_scenes_across_accounts_contiguous_chunks(self) -> None:
        scenes = list(range(1, 16))  # 15 scenes
        shards = fw.shard_scenes_across_accounts(scenes, [1, 2, 3])
        self.assertEqual(shards, {
            1: [1, 2, 3, 4, 5],
            2: [6, 7, 8, 9, 10],
            3: [11, 12, 13, 14, 15],
        })

    def test_run_project_scenes_worker_dispatches_shards_in_parallel_across_idle_accounts(self) -> None:
        calls: list[tuple[int, list[int], int]] = []
        active = {"count": 0, "peak": 0}
        lock = threading.Lock()
        real_worker = fw.run_project_scenes_worker

        def intercept_worker(
            user_id,
            project_id,
            scene_ids,
            gen_mode="video",
            use_first_frame=True,
            force_regenerate=False,
            account_id=None,
            parallel_window=5,
            parallel_accounts=True,
            _shared_tracker=None,
        ):
            if account_id is None and parallel_accounts:
                return real_worker(
                    user_id=user_id,
                    project_id=project_id,
                    scene_ids=scene_ids,
                    gen_mode=gen_mode,
                    use_first_frame=use_first_frame,
                    force_regenerate=force_regenerate,
                    account_id=account_id,
                    parallel_window=parallel_window,
                    parallel_accounts=parallel_accounts,
                    _shared_tracker=_shared_tracker,
                )
            with lock:
                active["count"] += 1
                active["peak"] = max(active["peak"], active["count"])
                calls.append((account_id, list(scene_ids), parallel_window))
            time.sleep(0.25)
            with lock:
                active["count"] -= 1

        fake_conn = mock.MagicMock()
        fake_conn.execute.return_value.fetchone.return_value = {"id": 10, "title": "Brand A 15 Scenes", "aspect_ratio": "9:16"}

        with mock.patch.object(flow_accounts, "list_flow_account_ids", return_value=[1, 2, 3]), \
             mock.patch.object(flow_lock, "flow_browser_busy", return_value=False), \
             mock.patch.object(core_db, "get_db", return_value=fake_conn), \
             mock.patch.object(flow_render, "run_project_scenes_worker", side_effect=intercept_worker), \
             mock.patch.object(media_assemble, "assemble_project_video", return_value="studio_storage/proj_10/merged_master.mp4"):
            t0 = time.time()
            fw.run_project_scenes_worker(
                user_id=1,
                project_id=10,
                scene_ids=list(range(1, 16)),
                gen_mode="video",
                use_first_frame=False,
                force_regenerate=False,
                account_id=None,
                parallel_window=5,
                parallel_accounts=True,
            )
            elapsed = time.time() - t0

        self.assertEqual(len(calls), 3)
        self.assertEqual(active["peak"], 3)  # All 3 accounts ran concurrently
        self.assertLess(elapsed, 0.65)       # 3 x 0.25s ran in parallel (< 0.65s instead of 0.75s+)
        by_acc = {acc: scs for acc, scs, _ in calls}
        self.assertEqual(by_acc[1], [1, 2, 3, 4, 5])
        self.assertEqual(by_acc[2], [6, 7, 8, 9, 10])
        self.assertEqual(by_acc[3], [11, 12, 13, 14, 15])


if __name__ == "__main__":
    unittest.main()
