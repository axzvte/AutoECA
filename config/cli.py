#!/usr/bin/env python3
"""Inspect ROI statistics and create certified configurations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import pipeline
from config.roi_input import load_roi_rectangle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)

    roi = commands.add_parser('roi-info', help='Validate the ROI source and report its fixed rectangle')
    roi.add_argument('--roi-run', type=Path, required=True)
    roi.add_argument('--threshold', type=int, choices=range(1, 101), default=90, metavar='PERCENT')
    roi.set_defaults(action=lambda args: print(json.dumps(
        load_roi_rectangle(args.roi_run, args.threshold), indent=2, ensure_ascii=False)))

    prepare = commands.add_parser('freeze', help='Select injection and compensation settings from certified bounds')
    prepare.add_argument('--roi-run', type=Path, required=True)
    prepare.add_argument('--baseline', choices=('original', 'changed'), default='original')
    prepare.add_argument('--reference', type=Path)
    prepare.add_argument('--circuit', type=Path, action='append', default=[])
    prepare.add_argument('--threshold', type=int, choices=range(1, 101), default=90, metavar='PERCENT')
    prepare.add_argument('--min-bit', type=int, choices=range(8), default=4)
    prepare.add_argument('--max-evaluations', type=int, choices=range(4, 100001), default=512, metavar='N')
    prepare.add_argument('--max-candidates', type=int, choices=range(1, 10001), default=128, metavar='N')
    prepare.add_argument('--output', type=Path, required=True)
    prepare.set_defaults(action=pipeline.freeze)

    encoder = commands.add_parser('encode-c', help='Encode a C source descriptor as scalar IR')
    encoder.add_argument('--interface', type=Path, required=True)
    encoder.add_argument('--output', type=Path, required=True)
    encoder.set_defaults(action=pipeline.encode)

    args = parser.parse_args()
    return args.action(args)


if __name__ == '__main__':
    raise SystemExit(main())
