"""Low-rate state recording; no rendering or video encoding."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time

import mujoco
import numpy as np


class StateRecorder:
    def __init__(self, directory, model, root, config, angle_map, hz=60):
        if not 1 <= hz <= 240:
            raise ValueError('record-hz must be in [1, 240]')
        self.path = Path(directory).expanduser().resolve()
        self.path.mkdir(parents=True, exist_ok=False)
        self.model = model
        self.spec = int(mujoco.mjtState.mjSTATE_INTEGRATION)
        self.state = np.zeros(mujoco.mj_stateSize(model, self.spec))
        self.period = 1 / hz
        self.count = 0
        self.first = self.next = self.last = None
        self.last_commit = time.monotonic()
        self.db = None
        # Compiled model embeds the current meshes, materials, lights and physics.
        mujoco.mj_saveModel(model, str(self.path/'model.mjb'), None)
        sources = self.path/'sources'
        sources.mkdir()
        hashes = {}
        for source in sorted(Path(root).iterdir()):
            if source.is_file() and source.suffix in ('.py', '.xml', '.json', '.npz'):
                shutil.copy2(source, sources/source.name)
                hashes[source.name] = hashlib.sha256(source.read_bytes()).hexdigest()
        self.meta = dict(format_version=1, mujoco_version=mujoco.__version__,
                         state_spec=self.spec, state_size=len(self.state), requested_hz=hz,
                         time_basis='monotonic wall time; sampled states; no re-simulation',
                         config=config, angle_map=angle_map, source_sha256=hashes,
                         model_sha256=hashlib.sha256((self.path/'model.mjb').read_bytes()).hexdigest(),
                         complete=False, camera=dict(lookat=[-.005,-.025,.105], distance=.45,
                                                    azimuth=-90, elevation=-8))
        self.write_meta()
        self.db = sqlite3.connect(self.path/'states.sqlite3')
        self.db.execute('CREATE TABLE frames (idx INTEGER PRIMARY KEY, wall_s REAL, sim_s REAL, status TEXT, state BLOB)')
        self.db.commit()
        print(f'STATE RECORDING: {self.path} ({hz:g} Hz requested; no video rendering)', flush=True)

    def write_meta(self):
        temp = self.path/'metadata.tmp'
        temp.write_text(json.dumps(self.meta, indent=2, ensure_ascii=False))
        temp.replace(self.path/'metadata.json')

    def observe(self, data, status, wall=None):
        wall = time.monotonic() if wall is None else wall
        if self.first is None:
            self.first = wall
            self.next = wall
        if wall < self.next:
            return
        self.next = wall + self.period
        mujoco.mj_getState(self.model, data, self.state, self.spec)
        elapsed = wall-self.first
        self.db.execute('INSERT INTO frames VALUES (?,?,?,?,?)',
                        (self.count, elapsed, float(data.time), status, self.state.astype('<f8', copy=False).tobytes()))
        self.count += 1
        self.last = elapsed
        if wall-self.last_commit >= 1:
            self.db.commit()
            self.last_commit = wall

    def close(self):
        if self.db is None:
            return
        self.db.commit()
        self.db.close()
        self.db = None
        self.meta.update(complete=True, frames=self.count, duration_s=self.last or 0)
        self.write_meta()
        print(f'STATE SAVED: {self.path}; {self.count} frames, {self.last or 0:.2f} s', flush=True)
