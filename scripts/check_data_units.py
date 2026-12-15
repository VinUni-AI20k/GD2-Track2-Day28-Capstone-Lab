"""Run data regression tests inside the exact service dependency image."""
from pathlib import Path
from lab import check, verify
from runtime import compose

ROOT = Path(__file__).resolve().parents[1]


def validate(log):
    code = '''import sys,unittest
suite=unittest.TestSuite([unittest.TestLoader().discover('/workspace/tests'),
                         unittest.TestLoader().discover('/workspace/tests/data_handoff')])
result=unittest.TextTestRunner(stream=sys.stdout,verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())'''
    result = compose('run','--rm','--no-deps','--volume',f'{ROOT}:/workspace:ro',
                     '--workdir','/workspace','--entrypoint','python',
                     'pipeline','-c',code,capture=True)
    log(result)
    return True


if __name__ == '__main__':
    raise SystemExit(not verify('data-handoff-tests.txt', validate))
