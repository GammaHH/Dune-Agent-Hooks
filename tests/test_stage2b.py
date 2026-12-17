"""Stage 2B uses parsed snippets and isolated repositories. No sleep fixture runs."""
import json
import os
import unittest
from unittest.mock import patch

from support import CORE
from test_universal import Project
from test_dune_cli import Dune


class Syntax(unittest.TestCase):
    def handlers(self, source):
        return CORE.handler_occurrences(source.encode())

    def test_placeholders(self):
        for header in ('except:', 'except Exception:', 'except ValueError as error:', 'except* ValueError:'):
            for body in ('pass', '...', 'pass; ...; pass'):
                source = 'try:\n    action()\n' + header + '\n    # ignored\n    ' + body
                found, advisory = self.handlers(source)
                self.assertEqual([(v[0], v[3]) for v in found], [(3, 'placeholder')])
                self.assertEqual(advisory, [])

    def test_advisories(self):
        for body, kind in [('continue', 'continue'), ('return', 'return-none'), ('return None', 'return-none')]:
            found, advisory = self.handlers('try: action()\nexcept Error:\n    ' + body)
            self.assertEqual(found, [])
            self.assertEqual([v[3] for v in advisory], [kind])

    def test_substantive(self):
        for body in ('raise', 'raise Other() from error', 'recover(error)', 'resource.close()',
                     'return result', 'return False', 'fallback = 1', 'logger.error(error)',
                     'pass; recover()', 'if enabled: pass'):
            self.assertEqual(self.handlers('try: action()\nexcept Error as error:\n    ' + body), ([], []))

    def test_nested(self):
        source = 'try: action()\nexcept Error:\n    try: recover()\n    except Other: ...'
        confirmed, _ = self.handlers(source)
        self.assertEqual([(v[0], v[3]) for v in confirmed], [(4, 'placeholder')])

    def test_delay_imports(self):
        source = ('import time\ntime.sleep(1)\nimport time as t\nt.sleep(2)\n'
                  'from time import sleep\nsleep(3)\nfrom time import sleep as wait\nwait(4)\n')
        found, uncertain = CORE.delay_calls(source.encode())
        self.assertEqual([(v[0], v[3]) for v in found],
                         [(2, 'time.sleep'), (4, 'time.sleep'), (6, 'time.sleep'), (8, 'time.sleep')])
        self.assertEqual(uncertain, [])

    def test_delay_allowed(self):
        source = ('sleep(1)\nobj.sleep(1)\nimport asyncio\nasyncio.sleep(1)\n'
                  'thread.join()\ncondition.wait()\nfrom elsewhere import sleep\nsleep(1)\n'
                  'import time as t\nt = obj\nt.sleep(1)\nfrom time import sleep\n'
                  'def f(sleep): sleep(1)\nsleep = custom\nsleep(1)\n')
        self.assertEqual(CORE.delay_calls(source.encode()), ([], []))

    def test_ambiguous(self):
        for source in ('if flag:\n    import time as t\nt.sleep(1)',
                       'from time import sleep\nif flag: sleep = custom\nsleep(1)'):
            found, advisory = CORE.delay_calls(source.encode())
            self.assertEqual(found, [])
            self.assertEqual([v[3] for v in advisory], ['time.sleep'])

    def test_scope_reuse(self):
        source = ('import time as t\nclass C:\n    t = custom\n'
                  '    a = [t.sleep(1) for _ in seq]\n'
                  'try: action()\nexcept Error as t: pass\nt.sleep(1)\n')
        found, advisory = CORE.delay_calls(source.encode())
        self.assertEqual([v[0] for v in found], [4])
        self.assertEqual([v[0] for v in advisory], [7])

    def test_baseline_semantics(self):
        old = b'try: action()\nexcept Error:\n    recover()\n'
        new = b'try: action()\nexcept Error:\n    pass\n'
        confirmed, _ = CORE.new_calls(new, old, ('placeholder',), CORE.handler_occurrences)
        self.assertEqual([v[0] for v in confirmed], [2])
        shifted = b'x=1\n' + new
        self.assertEqual(CORE.new_calls(shifted, new, ('placeholder',), CORE.handler_occurrences), ([], []))

    def test_import_only(self):
        old = b'from other import sleep\nsleep(1)\n'
        new = b'from time import sleep\nsleep(1)\n'
        found, _ = CORE.new_calls(new, old, ('time.sleep',), CORE.delay_calls)
        self.assertEqual([v[0] for v in found], [2])

    def test_multiline(self):
        old = b'import time\ntime.sleep(\n    1\n)\n'
        new = old.replace(b'    1', b'    2')
        found, _ = CORE.new_calls(new, old, ('time.sleep',), CORE.delay_calls)
        self.assertEqual([v[0] for v in found], [2])

    def test_category_change(self):
        old = b'from time import sleep\nif flag: sleep=custom\nsleep(1)\n'
        new = b'from time import sleep\nsleep(1)\n'
        found, advisory = CORE.new_calls(new, old, ('time.sleep',), CORE.delay_calls)
        self.assertEqual(len(found), 1)
        self.assertEqual(advisory, [])

    def test_policy_validation(self):
        for name in ('exceptionHandlers', 'restrictedDelays'):
            for policy in (None, [], {}, {'base':'HEAD'}, {'base':True}, {'base':'1'*40,'include':[]},
                           {'base':'1'*40,'exclude':[False]}, {'base':'1'*40,'apis':['sleep']},
                           {'base':'1'*40,'severity':'block'}):
                with self.subTest(name=name, policy=policy), self.assertRaises(ValueError):
                    CORE.validate_rules({name:policy})
            CORE.validate_rules({name:{'base':'1'*40,'exclude':['approved/*']}})


