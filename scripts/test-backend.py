"""Run supported tests with isolated user data and versioned resource fixtures."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--unittest', action='store_true', help='Run unittest suites instead of pytest')
    args, extra = parser.parse_known_args()
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    os.environ['PYTHONPATH'] = str(root) + os.pathsep + os.environ.get('PYTHONPATH', '')
    with tempfile.TemporaryDirectory(prefix='sjtuclaw-tests-') as directory:
        workspace = Path(directory)
        shutil.copytree(root/'skills', workspace/'skills')
        shutil.copytree(root/'prompts', workspace/'prompts')
        config = workspace/'config'
        config.mkdir()
        for source in (root/'config').rglob('*'):
            if source.is_file() and '.example.' in source.name:
                target = config/source.relative_to(root/'config')
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        os.chdir(workspace)
        if args.unittest:
            suite = unittest.defaultTestLoader.discover(str(root/'tests'))
            return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
        import pytest
        return pytest.main([str(root/'tests'), '-c', str(root/'pytest.ini'), *extra])


if __name__ == '__main__':
    raise SystemExit(main())
