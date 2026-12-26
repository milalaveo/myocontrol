import { execFileSync } from 'node:child_process'
import path from 'node:path'
export function seedResearch(profile: string) {
  const runtime = path.resolve('../local-runtime')
  const python =
    process.env.MYOCONTROL_PYTHON ||
    path.join(runtime, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  execFileSync(
    python,
    [
      '-c',
      `
import sys
from pathlib import Path
from four_channel_support import prepare_fixture
from myocontrol_runtime.research.service import ResearchService
from myocontrol_runtime.storage.store import Store
prepare_fixture(ResearchService(Store(Path(sys.argv[1]) / 'local')))
`,
      profile,
    ],
    {
      env: {
        ...process.env,
        PYTHONPATH: [runtime, path.join(runtime, 'tests')].join(path.delimiter),
      },
      windowsHide: true,
    },
  )
}

export function seedRestSession(profile: string) {
  const runtime = path.resolve('../local-runtime')
  const python =
    process.env.MYOCONTROL_PYTHON ||
    path.join(runtime, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  execFileSync(
    python,
    [
      '-c',
      `
import sys, uuid
from pathlib import Path
import numpy as np
from myocontrol_runtime.storage.store import Store
from myocontrol_runtime.research.service import ResearchService
from myocontrol_runtime.gestures import CLASSES
store = Store(Path(sys.argv[1]) / 'local')
service = ResearchService(store)
rng = np.random.default_rng(42)
metadata = dict(sample_rate_hz=1000, channel_map=[0,1,2,3], units='ADC counts', source_kind='device', source_name='Test fixture, no hardware', source_version='test')
ids = {'calibration': [], 'test': []}
session = str(uuid.uuid4())
for role, count in [('calibration', 1), ('test', 2)]:
 for rep in range(1, count+1):
  for gesture in CLASSES:
   rid = store.create(metadata, 'P2', 'calibration', gesture)
   store.append(rid, 0, rng.integers(490,535,(6000,4)).astype(float).tolist())
   store.finish(rid, 'completed', 'test')
   service.registry.put('annotations', dict(id=rid, session_id=session, segments=[dict(role=role,repetition=rep,gesture=gesture,start_sample=0,end_sample=6000)]))
   ids[role].append(rid)
service.create_dataset('Rest workflow P2', ids['calibration'], ids['test'])
service.create_dataset('Test session fixture', [], ids['test'], test_only=True)
rid = store.create(metadata, 'P2', 'research', None)
store.append(rid, 0, rng.integers(508,517,(10000,4)).astype(float).tolist())
store.finish(rid, 'completed', 'test')
`,
      profile,
    ],
    { env: { ...process.env, PYTHONPATH: runtime }, windowsHide: true },
  )
}