class Snapshots(Project):
    def scan(self, name, mode='normal', **options):
        advisory = []
        found = CORE.scan_python_rule(self.repo, {'base':self.base, **options}, name, mode, advisory)
        return found, advisory

    def test_independent(self):
        self.put('candidate.Py', 'import time\ntime.sleep(1)\ntry: action()\nexcept: pass\n')
        self.assertEqual(self.stop(), {})
        for name in ('restrictedDelays', 'exceptionHandlers'):
            self.configure({name:{'base':self.base}})
            response = self.stop()
            self.assertEqual(response.get('decision'), 'block')
            self.assertIn(name, response['reason'])
            other = 'exceptionHandlers' if name == 'restrictedDelays' else 'restrictedDelays'
            self.assertNotIn(other, response['reason'])
            self.assertIn(name, CORE.guidance_block(self.repo))
        self.configure({'sha256':{'pinned.txt':CORE.digest(b'frozen\n')}})
        self.assertEqual(self.stop(), {})

    def test_approval(self):
        old = CORE.adapter(self.repo)[3]
        self.configure({'exceptionHandlers':{'base':self.base}}, approve=False)
        self.assertEqual(CORE.governance(self.home,self.repo,'claude')['approval'],'stale')
        self.assertFalse(self.stop()['continue'])
        self.approve()
        self.assertEqual(set(CORE.adapter(self.repo)[3]), {'.dune-hook.json'})
        self.configure({'exceptionHandlers':{'base':self.base,'exclude':['approved/*']}}, approve=False)
        self.assertEqual(CORE.governance(self.home,self.repo,'claude')['approval'],'stale')
        self.assertNotEqual(CORE.adapter(self.repo)[3], old)

    def test_exceptions_and_scope(self):
        for file in ('candidate.py', 'approved.py'):
            self.put(file, 'import time\ntime.sleep(1)\ntry: action()\nexcept: pass')
        for name in ('exceptionHandlers', 'restrictedDelays'):
            found, _ = self.scan(name, include=['*.py'], exclude=['approved.py'])
            self.assertEqual([v['file'] for v in found], ['candidate.py'])
        self.assertEqual(len(self.scan('exceptionHandlers')[0]), 2)

    def test_staged(self):
        self.put('app.py','import time\ntime.sleep(1)\ntry: action()\nexcept: pass')
        self.git('add','app.py')
        self.put('app.py','pass\n')
        for name in ('exceptionHandlers','restrictedDelays'):
            self.assertEqual(self.scan(name), ([],[]))
            self.assertEqual(len(self.scan(name,'staged')[0]),1)
        self.git('commit','-m','staged')
        for name in ('exceptionHandlers','restrictedDelays'):
            self.assertIn('committed in HEAD',self.scan(name)[0][0]['message'])

    def test_existing_inventory(self):
        self.put('app.py','import time\ntime.sleep(1)\ntry: action()\nexcept: pass\n')
        self.commit()
        self.base=self.git('rev-parse','HEAD').stdout.strip()
        for name in ('exceptionHandlers','restrictedDelays'):
            self.assertEqual(self.scan(name),([],[]))
            self.assertEqual(len(self.scan(name,'inventory')[0]),1)
        self.put('app.py','import time\ntime.sleep(1)\ntry: action()\nexcept: pass; ...\n')
        self.assertEqual(len(self.scan('exceptionHandlers')[0]),1)

    def test_rename(self):
        self.put('app.py','import time\ntime.sleep(1)\ntry: action()\nexcept: pass\n')
        self.commit()
        self.base=self.git('rev-parse','HEAD').stdout.strip()
        self.git('mv','app.py','a.py')
        self.put('b.py',(self.repo/'a.py').read_text())
        self.git('add','-A')
        for name in ('exceptionHandlers','restrictedDelays'):
            self.assertEqual([v['file'] for v in self.scan(name,'staged')[0]],['b.py'])

    def test_parse(self):
        self.put('bad.PY','try:\n')
        self.put('binary.py','x\0y')
        self.git('add','-A')
        for name in ('exceptionHandlers','restrictedDelays'):
            for mode in CORE.MODES:
                found,_=self.scan(name,mode)
                self.assertEqual(len(found),2)
                self.assertTrue(all('cannot parse' in v['message'] for v in found))

    def test_advisory_only(self):
        self.put('candidate.py','try: action()\nexcept Error: return None\n'
                                  'if flag:\n    import time as t\nt.sleep(1)\n')
        self.configure({n:{'base':self.base} for n in ('exceptionHandlers','restrictedDelays')})
        response=self.stop()
        self.assertEqual(set(response),{'systemMessage'})
        self.assertIn('return-None',response['systemMessage'])
        self.assertIn('time.sleep()',response['systemMessage'])
        self.assertEqual(self.stop(stop_hook_active=True),response)

    def test_combined(self):
        self.put('candidate.py','import time\ntime.sleep(1)\ntry: action()\nexcept Error: return\n')
        self.configure({n:{'base':self.base} for n in ('exceptionHandlers','restrictedDelays')})
        result=self.stop()
        self.assertEqual(result['decision'],'block')
        self.assertIn('restrictedDelays',result['reason'])
        self.assertIn('exceptionHandlers',result['systemMessage'])
        self.assertIn('exceptionHandlers',self.stop(stop_hook_active=True)['systemMessage'])

    def test_readonly(self):
        self.put('candidate.py','import time\ntime.sleep(1)\ntry: action()\nexcept: pass')
        self.git('add','candidate.py')
        def snapshot():
            return {p:p.read_bytes() for p in self.repo.rglob('*') if p.is_file()}
        before=snapshot()
        with patch.dict(os.environ,CODEX_HOME=str(self.home),CLAUDE_CONFIG_DIR=str(self.home)):
            settings=[self.home/'hooks.json',self.home/'settings.json']
            for p in settings:p.write_bytes(b'{}')
            for name in ('exceptionHandlers','restrictedDelays'):
                for mode in CORE.MODES:self.scan(name,mode)
            self.assertEqual([p.read_bytes() for p in settings],[b'{}',b'{}'])
        self.assertEqual(snapshot(),before)

    def test_missing_base(self):
        for name in ('exceptionHandlers','restrictedDelays'):
            self.configure({name:{'base':'0'*40}},approve=False)
            with self.assertRaisesRegex(ValueError,name):self.approve()
            found=CORE.scan_python_rule(self.repo,{'base':'0'*40},name)
            self.assertIn('unavailable',found[0]['message'])
            self.assertEqual(CORE.scan_python_rule(self.repo,{'base':'0'*40},name,'inventory'),[])


