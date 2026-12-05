"""Build a local npm tarball from a uv-managed standalone CPython and locked venv."""
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build'


def copy_runtime(target):
    base = Path(sys.base_prefix)
    target.mkdir()
    for source in [base / 'python.exe', base / 'LICENSE.txt', *base.glob('*.dll')]:
        shutil.copy2(source, target)
    for folder in ('Lib', 'DLLs', 'tcl'):
        shutil.copytree(base / folder, target / folder, ignore=shutil.ignore_patterns(
            '__pycache__', 'site-packages', 'test', 'tests', '*.pyc', 'ensurepip', '*.pdb'))
    site = target / 'Lib/site-packages'
    lock = tomllib.loads((ROOT / 'uv.lock').read_text('utf8'))
    versions = {canonicalize_name(pkg['name']):pkg['version'] for pkg in lock['package']}
    todo = list(tomllib.loads((ROOT / 'pyproject.toml').read_text('utf8'))['project']['dependencies'])
    seen = set()
    while todo:
        req = Requirement(todo.pop())
        name = canonicalize_name(req.name)
        if name in seen or (req.marker and not req.marker.evaluate({'extra':''})):
            continue
        dist = metadata.distribution(name)
        if dist.version != versions[name]:
            raise ValueError(f'Run uv sync --locked first: {name}')
        seen.add(name)
        todo.extend(dist.requires or [])
        for item in dist.files or []:
            if '..' in item.parts or '__pycache__' in item.parts or item.suffix == '.pyc':
                continue
            dest = site / item
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dist.locate_file(item), dest)


def main():
    if sys.platform != 'win32' or platform.machine().lower() not in ('amd64','x86_64') or sys.version_info[:2] != (3,11):
        raise SystemExit('Requires the project Windows x64 CPython 3.11 environment')
    OUT.mkdir(exist_ok=True)
    npm = shutil.which('npm.cmd')
    subprocess.run([npm,'--prefix','web','run','build'],cwd=ROOT,check=True)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        stage = Path(temp)
        copy_runtime(stage / 'runtime')
        app = stage / 'app'
        for folder in ('contracts','harness','er_mcp','fakes','agentarts_client'):
            for src in (ROOT / folder).rglob('*.py'):
                if 'tests' not in src.parts:
                    dest = app / src.relative_to(ROOT)
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(src,dest)
        for rel in ('scripts/demo_seed.py','skills/evidenceroute/scripts/er_case.py',
                    'harness/tests/fixtures/invoke_chat_official.py'):
            (app / rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT / rel, app / rel)
        shutil.copytree(ROOT / 'web/dist', app / 'web/dist')
        shutil.copy2(ROOT / 'packaging/launch.mjs',stage)
        shutil.copy2(ROOT / 'packaging/erh.mjs',stage)
        (stage / 'package.json').write_text(json.dumps({'name':'evidence-harness-win32-x64',
            'private':True,'version':'0.1.1','os':['win32'],'cpu':['x64'],'engines':{'node':'>=22'},
            'bin':{'erh':'erh.mjs','evidence-harness':'launch.mjs'}}),'utf8')
        subprocess.run([npm,'pack','--quiet','--cache',str(ROOT/'.npm-cache'),'--pack-destination',str(OUT)],cwd=stage,check=True)


if __name__ == '__main__':
    main()
