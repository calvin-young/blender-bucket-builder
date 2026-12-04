# SPDX-License-Identifier: GPL-3.0-or-later
"""The layer-density picture (pack/plot.py): which layers are dense (#64), the targets in range.

    python3 tests/test_pack_plot.py
"""

import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'bucket_builder'))
from pack import plot  # noqa: E402


def report(d):
    r = types.SimpleNamespace(band=1.0, bottom=0.0, area=1.0, parts=[])
    r.layer_density = np.asarray(d, float)
    r.height = float(len(d))
    return r


def main():
    rng = np.random.default_rng(1)
    calm = report(np.r_[rng.uniform(0.03, 0.06, 150), [0.09, 0.095]])
    spiky = report(np.r_[np.full(5, 0.16), rng.uniform(0.03, 0.06, 150)])
    # over the target: the target is the rule
    assert plot.dense_rule(spiky, 0.10) == (0.10, 'target'), plot.dense_rule(spiky, 0.10)
    # no layer over the target: the softer mean + 1.5 sigma
    t, rule = plot.dense_rule(calm, 0.10)
    st = plot.layer_stats(calm)
    assert rule == 'spread' and abs(t - (st['mean'] + plot.OUTLIER * st['std'])) < 1e-12, (t, rule)
    assert plot.dense_rule(calm, None)[1] == 'spread'
    assert plot.dense_rule(report(np.full(20, 0.05)), 0.10) == (None, None)
    # the picture: targets in range, dense dots in the warning color, square and premultiplied
    img = plot.profile_pixels(spiky, 220, targets=[(0.10, '10 %'), (0.20, '20 %')], dense_target=0.10)
    assert img.shape == (220, 220, 4) and img.dtype == np.float32
    assert np.all(img[..., :3] <= img[..., 3:] + 1e-6)
    hit = np.all(np.abs(img[..., :3] / np.maximum(img[..., 3:], 1e-6) - plot.DENSE) < 0.02, axis=-1)
    assert hit.sum() >= 5, hit.sum()
    viol = np.all(np.abs(img[..., :3] / np.maximum(img[..., 3:], 1e-6) - plot.TARGET_COLORS[1]) < 0.05, axis=-1)
    assert viol.sum() > 20, 'the 20 % line is not drawn'
    # parts reaching above the volume: the profile is shorter than the packed height (#66)
    over = report(np.r_[np.full(5, 0.16), rng.uniform(0.03, 0.06, 100)])
    over.height = 112.0
    assert plot.profile_pixels(over, 220, selected={'x'}, dense_target=0.10) is not None
    plot.dense_bands(over)
    # too small to draw: None, not an error
    assert plot.profile_pixels(spiky, 40) is None
    print('ALL OK')


if __name__ == '__main__':
    main()
