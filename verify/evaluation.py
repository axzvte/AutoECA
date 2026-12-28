#!/usr/bin/env python3
"""Prepare images, verify frozen configurations, and write PSNR reports."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile

from config import unit_policy
from config.pipeline import PEAK_SQUARED, check_frozen, read_json, sha256, write_json
from verify.comparison_images import save_comparison
from verify.excel_report import export_psnr_workbook


def project(bounds, grid, width, height):
    if (grid, width, height) != (320, 320, 320):
        raise ValueError('Resize inputs offline to 320x320 before verification')
    return bounds


def prepare_images(args):
    from PIL import Image
    source = args.source.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError('Image output must be separate from the source directory')
    inputs = [source/f'{n}.jpg' for n in range(args.start, args.start+args.count)]
    if args.start < 1 or args.count < 1 or not all(p.is_file() for p in inputs):
        raise ValueError('Invalid image range or missing numbered JPG input')
    output.mkdir(parents=True, exist_ok=False)
    records = []
    for path in inputs:
        with Image.open(path) as image:
            original_size = image.size
            image.convert('RGB').resize((320, 320), Image.Resampling.BILINEAR).save(output/path.name)
        records.append(dict(image=path.name, original_size=original_size, source_sha256=sha256(path),
                            prepared_sha256=sha256(output/path.name)))
    write_json(output/'images.json', dict(start=args.start, count=args.count, grid=320,
                                          resize='RGB bilinear stretch, JPEG defaults', images=records))
    print(f'Prepared {len(inputs)} images: {output}')


def evaluate(args):
    import numpy as np
    from PIL import Image

    config = check_frozen(read_json(args.config))
    schema = config['schema']
    grid, bounds = config['grid'], config['bbox_half_open']
    selected = config['input_circuits']
    applications = args.apps or list(selected)
    if len(set(applications)) != len(applications) or any(app not in selected for app in applications):
        raise ValueError("--apps must name unique circuits present in the frozen configuration")
    policy = config.get('unit_policy', {})
    changed_baselines = policy.get('changed_baselines', False)
    study = changed_baselines
    if study:
        if schema != 5 or grid != 320:
            raise ValueError('A baseline study requires a fixed 320x320 schema-4 freeze')
        if changed_baselines:
            if set(config['study']['applications']) != set(selected):
                raise ValueError('Changed baseline metadata must cover every frozen application')
        for choice in config['circuits'].values():
            if choice['exact_nodes'] or choice['unit_replacements']:
                unit_policy.study_control(choice)
    image_dir = args.images.expanduser().resolve()
    output = args.output.resolve()
    if output.is_relative_to(image_dir) or image_dir.is_relative_to(output):
        raise ValueError("Output and input image directories must be separate")
    if not args.binary.is_file():
        raise ValueError(f"Missing compiled verifier: {args.binary}")
    if schema == 5:
        capability = subprocess.run([str(args.binary.resolve()), '--capabilities'], capture_output=True, text=True)
        try:
            features = json.loads(capability.stdout)
            needs_multiply = any(op['op']=='mul' for name in applications
                                 for op in selected[name]['ir']['operations'])
            supported = (capability.returncode == 0 and features.get('circuit_ir') == 1
                         and features.get('approximate_replacements') == 1
                         and (not needs_multiply or features.get('integer_multiply') == 1))
        except (ValueError, AttributeError):
            supported = False
        if not supported:
            raise ValueError('Rebuild the native verifier for required IR features: cmake --build build -j 4')
    if args.start < 1 or args.count < 1:
        raise ValueError("Invalid image range or example count")
    inputs = [image_dir/f"{index}.jpg" for index in range(args.start, args.start+args.count)]
    for path in inputs:
        if not path.is_file():
            raise ValueError(f"Missing input image: {path}")
    output.mkdir(parents=True, exist_ok=False)
    comparisons = output/"comparisons"
    comparisons.mkdir()
    if study:
        flip_comparisons = output/'flip_only_comparisons'
        flip_comparisons.mkdir()
    rows = []
    failures = []
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        scratch = Path(scratch)
        profile_paths = {}
        if schema == 5:
            for name in applications:
                profile_paths[name] = scratch/f"{name}.json"
                write_json(profile_paths[name], selected[name])
        for index, path in enumerate(inputs):
            try:
                with Image.open(path) as image:
                    width, height = image.size
            except (OSError, ValueError) as error:
                for app in applications:
                    rows.append(dict(image=path.name, application=app, mode=config["circuits"][app]["mode"],
                                     status="failed", global_pass=False, roi_decreased=False,
                                     roi_decreased_vs_compensated=False))
                    failures.append(dict(image=path.name, application=app, error=str(error)))
                continue
            box = project(bounds, grid, width, height)
            left, top, right, bottom = box
            area, total = (right-left)*(bottom-top), width*height
            for app in applications:
                plan = config["circuits"][app]
                row = dict(image=path.name, application=app, mode=plan["mode"],
                           left=left, top=top, right=right, bottom=bottom,
                           status="failed", global_pass=False, roi_decreased=False,
                           roi_decreased_vs_compensated=False)
                rows.append(row)
                try:
                    fits = unit_policy.configuration_mse(selected[app], plan, width, height, box) <= PEAK_SQUARED/1000
                    if study and (width, height) != (grid, grid):
                        raise ValueError('The compensation study requires fixed 320x320 inputs')
                    if area == 0 or not fits:
                        raise ValueError("Projected rectangle is empty or exceeds the frozen error budget")
                    destination = scratch
                    extra = ["--circuit", str(profile_paths[app])] if schema == 5 else []
                    replacements = [str(g) for g in plan["exact_nodes"]]
                    replacements.extend(f"{entry['node']}={entry['unit']}" for entry in plan.get("unit_replacements", []))
                    subprocess.run([str(args.binary.resolve()), selected[app]["application"], str(path), str(destination),
                                    *map(str, box), str(plan["node"]), str(plan["bit"]),
                                    *replacements, *extra], check=True, capture_output=True, text=True)
                    def pixels(name):
                        with Image.open(destination/f"{name}.png") as im:
                            return np.asarray(im, dtype=np.int32)
                    reference = pixels("exact")
                    mask = np.zeros((height, width), dtype=bool)
                    mask[top:bottom, left:right] = True
                    compensated = pixels("compensated")
                    errors = {}
                    for name in ("baseline", "compensated", "processed"):
                        result = compensated if name == "compensated" else pixels(name)
                        if result.shape != (height, width) or reference.shape != result.shape:
                            raise ValueError("Verifier returned an unexpected image size")
                        delta = result-reference
                        squares = delta**2
                        errors[name] = (int(squares.sum()), int(squares[mask].sum()))
                        for label, sse, count in (("global", errors[name][0], total),
                                                  ("roi", errors[name][1], area),
                                                  ("background", errors[name][0]-errors[name][1], total-area)):
                            row[f"{name}_{label}_psnr"] = ("" if not count else "inf" if not sse
                                                          else 10*math.log10(PEAK_SQUARED*count/sse))
                        if name == "processed" and (
                            np.any(np.abs(delta[mask]) > plan["inside_error_bound"]) or
                            np.any(np.abs(delta[~mask]) > plan["outside_error_bound"]) or
                            np.any(result[~mask] != compensated[~mask])
                        ):
                            raise ValueError("Observed error exceeds its bound or the disturbance leaks outside ROI")
                        if name == "processed" and schema == 5 and errors[name][0]/total > unit_policy.configuration_mse(
                            selected[app], plan, width, height, box
                        ):
                            raise ValueError("Observed MSE exceeds the frozen frame certificate")
                    filename = f"{app}_{int(path.stem):04d}.png"
                    save_comparison(destination, comparisons/filename, row)
                    if study:
                        baseline = pixels('baseline')
                        if replacements:
                            subprocess.run([str(args.binary.resolve()), selected[app]["application"],
                                            str(path), str(destination), *map(str, box),
                                            str(plan['node']), str(plan['bit']), *extra],
                                           check=True, capture_output=True, text=True)
                        flip_only = pixels('processed')
                        if (flip_only.shape != reference.shape or np.any(pixels('baseline') != baseline)
                                or np.any(pixels('exact') != reference)
                                or np.any(flip_only[~mask] != baseline[~mask])):
                            raise ValueError('Flip-only control differs outside the ROI or changed the reference')
                        squared = (flip_only-reference)**2
                        global_sse, roi_sse = int(squared.sum()), int(squared[mask].sum())
                        row.update(
                            flip_only_global_psnr=10*math.log10(PEAK_SQUARED*total/global_sse)
                            if global_sse else 'inf',
                            flip_only_roi_psnr=10*math.log10(PEAK_SQUARED*area/roi_sse)
                            if roi_sse else 'inf',
                            baseline_global_pass=1000*errors['baseline'][0] <= PEAK_SQUARED*total,
                            flip_only_global_pass=1000*global_sse <= PEAK_SQUARED*total,
                            flip_only_roi_decreased=roi_sse > errors['baseline'][1],
                        )
                        flip_record = row | {
                            'processed_global_psnr': row['flip_only_global_psnr'],
                            'processed_roi_psnr': row['flip_only_roi_psnr'],
                        }
                        save_comparison(destination, flip_comparisons/filename, flip_record,
                                        processed_label='Processed (flip only)')
                    row.update(status="completed", global_pass=1000*errors["processed"][0] <= PEAK_SQUARED*total,
                               roi_decreased=errors["processed"][1] > errors["baseline"][1],
                               roi_decreased_vs_compensated=errors["processed"][1] > errors["compensated"][1])
                except (ValueError, OSError, subprocess.CalledProcessError) as error:
                    message = (error.stderr or str(error)).strip() if isinstance(error, subprocess.CalledProcessError) else str(error)
                    failures.append(dict(image=path.name, application=app, error=message))
            print(f"Verified {index+1}/{len(inputs)}: {path.name}", flush=True)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with (output/"images.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        app: dict(images=len(inputs), completed=sum(r["status"] == "completed" for r in rows if r["application"] == app),
                  global_pass=sum(r["global_pass"] for r in rows if r["application"] == app),
                  roi_decreased=sum(r["roi_decreased"] for r in rows if r["application"] == app),
                  joint_pass=sum(r["global_pass"] and r["roi_decreased"]
                                 for r in rows if r["application"] == app),
                  roi_decreased_vs_compensated=sum(r["roi_decreased_vs_compensated"] for r in rows if r["application"] == app))
        for app in applications
    }
    report_summary = dict(config_sha256=sha256(args.config), binary_sha256=sha256(args.binary),
                          applications=summary, failures=failures)
    if study:
        def study_counts(app):
            complete = [r for r in rows if r['application'] == app and r['status'] == 'completed']
            return dict(processed_mse_bound=config['circuits'][app]['global_mse_bound'],
                        baseline_global_pass=sum(r['baseline_global_pass'] for r in complete),
                        flip_only_global_pass=sum(r['flip_only_global_pass'] for r in complete),
                        flip_only_roi_decreased=sum(r['flip_only_roi_decreased'] for r in complete),
                        restored_global_pass=sum(not r['flip_only_global_pass'] and r['global_pass']
                                                 for r in complete))

        if changed_baselines:
            def measured_psnr(app):
                completed = [row for row in rows if row['application'] == app and row['status'] == 'completed']
                metrics = {}
                for version in ('baseline', 'flip_only', 'processed'):
                    for region in ('global', 'roi'):
                        key = f'{version}_{region}_psnr'
                        values = [float(row[key]) for row in completed]
                        mean = math.fsum(values)/len(values) if values else None
                        minimum = min(values) if values else None
                        metrics[key] = dict(mean='inf' if mean == math.inf else mean,
                                            minimum='inf' if minimum == math.inf else minimum)
                return metrics

            report_summary['compensation_study'] = config['study'] | {
                'applications': {app: config['study']['applications'][app] | study_counts(app) | {
                    'measured_psnr': measured_psnr(app)
                } for app in applications},
            }
    write_json(output/"summary.json", report_summary)
    report = export_psnr_workbook(rows, output/"psnr_results.xlsx")
    print(json.dumps(summary, indent=2))
    print(f"Excel report: {report}")
    print(f"Comparison images: {comparisons}")
    if study:
        print(f"Flip-only comparison images: {flip_comparisons}")
        print(json.dumps(report_summary['compensation_study'], indent=2))
    return 1 if failures or any(not r["global_pass"] for r in rows) else 0
