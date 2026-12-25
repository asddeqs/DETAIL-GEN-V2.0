"""R09.4 real-file regressions. Run under the isolated synthetic PC01 harness."""
from dataclasses import asdict
from datetime import datetime, timezone
import inspect
import os
from pathlib import Path
import sys
from unittest import TestCase

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product import reader, repository
import test_pc01_r09_sources as prior


def _site(fn, expression):
    lines, start = inspect.getsourcelines(fn)
    point, = [start+i for i, line in enumerate(lines) if expression in line]
    return point


class AttributionCases(TestCase):
    def setUp(self):
        self.report = dict(events=[], checks=[], errors={})
        f = self.f = prior.prior.PhysicalCases('test_A01_moved_B_denied_then_missing')
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.h = prior.HandleCases()
        self.d = f.root / 'D'
        self.d.mkdir()
        self.p = self.d / f.p.name
        os.link(f.q, self.p)
        self.a, self.b, self.parent = map(self.h._id, (f.q, f.r, self.d))
        self.assertNotEqual(self.a, self.b)
        self.assertEqual(f.q.read_bytes(), f.r.read_bytes())
        self.views, self.keep, self.failures = {}, [], []
        self.report.update(root=str(f.root), binding=f.binding, parent=self.parent,
                           A=self.a, B=self.b, master_sha=self.h._sha(f.q.read_bytes()))
        self.read('A_P', self.repo(self.p))
        self.read('A_Q', self.repo(f.q))
        self.read('B_R', self.repo(f.r))
        self.read('other_root', f.alternate(f.q.name, 'RESOURCE_ROOT'))
        self.report['inputs'] = self.h._files(f)
        self.event('registered', self.p, f.q, f.r)
        self.addCleanup(self.finish)

    def finish(self):
        self.report['outputs'] = self.h._files(self.f)
        self.report['mismatches'] = self.failures

    def event(self, label, *paths, **evidence):
        items = []
        for p in paths:
            row = dict(path=str(p), exists=p.exists())
            if row['exists']:
                row['identity'] = self.h._id(p)
                if p.is_file():
                    row['sha256'] = self.h._sha(p.read_bytes())
            items.append(row)
        self.report['events'].append(dict(time=datetime.now(timezone.utc).isoformat(),
            name=label, paths=items, invalidated=sorted(k for k,v in self.views.items()
            if v.source.invalidated), **evidence))

    def check(self, name, actual, expected):
        self.report['checks'].append(dict(name=name, actual=actual, expected=expected,
                                           ok=actual == expected))
        if actual != expected:
            self.failures.append(name)

    def repo(self, path):
        return self.f.alternate(path.relative_to(self.f.root).as_posix())

    def read(self, label, repo, *, denied=False):
        rd, _ = self.f.reader(repo)
        self.keep.append((rd,repo))
        ids = dict(reader=str(id(rd)), repository=str(id(repo)), snapshot=repo.snapshot_id)
        try:
            v = rd.read('P', fields=(core.FactField('color','/color'),),
                        expected_snapshot_id=repo.snapshot_id)
        except core.ProductFactError as exc:
            self.report['errors'][label] = self.h._error(exc)
            self.event(label, decision=exc.code, evidence=exc.evidence, **ids)
            if not denied:
                raise
            self.check(label+'.source', exc.evidence.get('source_status'), 'UNVERIFIED')
            return exc.evidence
        self.assertFalse(denied, 'failure must not issue a view')
        self.views[label] = v
        self.event(label, decision='ISSUED', master=self.f.identity(v)[0], **ids)
        return v

    def history(self, label, path):
        key = ('PC01_WITNESS','PRODUCT_ROOT',self.parent,os.path.normcase(path.name),
               'R1',self.report['master_sha'])
        rows = core._ENTRY_HISTORY.get(key, ())
        ref = self.f.identity(self.views['A_P'])[0]['source_ref']
        self.event(label, path, self.f.q, self.f.r,
            witnesses=sorted([(asdict(s),str(p),stage,k) for s,p,stage,k in rows],key=str),
            handles=self.h._sightings(self.f,ref,path),
            owners=sorted(core._ENTRY_HISTORY.get(key[1:],())))
        return {k for _,_,_,k in rows}

    def interrupt(self, label, path, restore=None):
        # Move only synthetic links. Do not substitute reader results, evidence or decisions.
        f = self.f
        repo = self.repo(path)
        direct = _site(core._read_source_once,'ev = ProductSourceReader.read_verified(ctx.reader,ref,')
        master = _site(repository.ProductRepository.get,'identity = self.__reader.read_master(')
        stamp = _site(reader.ProductSourceReader.read_verified,'again = self._locate(ref)')
        codes = (core._read_source_once.__code__, repository.ProductRepository.get.__code__,
                 reader.ProductSourceReader.read_verified.__code__, core._failed_read.__code__)
        actions = []
        relative = path.relative_to(f.root).as_posix()
        def trace(frame, event, arg):
            code, line = frame.f_code, frame.f_lineno
            if code not in codes:
                return None
            local = frame.f_locals
            if event == 'line' and code is codes[1] and line == master and restore is None:
                self.assertFalse(path.exists())
                self.event(label+'.absent_before_master',path.parent,path,line=line)
                os.link(f.r,path)
                self.event(label+'.attach_B',path)
                actions.append('attach')
            if code is codes[2] and local['ref'].relative_path == relative:
                if event == 'line' and line == stamp:
                    self.assertEqual(local['stamp'][:2], self.b)
                    self.event(label+'.P1_first',path,stamp=local['stamp'],line=line,
                               ref=asdict(local['ref']),sha=self.h._sha(local['first']))
                    if restore is None:
                        path.parent.rename(f.root/'away')
                        self.event(label+'.parent_away',path,f.root/'away')
                        actions.append('away')
                if event == 'return' and arg is not None:
                    self.assertEqual(local['final'],local['stamp'])
                    self.event(label+'.P1_success',path,final=local['final'],sha=arg.actual_sha256)
                    actions.append('success')
                if event == 'exception' and isinstance(arg[1],reader.SourceReadError):
                    self.event(label+'.P1_failure',path,error=str(arg[1]),line=line)
            if event == 'line' and code is codes[0] and line == direct and restore is not None:
                path.rename(f.root/'detached_B')
                self.event(label+'.missing',path,line=line)
                actions.append('missing')
            if event == 'call' and code is codes[3]:
                self.event(label+'.before_attribution',path,error=str(local['exc']))
                if restore is not None:
                    os.link(restore,path)
                    self.event(label+'.restored_before_attribution',path)
                    actions.append('restore')
            return trace
        previous = sys.gettrace()
        try:
            sys.settrace(trace)
            result = self.read(label,repo,denied=True)
        finally:
            sys.settrace(previous)
        self.assertEqual(actions,['attach','away'] if restore is None else
                         ['success','missing','restore'])
        self.assertEqual(self.report['errors'][label]['code'],'SOURCE_UNAVAILABLE')
        return result

    def decision(self, label, ev, names=()):
        self.check(label+'.identity', ev['source_identity_status'], 'BOUND' if names else 'UNVERIFIED')
        self.check(label+'.count', ev['matched_instances'], len(names))
        self.check(label+'.revoked', sorted(k for k,v in self.views.items()
                                            if v.source.invalidated), sorted(names))
        for name in ('A_Q','other_root'):
            self.check(label+'.'+name,self.h.check_view(self.views[name]),'CURRENT')

    def recovery(self):
        self.event('recovery',self.p,self.f.q,self.f.r)
        for name in self.views:
            want = ('FACT_SNAPSHOT_INVALIDATED' if name=='B_R' and
                    self._testMethodName=='test_A01_confirmed_B' else 'CURRENT')
            self.check(name+'.recovered',self.h.check_view(self.views[name]),want)
        self.check('fresh',self.h.check_view(self.read('fresh',self.repo(self.p))),'CURRENT')
        self.assertEqual(self.h._id(self.f.q),self.a)
        self.assertEqual(self.h._id(self.f.r),self.b)
        self.assertEqual(self.failures,[])

    def live(self, path, return_b=False):
        f = self.f
        path.rename(f.root/'park_A')
        os.link(f.r,path)
        self.event('swap_B',path,f.r)
        err = self.interrupt('live',path,f.r if return_b else f.q)
        keys = self.history('live_history',path)
        self.check('B_seen',any(k and k[1]==self.b for k in keys),True)
        self.decision('live',err,('B_R',) if return_b else ())
        if return_b:
            prior_failure = self.views['B_R'].source.first_failure
            path.rename(f.root/'replaced_B')
            os.link(f.q,path)
            self.check('B_sticky',self.views['B_R'].source.first_failure,prior_failure)

    def renamed(self, reuse=False):
        f = self.f
        e, away, middle = f.root/'E', f.root/'away', f.root/'middle'
        self.d.rename(e)
        target=e/self.p.name
        target.rename(f.root/'old_leaf')
        self.event('renamed_no_leaf',e,target,self.d)
        first = self.interrupt('moved',target)
        self.assertEqual(first['p1_observations'][0]['file_id'],str(self.b[1]))
        self.decision('moved',first)
        self.history('moved_history',target)
        if reuse:
            self.d.mkdir()
            self.p.write_bytes(f.q.read_bytes())
            self.assertNotEqual(self.parent,self.h._id(self.d))
            self.assertNotIn(self.h._id(self.p),(self.a,self.b))
            cv=self.read('C',self.repo(self.p))
            self.check('C_identity',self.f.identity(cv)[0]['file_id'],str(self.p.stat().st_ino))
            self.event('other_directory',self.d,self.p)
            self.d.rename(f.root/'park_C')
        (away/self.p.name).rename(f.root/'park_B')
        away.rename(middle)
        self.event('intermediate',middle,middle/self.p.name)
        middle.rename(self.d)
        self.assertEqual(self.h._id(self.d),self.parent)
        self.history('before_retry',self.p)
        self.decision('retry',self.read('retry',self.repo(self.p),denied=True))
        os.link(f.q,self.p)
        self.read('reissued',self.repo(self.p))
        self.history('restored_history',self.p)
        self.p.rename(f.root/'once_more')
        self.decision('repeat',self.read('repeat',self.repo(self.p),denied=True))
        os.link(f.q,self.p)
        if reuse:
            self.d.rename(f.root/'original')
            (f.root/'park_C').rename(self.d)
            self.check('C_after_restore',self.h.check_view(cv),'CURRENT')
            self.d.rename(f.root/'park_C')
            (f.root/'original').rename(self.d)
            del self.views['C']

    def test_A01_restore_A(self):
        self.live(self.p)
        self.recovery()

    def test_A01_confirmed_B(self):
        self.live(self.p,True)
        self.recovery()

    def test_A02_precheck_missing(self):
        self.renamed()
        self.recovery()

    def test_A02_reuse(self):
        self.renamed(True)
        self.recovery()

    def test_A12_continuous(self):
        # Keep P independent from the earlier veto on X, despite their shared A.
        x = self.d/'another.json'
        os.link(self.f.q,x)
        repo = self.repo(x)
        self.read('A_X',repo)
        self.read('A_X_peer_reader',repo)
        self.read('A_X_peer_repo',self.repo(x))
        self.live(x)
        self.renamed()
        self.recovery()
