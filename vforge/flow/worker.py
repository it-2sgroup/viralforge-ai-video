"""Facade kept for compatibility: the Google Flow worker engine lives in vforge.flow.* and vforge.media.*.

Import from the focused modules in new code (tracker, lock, accounts, chrome, ui, matching, render, cloud_cleanup,
media.assemble, media.voice). Everything the old monolithic module exposed is re-exported here."""
from __future__ import annotations

from vforge.flow.accounts import (
    CHROME_PROFILE_DIR,
    account_key,
    default_account_id,
    flow_url_for,
    get_active_flow_account_for_user,
    list_flow_account_ids,
    profile_dir_for,
)
from vforge.flow.chrome import (
    _COOKIE_ROTATION_STATE,
    _cleanup_stale_profile_processes,
    _refresh_flow_cookie_session_impl,
    get_cookie_rotation_state,
    open_persistent_flow_context,
    persist_rotated_cookies,
    refresh_flow_cookie_session_once,
    start_cookie_keepalive_daemon,
)
from vforge.flow.cloud_cleanup import (
    run_cleanup_flow_cloud_worker,
)
from vforge.flow.lock import (
    DEFAULT_ACCOUNT_KEY,
    FLOW_BROWSER_LOCK_FILE,
    FlowBrowserBusy,
    FlowBrowserLock,
    _LOCK_STALE_SEC,
    _THREAD_LOCKS,
    _THREAD_LOCKS_GUARD,
    _acquire_browser_or_finish,
    _foreign_lock_owner,
    _pid_alive,
    _read_lock_owner,
    _thread_lock,
    flow_browser_busy,
    lock_file_for,
)
from vforge.flow.matching import (
    DEFAULT_PARALLEL_WINDOW,
    FlowNetworkSniffer,
    _prompt_match_score,
    _unique_prompt_signature,
    match_completed_cards_to_scenes,
    shard_scenes_across_accounts,
)
from vforge.flow.render import (
    _save_completed_scene_video,
    run_project_scenes_worker,
    run_quick_playground_worker,
)
from vforge.flow.tracker import (
    UserJobTracker,
    _USER_TRACKERS,
    get_user_tracker,
    tracker_key,
)
from vforge.flow.ui import (
    _clear_composer_attachment_chip,
    _configure_flow_settings_dynamic,
    _extract_all_image_urls,
    _submit_scene_to_flow_composer,
)
from vforge.media.assemble import (
    _ffmpeg_error_tail,
    assemble_project_video,
)
from vforge.media.voice import (
    _EXPRESSIVE_TAGS_CYCLE,
    _ensure_expressive_tags,
    _probe_audio_duration,
    run_elevenlabs_voice_worker,
)

from vforge.core.database import MEDIA_STORAGE_DIR, PROJECT_ROOT, get_db  # noqa: F401  (old module-level names)
