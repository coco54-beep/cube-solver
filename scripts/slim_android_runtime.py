"""Trim the packaged Python runtime before Gradle assembles the Android app."""

from copy import copy
import gzip
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import tarfile
from tempfile import NamedTemporaryFile, TemporaryDirectory


def _build_only(name):
    parts = PurePosixPath(name).parts
    return (parts[:3] == ('_python_bundle', 'site-packages', 'numpy') and 'tests' in parts[3:]) or (
        parts[:2] == ('_python_bundle', 'modules') and parts[-1].startswith('_test')
    )


def slim_runtime(bundle, strip):
    with TemporaryDirectory(prefix='cubesolver-android-runtime-') as work:
        library = Path(work) / 'module.so'
        target = NamedTemporaryFile(dir=bundle.parent, suffix='.tar.gz', delete=False)
        staged = Path(target.name)
        try:
            with target, gzip.GzipFile(filename='', fileobj=target, mode='wb', compresslevel=6, mtime=0) as packed:
                with tarfile.open(bundle, mode='r|*') as source, tarfile.open(fileobj=packed, mode='w|') as output:
                    for item in source:
                        if _build_only(item.name):
                            continue
                        if not item.isfile():
                            output.addfile(item)
                            continue
                        stream = source.extractfile(item)
                        if not item.name.endswith('.so'):
                            output.addfile(item, stream)
                            continue
                        content = stream.read()
                        if content.startswith(b'\x7fELF'):
                            library.write_bytes(content)
                            subprocess.run([strip, '--strip-debug', library], check=True)
                            content = library.read_bytes()
                        member = copy(item)
                        member.size = len(content)
                        output.addfile(member, BytesIO(content))
            print(f'Android Python runtime: {bundle.stat().st_size:,} → {staged.stat().st_size:,} bytes', flush=True)
            staged.chmod(bundle.stat().st_mode & 0o777)
            os.replace(staged, bundle)
        finally:
            staged.unlink(missing_ok=True)


def before_apk_assemble(toolchain):
    """Called by python-for-android after creating libpybundle.so."""
    host = 'darwin-x86_64' if platform.system() == 'Darwin' else 'linux-x86_64'
    strip = Path(toolchain.ctx.ndk_dir) / 'toolchains' / 'llvm' / 'prebuilt' / host / 'bin' / 'llvm-strip'
    bundles = sorted(Path('libs').glob('*/libpybundle.so'))
    if not strip.is_file() or not bundles:
        raise RuntimeError('Missing NDK llvm-strip or Android Python runtime archive')
    for bundle in bundles:
        slim_runtime(bundle, strip)
