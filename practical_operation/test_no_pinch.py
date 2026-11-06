"""Offline pinch-policy regression and synthetic timing comparison. No device I/O."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
import numpy as np
from fixed_retarget_constrained import Retarget
from test_constrained import packet, geometry

ROOT = Path(__file__).resolve().parent

def make(path, cfg, enabled):
    cfg = copy.deepcopy(cfg)
    cfg['thumb_ik']['j2_offset_deg'] = 0.0
    cfg['thumb_ik']['j2_gain'] = 1.0  # Isolate pinch policy.
    cfg['thumb_ik']['model_file'] = str((ROOT/cfg['thumb_ik']['model_file']).resolve())
    if enabled is None:
        cfg['thumb_ik'].pop('pinch_enabled', None)
    else:
        cfg['thumb_ik']['pinch_enabled'] = enabled
    path.write_text(json.dumps(cfg))
    return Retarget(path)

def main():
    cfg = json.loads((ROOT/'right_hand_constrained.json').read_text(encoding='utf-8-sig'))
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)/'config.json'
        off = make(p, cfg, False); on = make(p, cfg, True); legacy = make(p, cfg, None)
        g = geometry(packet(), cfg['glove_id']); values = np.zeros(20)
        g['tips']['index'] = g['tips']['thumb'] + np.array([.005, 0, 0])
        command = off.direct(values)
        expected = off.model.origin + off.model.thumb_length/g['thumb_length']*off.mult*(g['basis'].T@(g['tips']['thumb']-g['origin']))
        with patch.object(off.model, 'tips', side_effect=AssertionError('No full-hand FK in free target')):
            target, report = off.make_target(g, command)
            assert np.allclose(target, expected, atol=1e-14)
            assert report['pinch_weight'] == 0 and report['pinch_finger'] is None
            assert report['pinch_enabled'] is False
            cmd, report = off.solve(g, values)
        assert np.all(cmd >= np.rad2deg(off.lo)-1e-7) and np.all(cmd <= np.rad2deg(off.hi)+1e-7)
        # Neighbour tip motion and other-finger command changes cannot move free target.
        for name in ('index', 'middle', 'ring'):
            moved = copy.deepcopy(g); moved['tips'][name] = g['tips']['thumb']+.001
            t, _ = off.make_target(moved, off.direct(np.full(20, 80.)))
            np.testing.assert_allclose(t, expected, atol=1e-14)
        t_on, r_on = on.make_target(g, command)
        t_legacy, r_legacy = legacy.make_target(g, command)
        assert r_on['pinch_weight'] == 1 and np.linalg.norm(t_on-expected) > .001
        np.testing.assert_array_equal(t_on, t_legacy)
        assert r_on == r_legacy
        q_on, _ = on.solve(g, values); q_legacy, _ = legacy.solve(g, values)
        np.testing.assert_array_equal(q_on, q_legacy)
        for bad in ('false', 0, 1):
            try: make(p, cfg, bad)
            except ValueError: pass
            else: raise AssertionError('Invalid bool accepted')
        # Timing is synthetic/local, not an estimate of physical control frequency.
        results = {}
        for name, obj in [('enabled', on), ('disabled', off)]:
            target_ms = []; solve_ms = []; nfev = []
            for i in range(120):
                sample = copy.deepcopy(g)
                sample['tips']['thumb'] += np.array([.005*np.sin(i/10), .003*np.cos(i/10), 0])
                start = time.perf_counter(); obj.make_target(sample, command)
                target_ms.append((time.perf_counter()-start)*1000)
                start = time.perf_counter(); _, info = obj.solve(sample, values)
                solve_ms.append((time.perf_counter()-start)*1000); nfev.append(info['solver_nfev'])
            results[name] = {'target_median_ms':float(np.median(target_ms)), 'solve_median_ms':float(np.median(solve_ms)), 'solve_p95_ms':float(np.percentile(solve_ms,95)), 'median_nfev':float(np.median(nfev))}
        out = {'result':'PASS', 'free_target_independent_of_neighbour_tips':True,
               'full_hand_fk_skipped':True, 'legacy_default_preserved':True,
               'bounded_ik_preserved':True, 'synthetic_timing':results, 'physical_validation':False}
        print(json.dumps(out, indent=2))
        return out

if __name__ == '__main__': main()
