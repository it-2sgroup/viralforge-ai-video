"""Parity suite: compares the CLI/Studio/ffmpeg behaviour against golden files captured at the baseline commit.

Capture (only at the baseline, or in a commit that lists an intentional change):
    python tests/parity/capture_golden.py
Check:
    python tests/parity/capture_golden.py --check
"""
