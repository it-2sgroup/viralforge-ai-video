"""Run many projects across several Google Flow accounts in parallel (one worker thread per account).

Pure scheduling logic (no browser, no DB) so it can be unit-tested with a fake `runner`:
- each account renders ONE project at a time (an account has a single Chrome profile, guarded by a lock),
- different accounts render different projects at the same time,
- a project that fails is retried once on a DIFFERENT account (a broken login must not sink the batch),
- an account that fails `retire_after` times in a row is retired so it stops eating the queue.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Iterable, List


def run_batch(
    slugs: Iterable[str],
    accounts: List[int],
    runner: Callable[[str, int], dict],
    max_attempts: int = 2,
    retire_after: int = 2,
    poll: float = 0.2,
) -> Dict[str, dict]:
    """Return {slug: {"ok": bool, "account": id|None, "attempts": [account ids], ...runner result...}}."""
    slugs = list(dict.fromkeys(slugs))
    accounts = list(dict.fromkeys(accounts))
    lock = threading.Lock()
    pending: List[str] = list(slugs)
    attempts: Dict[str, List[int]] = {s: [] for s in slugs}
    last: Dict[str, dict] = {}
    results: Dict[str, dict] = {}
    alive = set(accounts)
    state = {"in_flight": 0}

    def _fail(slug: str, reason: str) -> None:
        res = dict(last.get(slug) or {})
        res.update({"ok": False, "account": (attempts[slug] or [None])[-1], "attempts": list(attempts[slug])})
        res.setdefault("error", reason)
        results[slug] = res

    def take(acc: int):
        """Next slug this account has not tried yet, or (None, finished?)."""
        with lock:
            for s in pending:
                if acc not in attempts[s]:
                    pending.remove(s)
                    attempts[s].append(acc)
                    state["in_flight"] += 1
                    return s, False
            if pending and state["in_flight"] == 0:
                # Leftovers that no live account may still try (all of them already failed there) are given up.
                for s in list(pending):
                    if not any(a not in attempts[s] for a in alive):
                        pending.remove(s)
                        _fail(s, "Đã thử hết các tài khoản Flow khả dụng nhưng vẫn lỗi.")
            return None, (not pending and state["in_flight"] == 0)

    def worker(acc: int) -> None:
        consecutive = 0
        while True:
            slug, finished = take(acc)
            if slug is None:
                if finished:
                    return
                time.sleep(poll)
                continue
            try:
                res = runner(slug, acc) or {}
            except Exception as exc:  # a crashing runner is a failed attempt, never a dead worker thread
                res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            retire = False
            with lock:
                state["in_flight"] -= 1
                last[slug] = res
                if res.get("ok"):
                    consecutive = 0
                    results[slug] = {**res, "account": acc, "attempts": list(attempts[slug])}
                else:
                    consecutive += 1
                    if len(attempts[slug]) < max_attempts:
                        pending.append(slug)  # retry on another account
                    else:
                        _fail(slug, "Lỗi khi tạo video.")
                    if consecutive >= retire_after:
                        alive.discard(acc)
                        retire = True
            if retire:
                return

    threads = [threading.Thread(target=worker, args=(a,), name=f"flow-batch-{a}", daemon=True) for a in accounts]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with lock:  # every worker retired while work was left
        for s in slugs:
            if s not in results:
                _fail(s, "Không còn tài khoản Flow khả dụng để chạy dự án này.")
    return results
