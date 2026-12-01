#!/usr/bin/env python3
"""Retired: personal phone screenshots are no longer authorized for display."""

import argparse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # Recognize old invocations so they fail clearly without inspecting inputs.
    parser.add_argument('--source-dir')
    parser.add_argument('--check', action='store_true')
    parser.parse_args()
    raise SystemExit(
        'Personal phone screenshot display authorization was revoked on 2026-11-18. '
        'This retired command cannot prepare or verify those assets. '
        'Use independently generated demo-v2 App fixtures with fictional data.'
    )


if __name__ == '__main__':
    main()
