"""Refit the original two four-channel LDAs on verified DB2 S1–10 E1 MAT files.
Offline reference only. The output is not an importable MyoControl package.
Use Python >=3.11 with NumPy and SciPy. No downloads or device data.
"""
import argparse, csv, hashlib, io, json, sys
from pathlib import Path
import numpy as np
import scipy
from scipy.io import loadmat
from scipy.signal import resample_poly
from verify_pilot import CLASSES, features, quiet_reference

HERE = Path(__file__).resolve().parent
PINS = {
    'pilot_sources.csv': '2956cca5d1acca91e7fc4213ea3f2c5d1a14a40afe3e99d744087b137cd6cef2',
    'pilot_intervals.csv': '030ca20900a498fa46c5d23e88849d59e92af68b332f7ecd86d25d2850bead57',
}
CHANNELS = [8, 9, 0, 4]   # zero-based DB2 columns; preserve this exact order


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def manifest(name):
    data = (HERE / name).read_bytes()
    require(hashlib.sha256(data).hexdigest() == PINS[name], 'Unexpected manifest: ' + name)
    return list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))


def participant(root, source, intervals):
    subject = int(source['subject'])
    paths = [p for p in root.rglob(source['file']) if p.is_file()]
    require(len(paths) == 1, 'Expected exactly one ' + source['file'])
    with paths[0].open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == source['SHA256'], 'MAT hash mismatch: ' + source['file'])
        f.seek(0)
        data = loadmat(f, variable_names=['emg', 'subject', 'exercise', 'restimulus', 'rerepetition'])
    x = data['emg']
    y, r = data['restimulus'].ravel(), data['rerepetition'].ravel()
    require(data['subject'].item() == subject and data['exercise'].item() == 1, 'Wrong subject/exercise')
    require(x.shape == (int(source['emg_rows']), 12) and len(x) == len(y) == len(r)
            and np.isfinite(x).all(), 'Bad DB2 signal')
    blocks = {}
    for row in intervals:
        if int(row['subject']) != subject:
            continue
        a, b = int(row['start_sample_2000Hz']), int(row['stop_exclusive'])
        code, rep = int(row['code']), int(row['rep'])
        require((y[a:b] == code).all() and (r[a:b] == rep).all(), 'Label mismatch')
        if code == 0:
            require(y[b] == 5 and r[b] == rep, 'Not the rest preceding movement 5')
        # Polyphase filtering is independent per channel. Select only our four inputs.
        z = resample_poly(x[a:b, CHANNELS].astype(np.float64), 1, 2, axis=0)[500:-500]
        require(len(z) == int(row['after_trim_n']) and len(z) >= 900, 'Unexpected interval size')
        offset = (len(z) - 900) // 2
        blocks[rep, row['gesture']] = z[offset:offset+900]
    require(set(blocks) == {(i, c) for i in range(1, 7) for c in CLASSES}, 'Incomplete participant')
    return blocks


def fit(lda, subjects):
    rows, labels = {'H': [], 'G': []}, {'H': [], 'G': []}
    for blocks in subjects:
        ref = quiet_reference(blocks[1, 'rest'])
        for rep in range(1, 7):
            for name in CLASSES:
                h, g = features(blocks[rep, name], ref)
                for key, matrix in [('H', h), ('G', g)]:
                    if key == 'G' and rep == 1:
                        continue
                    rows[key].append(matrix)
                    labels[key].extend([name] * len(matrix))
    models = {}
    for key, shape in [('H', (1440, 20)), ('G', (1200, 4))]:
        matrix = np.vstack(rows[key])
        require(matrix.shape == shape and np.isfinite(matrix).all(), 'Training matrix mismatch')
        stats = lda.sufficient_statistics(matrix, labels[key], classes=list(CLASSES))
        models[key] = lda.model_from_statistics(stats, {'offline_branch': key, 'channels': 4})
    return models


def compare(models):
    # Isolated post-fit check. No fitting, selection or weight replacement here.
    report = {}
    for key, name in [('H', 'offline_db2_4ch.json'), ('G', 'offline_level_4ch.json')]:
        path = HERE / name
        if not path.is_file():
            report[key] = {'status': 'reference absent'}
            continue
        ref = json.loads(path.read_text(encoding='utf-8'))
        matches = ref['classes'] == models[key]['classes']
        errors = {}
        for field in ('coefficients', 'intercepts'):
            a, b = np.asarray(models[key][field]), np.asarray(ref[field])
            matches = matches and a.shape == b.shape and np.allclose(a, b, atol=1e-9, rtol=1e-9)
            errors[field] = float(np.abs(a-b).max()) if a.shape == b.shape else None
        report[key] = {'status': 'match' if matches else 'different', 'max_abs_error': errors}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('repo', 'db2', 'out'):
        parser.add_argument('--' + key, required=True, type=Path)
    args = parser.parse_args()
    require(not args.out.exists(), 'Choose a new output directory')
    runtime = (args.repo / 'local-runtime').resolve(strict=True)
    sys.path.insert(0, str(runtime))
    from myocontrol_runtime.research import lda
    require(Path(lda.__file__).resolve().is_relative_to(runtime), 'Unexpected MyoControl source')
    sources, intervals = manifest('pilot_sources.csv'), manifest('pilot_intervals.csv')
    models = fit(lda, (participant(args.db2, row, intervals) for row in sources))
    result = dict(scope='offline training reference only', source='DB2 E1 S1-S10', manifests_sha256=PINS,
                  mat_sha256={s['file']: s['SHA256'] for s in sources}, db2_channels_zero_based=CHANNELS,
                  resampling_hz=[2000, 1000], trim_each_ms=500, core_ms=900, window_ms=200, step_ms=100,
                  H='common RMS, channel-major MAV/RMS/WL/ZC/SSC, reps 1-6',
                  G='log relative RMS, rest rep 1 per subject as anchor, fit on reps 2-6',
                  numpy=np.__version__, scipy=scipy.__version__, models=models, comparison=compare(models))
    result['code_sha256'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in (Path(__file__), HERE / 'verify_pilot.py', Path(lda.__file__))}
    text = json.dumps(result, indent=2, allow_nan=False)
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'pilot_fit.json').open('x', encoding='utf-8') as f:
        f.write(text + '\n')
    print(json.dumps(result['comparison'], indent=2))
