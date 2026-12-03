"""Check the runtime, then install verified pip before using the package index."""

import argparse
from importlib.metadata import version
import ssl
import subprocess
import sys


PIP_WHEEL = (
    "https://files.pythonhosted.org/packages/07/25/"
    "ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/pip-26.3-py3-none-any.whl"
)
PIP_SHA256 = "f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13"

# CPython certificate denylist fixes: https://discuss.python.org/t/109576
MINIMUM_PATCH = {11: 18, 12: 16, 13: 18, 14: 10, 15: 2}


def runtime_supported(info) -> bool:
    major, minor, patch, releaselevel = info[:4]
    return (
        major == 3
        and minor >= 11
        and releaselevel == "final"
        and patch >= MINIMUM_PATCH.get(minor, 0)
    )


def check_runtime() -> bool:
    print(f"Python: {sys.version.replace(chr(10), ' ')}", flush=True)
    print(f"Executable: {sys.executable}", flush=True)
    print(f"OpenSSL: {ssl.OPENSSL_VERSION}", flush=True)
    if sys.implementation.name == "cpython" and runtime_supported(sys.version_info):
        return True
    print(
        "Runtime check failed. Use patched CPython: 3.11.18+, 3.12.16+, "
        "3.13.18+, 3.14.10+, or 3.15.2+ within each series. "
        "Prereleases are not supported. Windows setup recommends Python 3.14.10. "
        "An existing virtual environment keeps its original Python. "
        "See docs/INSTALLATION.md for the migration procedure.",
        file=sys.stderr,
    )
    return False


def report_packages() -> None:
    from pip._vendor import certifi as pip_certifi

    print(f"pip: {version('pip')}", flush=True)
    print(f"certifi: {version('certifi')}", flush=True)
    print(f"pip bundled certifi: {pip_certifi.__version__}", flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-runtime", action="store_true", help="Check Python without installing packages.")
    args = parser.parse_args(argv)
    if not check_runtime():
        return 1
    if args.check_runtime:
        return 0
    pip = [sys.executable, "-I", "-m", "pip"]
    # Recheck the wheel even when the environment already has the pinned version.
    verified = subprocess.run([
        *pip, "--isolated", "--disable-pip-version-check", "--no-cache-dir",
        "install", "--no-index", "--no-deps", "--force-reinstall",
        f"pip @ {PIP_WHEEL}#sha256={PIP_SHA256}",
    ])
    if verified.returncode:
        return verified.returncode

    updated = subprocess.run([*pip, "install", "--upgrade", "pip", "certifi>=2026.10.19"])
    if updated.returncode:
        return updated.returncode
    report_packages()
    return 0


if __name__ == "__main__":
    sys.exit(main())
