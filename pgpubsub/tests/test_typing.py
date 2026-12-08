"""Static typing contract for channels, payloads, publishing, and callbacks."""
import re
import sys
from pathlib import Path

import pytest

mypy_api = pytest.importorskip('mypy.api')

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES = Path(__file__).parent / 'typing_cases'


def _run_mypy(path: Path) -> tuple[str, int]:
    stdout, _, exit_status = mypy_api.run([
        '--config-file', str(REPO_ROOT / 'pyproject.toml'),
        '--python-version', f'{sys.version_info.major}.{sys.version_info.minor}',
        '--no-incremental',
        str(path),
    ])
    return stdout, exit_status


def test_mismatched_channels_payloads_and_callbacks_are_rejected():
    path = CASES / 'rejected.py'
    expected = {
        number
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if line.rstrip().endswith('# error')
    }

    stdout, exit_status = _run_mypy(path)

    reported = {
        int(match.group(1))
        for match in re.finditer(r'rejected\.py:(\d+): error:', stdout)
    }
    assert exit_status == 1, stdout
    assert reported == expected, stdout
