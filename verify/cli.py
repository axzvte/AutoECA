#!/usr/bin/env python3
"""Prepare fixed-size inputs, evaluate frozen configurations, and export PSNR reports."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from verify.evaluation import evaluate, prepare_images
from verify.excel_report import export_results_directory

REPO_ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)

    images = commands.add_parser('images', help='Resize numbered images offline to 320x320')
    images.add_argument('--source', type=Path, required=True)
    images.add_argument('--output', type=Path, required=True)
    images.add_argument('--start', type=int, default=1)
    images.add_argument('--count', type=int, default=850)
    images.set_defaults(action=prepare_images)

    verify = commands.add_parser('verify', help='Verify a frozen configuration on fixed-size images')
    verify.add_argument('--config', type=Path, required=True)
    verify.add_argument('--binary', type=Path, default=REPO_ROOT/'build/fixed_roi_verify')
    verify.add_argument('--images', type=Path, required=True)
    verify.add_argument('--start', type=int, default=1)
    verify.add_argument('--count', type=int, default=850)
    verify.add_argument('--apps', nargs='+')
    verify.add_argument('--output', type=Path, required=True)
    verify.set_defaults(action=evaluate)

    report = commands.add_parser('export-excel', help='Rebuild Excel from an existing images.csv')
    report.add_argument('--results', type=Path, required=True)
    report.set_defaults(action=lambda args: print(export_results_directory(args.results)))

    args = parser.parse_args()
    return args.action(args)


if __name__ == '__main__':
    raise SystemExit(main())
