"""Run one named unittest in a fresh interpreter and identify assertion provenance."""
import json
from pathlib import Path
import sys
import traceback
import unittest


class Probe(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.targets = []
        self.events = []

    def startTest(self, test):
        self.targets.append(test.id())
        super().startTest(test)

    def record(self, test, err, subtest=None):
        kind, error, tb = err
        frames = traceback.extract_tb(tb)
        in_method = any(frame.name == test.id().split('.')[-1] for frame in frames)
        assertion = issubclass(kind, AssertionError) and in_method
        self.events.append({'target': test.id(), 'case': (subtest or test).id(),
                            'assertion': assertion, 'exception': kind.__name__,
                            'detail': str(error)[:512],
                            'frames': [f'{Path(f.filename).name}:{f.lineno}:{f.name}' for f in frames]})

    def addFailure(self, test, err):
        self.record(test, err)
        super().addFailure(test, err)

    def addError(self, test, err):
        self.record(test, err)
        super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.record(test, err, subtest)
        super().addSubTest(test, subtest, err)


def main(test, destination):
    suite = unittest.defaultTestLoader.loadTestsFromName(test)
    result = unittest.TextTestRunner(resultclass=Probe, verbosity=2).run(suite)
    data = {'targets': result.targets, 'events': result.events,
            'skipped': [reason for _, reason in result.skipped],
            'unexpected': len(result.unexpectedSuccesses), 'expected': len(result.expectedFailures),
            'ok': result.wasSuccessful()}
    Path(destination).write_text(json.dumps(data), encoding='utf-8')
    return 0 if data['ok'] else 1


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
