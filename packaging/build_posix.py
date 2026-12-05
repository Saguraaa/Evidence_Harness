"""Assemble Linux/macOS npm archives without executing target binaries."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
INPUTS = BUILD / 'posix-inputs'
VERSION = '0.1.1'
TARGETS = {
    'linux-x64': ('x86_64-unknown-linux-gnu', 'linux-x86_64-gnu', '64427febea27864d136db46c8efe968eb6fa5ca2813ce1dca4bb95aec31cb2e4'),
    'darwin-arm64': ('aarch64-apple-darwin', 'macos-aarch64-none', '768f05cf200273bbdda9a5955a5a6892a4b22f2a0b1e4b0a9160f5c7fce86816'),
}


def add_bytes(dest, name, data, mode=0o644):
    member = tarfile.TarInfo('package/' + name)
    member.size = len(data)
    member.mode = mode
    dest.addfile(member, io.BytesIO(data))


def assemble(target, runtime, site, dest):
    system, arch = target.split('-')
    manifest = dict(name='evidence-harness-' + target, private=True, version=VERSION,
                    os=[system], cpu=[arch], engines={'node':'>=22'},
                    bin={'erh':'erh.mjs','evidence-harness':'launch.mjs'})
    if system == 'linux':
        manifest['libc'] = ['glibc']
    add_bytes(dest, 'package.json', json.dumps(manifest).encode())
    for entry in ('erh.mjs','launch.mjs'):
        add_bytes(dest, entry, (ROOT/'packaging'/entry).read_bytes().replace(b'\r\n', b'\n'), 0o755)
    sources = [ROOT/'scripts/demo_seed.py', ROOT/'skills/evidenceroute/scripts/er_case.py',
               ROOT/'harness/tests/fixtures/invoke_chat_official.py']
    for folder in ('contracts','harness','er_mcp','fakes','agentarts_client'):
        sources.extend(src for src in (ROOT/folder).rglob('*.py') if 'tests' not in src.relative_to(ROOT).parts)
    sources.extend(src for src in (ROOT/'web/dist').rglob('*') if src.is_file())
    for src in sources:
        add_bytes(dest,'app/'+src.relative_to(ROOT).as_posix(),src.read_bytes())
    with tarfile.open(runtime) as upstream:
        for member in upstream.getmembers():
            rel = PurePosixPath(member.name).relative_to('python')
            if not rel.parts or ('site-packages' in rel.parts or '__pycache__' in rel.parts):
                continue
            if rel.as_posix() != 'bin/python3.11' and rel.parts[0] not in ('lib','licenses'):
                continue
            if member.isfile() or member.issym() or member.islnk():
                stream = upstream.extractfile(member)
                if stream is not None:
                    add_bytes(dest,'runtime/'+rel.as_posix(),stream.read(),member.mode & 0o755)
    for src in site.rglob('*'):
        rel = src.relative_to(site)
        if src.is_file() and rel.parts[0] not in ('bin','Scripts','.lock') and '__pycache__' not in rel.parts:
            add_bytes(dest,'runtime/lib/python3.11/site-packages/'+rel.as_posix(),src.read_bytes())


def main():
    INPUTS.mkdir(parents=True,exist_ok=True)
    subprocess.run([shutil.which('npm.cmd' if os.name=='nt' else 'npm'),'--prefix','web','run','build'],cwd=ROOT,check=True)
    os.environ['UV_CACHE_DIR'] = str(ROOT/'.uv-cache')
    requirements = INPUTS/'requirements.txt'
    subprocess.run(['uv','export','--locked','--no-dev','--no-emit-project','--quiet','-o',requirements],cwd=ROOT,check=True)
    for target,(triple,key,digest) in TARGETS.items():
        runtime = INPUTS/f'cpython-3.11.16-{key}.tar.gz'
        if not runtime.exists():
            url = f'https://github.com/astral-sh/python-build-standalone/releases/download/20260901/cpython-3.11.16%2B20260901-{triple}-install_only_stripped.tar.gz'
            subprocess.run(['curl','-fLsS','-o',runtime,url],check=True)
        if hashlib.sha256(runtime.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Incorrect runtime checksum: {runtime}')
        with tempfile.TemporaryDirectory(dir=INPUTS) as temp:
            site = Path(temp)/'site'
            subprocess.run(['uv','pip','install','--python',sys.executable,'--target',site,'--python-platform',triple,
                            '--python-version','3.11.16','--only-binary',':all:','--require-hashes','--no-deps','-r',requirements],check=True)
            name = f'evidence-harness-{target}-{VERSION}.tgz'
            with tarfile.open(Path(temp)/name,'w:gz',compresslevel=5) as dest:
                assemble(target,runtime,site,dest)
            (Path(temp)/name).replace(BUILD/name)
            print(BUILD/name)


if __name__ == '__main__':
    main()
