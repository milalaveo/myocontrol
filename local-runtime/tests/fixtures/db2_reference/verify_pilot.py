"""NumPy reference for the two four-channel LDA branches and their cascade.
Uses the original, frozen S1–S10 weights. This file is an offline test oracle.
It is not a MyoControl package, a training job, or a hardware driver.
"""
from pathlib import Path
import argparse
import hashlib
import json
import numpy as np

HERE = Path(__file__).resolve().parent
CLASSES = ('rest', 'fist', 'finger_spread')
SIZE, STEP, FLOOR = 200, 100, 1e-12


def read_weights(filename, width):
    model = json.loads((HERE / filename).read_text(encoding="utf-8"))
    w = np.asarray(model['coefficients'], dtype=np.float64)
    b = np.asarray(model['intercepts'], dtype=np.float64)
    if (tuple(model['classes']) != CLASSES or w.shape != (3, width) or b.shape != (3,)
            or not np.isfinite(w).all() or not np.isfinite(b).all()):
        raise ValueError('Check pilot coefficient dimensions, classes and finiteness')
    return w, b


def windows(samples):
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim != 2 or x.shape[1] != 4 or len(x) < SIZE or not np.isfinite(x).all():
        raise ValueError('Expected finite N x 4, N >= 200')
    return np.lib.stride_tricks.sliding_window_view(x, SIZE, axis=0)[::STEP].transpose(0, 2, 1)


def quiet_reference(quiet):
    if len(quiet) < 900:
        raise ValueError('Too little reference data')
    ref = np.median(windows(quiet).std(axis=1, ddof=0), axis=0)
    if not np.all(np.isfinite(ref) & (ref > FLOOR)):
        raise ValueError('Invalid quiet reference')
    return ref


def features(samples, reference):
    ref = np.asarray(reference, dtype=np.float64)
    if ref.shape != (4,) or not np.all(np.isfinite(ref) & (ref > FLOOR)):
        raise ValueError('Invalid quiet reference')
    w = windows(samples)
    u = w - w.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean(u ** 2, axis=1))
    if (rms <= FLOOR).any():
        raise ValueError('Flat channels are invalid for this offline comparison')
    g = np.log(np.maximum(rms / ref, 1e-6))
    v = u / np.sqrt(np.mean(u ** 2, axis=(1, 2), keepdims=True))
    d = np.diff(v, axis=1)
    h = np.stack([
        np.mean(np.abs(v), axis=1),
        np.sqrt(np.mean(v ** 2, axis=1)),
        np.abs(d).sum(axis=1),
        (v[:, 1:] * v[:, :-1] < 0).sum(axis=1),
        (d[:, 1:] * d[:, :-1] < 0).sum(axis=1)
    ], axis=2).reshape(len(w), 20)
    return h, g


def compute(samples, quiet):
    ref = quiet_reference(quiet)
    h, g = features(samples, ref)
    wh, bh = read_weights('offline_db2_4ch.json', 20)
    wg, bg = read_weights('offline_level_4ch.json', 4)
    sh, sg = h @ wh.T + bh, g @ wg.T + bg
    # Argmax specifies the first maximum. The fixed class order is checked above.
    labels_h, labels_g = sh.argmax(1), sg.argmax(1)
    cascade = np.where(labels_g == 0, 0, 1 + sh[:, 1:].argmax(1))
    return dict(reference=ref, h=h, g=g, scores_h=sh, scores_g=sg,
                labels_h=labels_h, labels_g=labels_g, labels_c=cascade)


def fixture():
    # Deterministic generated input. No user's samples, intended labels or RNG.
    def wave(length, scale, shift):
        t = np.arange(length, dtype=np.int64)[:, None] + shift
        ch = np.arange(4)[None, :]
        return 512 + (((t * (13 + ch * 4) + (t // (3 + ch)) * 7 + ch * 3) % 17) - 8) * scale
    quiet = wave(10000, np.array([1, 2, 1, 2]), 7)
    levels = [[1, 2, 1, 2], [6, 3, 1, 2], [4, 8, 8, 9], [1, 2, 1, 2]]
    return np.concatenate([wave(900, np.array(s), 31 * i) for i, s in enumerate(levels)]), quiet


def check_fixture():
    expected = json.loads((HERE / 'expected_fixture.json').read_text(encoding='utf-8'))
    signal, quiet = fixture()
    result = compute(signal, quiet)
    if set(expected) != set(result):
        raise ValueError('Unexpected fixture keys')
    for key, actual in result.items():
        if key.startswith('labels_'):
            np.testing.assert_array_equal(actual, expected[key])
        else:
            np.testing.assert_allclose(actual, expected[key], rtol=1e-9, atol=1e-9)
    print('PASS: generated arrays, 4 channels, 35 windows. Indices 0=rest, 1=fist, 2=finger_spread.')


def check_private_file(path):
    # This switch is exclusively for the identified 20 s historical development trace.
    # It must never be used to select a reference inside an evaluation or live capture.
    buf = path.read_bytes()
    if hashlib.sha256(buf).hexdigest() != '75ee93d7e517027bcbbd016a05a54c0cb1ce4e2ade8722778729263ea411097f':
        raise ValueError('The private regression check expects the original ref-signal.json bytes.')
    item = json.loads(buf)
    x = np.asarray(item['samples'], dtype=np.float64)
    if x.shape != (20000, 4) or item['channel_map'] != [0, 1, 2, 3] or item['sample_rate_hz'] != 1000:
        raise ValueError('Wrong trace')
    result = compute(x, x[500:4500])
    expected = {'labels_h': [0, 37, 0, 39], 'labels_g': [39, 7, 19, 9], 'labels_c': [39, 36, 19, 39]}
    print('Historical smoke check only. Comparison with scheduled gestures, no ground truth.')
    for key, counts in expected.items():
        y = result[key]
        measured = [int(np.sum(y[i:j] == label)) for i, j, label in
                    [(5, 44, 0), (55, 94, 1), (125, 144, 0), (155, 194, 2)]]
        np.testing.assert_array_equal(measured, counts)
        print(key, measured, 'out of [39, 39, 19, 39]')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot-signal', type=Path, help='Optional, exact original historical 20 s JSON only')
    args = parser.parse_args()
    check_fixture()
    if args.pilot_signal:
        check_private_file(args.pilot_signal)