class Command(Dune):
    def test_capabilities_and_init(self):
        rules=json.loads(self.ok('rules'))['rules']
        for name in ('exceptionHandlers','restrictedDelays'):
            self.assertEqual(rules[name]['contract'],1)
            self.assertTrue(rules[name]['optIn'])
            self.assertFalse(rules[name]['executesProjectCode'])
        self.init()
        self.assertFalse(set(self.adapter()['rules']) & {'exceptionHandlers','restrictedDelays'})

    def test_advisory_cli(self):
        base=self.git('rev-parse','HEAD')
        self.write('src/candidate.py','try: action()\nexcept Error: return\n')
        CORE.save(self.repo/'.dune-hook.json',{'schemaVersion':1,'rules':{'exceptionHandlers':{'base':base}}})
        code,out,err=self.dune('check','--project',self.repo)
        self.assertEqual(code,0,err)
        self.assertEqual(len(json.loads(out)['rules']['exceptionHandlers']['advisories']),1)

    def test_cli(self):
        base=self.git('rev-parse','HEAD')
        self.write('src/candidate.PY','import time\ntime.sleep(1)\ntry: action()\nexcept Error: return\n')
        CORE.save(self.repo/'.dune-hook.json',{'schemaVersion':1,'rules':{n:{'base':base} for n in
                                                                          ('exceptionHandlers','restrictedDelays')}})
        self.git('add','src/candidate.PY')
        for mode in CORE.MODES:
            code,out,err=self.dune('check','--project',self.repo,'--mode',mode)
            self.assertEqual(code,int(mode!='inventory'),err)
            report=json.loads(out)['rules']
            self.assertEqual(len(report['exceptionHandlers']['advisories']),1)
            self.assertEqual(len(report['restrictedDelays']['violations']),1)
        self.assertFalse(self.home.exists())
