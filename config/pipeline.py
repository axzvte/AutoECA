#!/usr/bin/env python3
"""Freeze certified error-injection and compensation configurations."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from config import circuit_ir, circuit_sources, unit_policy
from config.roi_input import load_roi_rectangle

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets'
APPS = ('gaussian7_mixed_approx', 'sobel7_mixed_approx', 'dct_shared', 'dwt97_shared',
        'fir7', 'fft8', 'fir16', 'conv3', 'matmul2')
PEAK_SQUARED = 255**2


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write('\n')


def source_identity():
    paths = set()
    for directory, patterns in (
        (ROOT/'config', ('*.py',)),
        (ASSETS/'native/app', ('*.hpp', '*.cpp')),
        (ASSETS/'native/include', ('*.hpp',)),
        (ASSETS/'native/src', ('*.cpp',)),
        (ASSETS/'kernels', ('*.h', '*.c')),
        (ASSETS/'units/evoapproxlib', ('*.c',)),
    ):
        for pattern in patterns:
            paths.update(directory.rglob(pattern))
    paths.update(ASSETS/'units'/name for name in ('unit_error_bounds.json', 'nangate45_unit_costs.json'))
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(
        path.read_text(encoding='utf-8').encode('utf-8')).hexdigest() for path in sorted(paths)}


def checked_sources():
    sources = source_identity()
    for relative, digest in read_json(ASSETS/'units/arithmetic_sources.json').items():
        if sources.get(relative) != digest:
            raise ValueError(f'Arithmetic source changed and requires a model review: {relative}')
    return sources


def unit_bounds():
    document = read_json(ASSETS/'units/unit_error_bounds.json')
    for relative, digest in document['sources'].items():
        actual = hashlib.sha256((ROOT/relative).read_text(encoding='utf-8').encode()).hexdigest()
        if actual != digest:
            raise ValueError(f'Re-audit the signed adder error bounds after changing {relative}')
    return document['units']


def profile_digest(selected):
    canonical = json.dumps(selected, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def decisions(plan):
    return {key: value for key, value in plan.items() if key not in ('source_coord', 'call_stack')}


def next_error_grade(profile, bounds):
    """Keep the approved one-group next-WCE-grade baseline change."""
    wce = {unit: circuit_ir._unit_bound(unit, bounds)[2] for unit in circuit_ir.UNITS-{'exact'}}
    selected = min((entry for entry in profile['baseline'] if entry['unit'] != 'exact'),
                   key=lambda entry: (wce[entry['unit']], entry['node']))
    old = selected['unit']
    higher = [unit for unit in wce if wce[unit] > wce[old]]
    if not higher:
        raise ValueError(f"{profile['name']}: no higher-error approximate unit")
    new = min(higher, key=lambda unit: (wce[unit], unit))
    return dict(node=selected['node'], previous_unit=old, unit=new,
                previous_wce=wce[old], wce=wce[new])


def plan_profiles(selected, area, total, min_bit, max_evaluations, max_candidates, *,
                  policy, grid, box):
    bounds = unit_bounds()
    floors = policy.get('minimum_roi_flip_mse_by_app', {})
    allowed = policy.get('flip_groups', {})
    if (set(floors) | set(allowed)) - selected.keys():
        raise ValueError('Policy entries must name frozen circuits')
    result = {}
    for name, profile in selected.items():
        defined = {entry['node'] for entry in profile['baseline']}
        if name in allowed and (not allowed[name] or not set(allowed[name]) <= defined):
            raise ValueError(f'{name}: invalid hardware flip groups')
        choice = unit_policy.plan(
            profile, bounds, policy['costs'], grid, box, min_bit, max_evaluations, max_candidates,
            allowed_flip_groups=allowed.get(name), minimum_roi_flip_mse=floors.get(name, 0))
        operation = next(op for op in profile['ir']['operations'] if op['id'] == choice['node'])
        choice.update(unit_node=operation['unit_node'], source_coord=operation.get('source_coord'),
                      call_stack=operation.get('call_stack', []))
        result[name] = choice
    return result


def check_frozen(config):
    if config.get('schema') != 5 or config.get('grid') != 320:
        raise ValueError('Use a newly frozen schema-5 configuration for fixed 320x320 inputs')
    if config['sources'] != checked_sources():
        raise ValueError('Frozen configuration belongs to a different source revision. Freeze again.')
    box = config['bbox_half_open']
    if (len(box) != 4 or any(type(v) is not int for v in box)
            or not 0 <= box[0] < box[2] <= 320 or not 0 <= box[1] < box[3] <= 320):
        raise ValueError('Invalid fixed ROI')
    if 'roi_source' in config:
        source = config['roi_source']
        if (source.get('selection') != 'bounding_rectangle' or source.get('bbox_half_open') != box
                or source.get('grid') != config['grid']
                or source.get('frequency_percent') != config['frequency_percent']
                or source.get('images') != config['roi_images']):
            raise ValueError('Frozen ROI source metadata differs from the selected rectangle')
    selected = config['input_circuits']
    if not selected or profile_digest(selected) != config['input_circuits_sha256']:
        raise ValueError('Frozen input circuits changed')
    for name, profile in selected.items():
        circuit_ir.validate_profile(profile)
        if profile['name'] != name:
            raise ValueError('Circuit name differs from its key')
    area = (box[2]-box[0])*(box[3]-box[1])
    expected = plan_profiles(
        selected, area, 320**2, config['min_bit'], config['max_evaluations'], config['max_candidates'],
        policy=config['unit_policy'], grid=320, box=box)
    if {n: decisions(p) for n, p in expected.items()} != {
        n: decisions(p) for n, p in config['circuits'].items()
    }:
        raise ValueError('Frozen decisions differ from the current selector')
    return config


def freeze(args):
    from config import circuit_energy

    roi_source = load_roi_rectangle(args.roi_run, args.threshold)
    box = roi_source['bbox_half_open']
    print(f"ROI {roi_source['method']} at {args.threshold}%: box={box}, "
          f"rectangle area={100 * roi_source['rectangle_area_fraction']:.4f}%", flush=True)
    paths = args.circuit or [ASSETS/f'applications/{name}.json' for name in APPS]
    loaded = [circuit_sources.load_profile(path) for path in paths]
    selected = {profile['name']: profile for profile in loaded}
    if len(selected) != len(loaded):
        raise ValueError('Circuit names must be unique')
    policy = dict(costs=read_json(ASSETS/'units/nangate45_unit_costs.json'), baseline_first=True,
                  signed_output=True, flip_groups={})
    if 'dwt97_shared' in selected:
        policy['flip_groups']['dwt97_shared'] = list(range(64, 72))
    records = {}
    if args.baseline == 'changed':
        if args.reference is None:
            raise ValueError('Changed baselines require the original frozen configuration via --reference')
        reference = check_frozen(read_json(args.reference))
        if reference['baseline_family'] != 'original' or reference['bbox_half_open'] != box:
            raise ValueError('Use the original baseline freeze with the same ROI')
        if reference.get('roi_source') != roi_source:
            raise ValueError('Original and changed baselines must use the same ROI source and threshold')
        if reference['input_circuits'] != selected:
            raise ValueError('Original circuit descriptors changed between the two baseline families')
        policy['changed_baselines'] = True
        policy['minimum_roi_flip_mse_by_app'] = {
            name: reference['circuits'][name]['estimated_roi_flip_mse'] for name in selected
        }
        for name, profile in list(selected.items()):
            change = next_error_grade(profile, unit_bounds())
            selected[name] = unit_policy.with_units(profile, [dict(node=change['node'], unit=change['unit'])])
            records[name] = dict(baseline_change=change)
    area = (box[2]-box[0])*(box[3]-box[1])
    for name, profile in selected.items():
        mse = unit_policy.unflipped_mse(profile, unit_bounds(), 320, box, circuit_energy.prepare(profile))
        if mse is None or mse > unit_policy.FRAME_MSE_LIMIT:
            raise ValueError(f'{name}: the baseline itself has no 30 dB certificate')
        records.setdefault(name, {})['baseline_mse_bound'] = mse
    plans = plan_profiles(selected, area, 320**2, args.min_bit, args.max_evaluations,
                          args.max_candidates, policy=policy, grid=320, box=box)
    for name, plan in plans.items():
        compensated = bool(plan['exact_nodes'] or plan['unit_replacements'])
        flip_mse = unit_policy.study_control(plan)['mse_bound'] if compensated else plan['global_mse_bound']
        records[name].update(status='compensated' if compensated else 'zero_replacement',
                             node=plan['node'], bit=plan['bit'], exact_nodes=plan['exact_nodes'],
                             unit_replacements=plan['unit_replacements'],
                             flip_only_mse_bound=flip_mse, processed_mse_bound=plan['global_mse_bound'])
    config = dict(
        schema=5, baseline_family=args.baseline, grid=320, bbox_half_open=box,
        frequency_percent=args.threshold, roi_images=roi_source['images'], roi_source=roi_source,
        roi_run_sha256=roi_source['sha256']['rectangles.json'], min_bit=args.min_bit,
        max_evaluations=args.max_evaluations, max_candidates=args.max_candidates,
        sources=checked_sources(), input_circuits=selected, input_circuits_sha256=profile_digest(selected),
        circuits=plans, unit_policy=policy,
        study=dict(applications=records, reference_sha256=sha256(args.reference) if args.reference else None))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, config)
    for name, plan in plans.items():
        lower = 10*math.log10(PEAK_SQUARED/plan['global_mse_bound'])
        print(f"{name}: {plan['node']} bit {plan['bit']}, replacements {plan['unit_replacements']}, "
              f"exact {plan['exact_nodes']}, PSNR lower bound {lower:.2f} dB", flush=True)


def encode(args):
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, circuit_sources.load_profile(args.interface))
