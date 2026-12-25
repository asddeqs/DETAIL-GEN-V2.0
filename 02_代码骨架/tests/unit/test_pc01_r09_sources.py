"""R09-A01. Exercise the pinned P1 reader against real, synthetic hard links."""
from dataclasses import asdict
import hashlib
import os
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product import reader
import test_pc01_r08_sources as prior


class HandleCases(TestCase):
    def setUp(self):
        # Borrow the physical fixture without inheriting or re-running R08 methods.
        self.f = prior.PhysicalCases('test_A01_moved_B_denied_then_missing')
        dest = os.environ.get('PC01_OUT')
        evidence = os.environ.get('PC01_EVIDENCE_ROOT')
        self.addCleanup(lambda: self.assertEqual(os.environ.get('PC01_OUT'), dest))
        self.addCleanup(lambda: self.assertEqual(os.environ.get('PC01_EVIDENCE_ROOT'), evidence))
        if dest:
            folder = Path(dest)/self._testMethodName
            folder.mkdir()
            env = patch.dict(os.environ, {'PC01_OUT':str(folder)})
            env.start()
            self.addCleanup(env.stop)
        # patch.dict restores the whole environment. Unwind the inner patch first.
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    @staticmethod
    def check_view(view):
        try:
            view.verify_current()
        except core.ProductFactError as exc:
            return exc.code
        return 'CURRENT'

    def exercise(self, timing, *, swap=False, register=True, no_prior=False):
        f = self.f
        p, q, r = f.p, f.q, f.r
        views = {'A_Q':f.read(repo=f.alternate(q.name))}
        if not no_prior:
            views['A_P'] = f.read()
        views['other_root'] = f.read(repo=f.alternate(r.name,'RESOURCE_ROOT'))
        if register:
            views['B_R'] = f.read(repo=f.alternate(r.name))
        fresh = f.repo()
        ids = {k:f.identity(v)[0] for k,v in views.items()}
        self.assertNotEqual(ids['A_Q']['file_id'],ids['other_root']['file_id'])
        self.assertEqual(len({v['source_ref']['sha256'] for v in ids.values()}),1)
        f.relink(r)
        f.save_inputs()
        expected_file = (str(r.stat().st_dev), str(r.stat().st_ino))
        self.assertTrue(p.samefile(r))
        self.assertFalse(p.samefile(q))
        point = {'first':147,'second':154,'swap':147}[timing]
        self.assertIn('_locate(ref)',Path(reader.__file__).read_text('utf8').splitlines()[point-1])
        seen = []
        # Schedule only a fixture path change. Never replace a return value,
        # modify the frame or simulate a handle, exception or verification.
        def trace(frame,event,arg):
            if frame.f_code is not reader.ProductSourceReader.read_verified.__code__:
                return None
            if event=='line' and frame.f_lineno==point and not seen and frame.f_locals['path']==p:
                local = frame.f_locals
                self.assertEqual(tuple(map(str,local['stamp'][:2])),expected_file)
                if timing=='second':
                    self.assertEqual(local['stamp'],local['final'])
                    self.assertEqual(local['first'],local['second'])
                seen.append(dict(line=point,source=asdict(local['ref']),
                                 first=list(map(str,local['stamp'])),
                                 final=list(map(str,local.get('final',()))),
                                 sha256=hashlib.sha256(local['first']).hexdigest()))
                self.assertEqual((p.parent,p.name),(f.root,'master_0.json'))
                p.unlink()
                if swap:
                    os.link(q,p)
            return trace

        previous = sys.gettrace()
        sys.settrace(trace)
        try:
            with self.assertRaises(core.ProductFactError) as caught:
                f.read(repo=fresh)
        finally:
            sys.settrace(previous)
        self.assertEqual(len(seen),1)
        err = caught.exception
        self.assertEqual(err.code,'SOURCE_CHANGED_DURING_READ' if swap else 'SOURCE_UNAVAILABLE')
        self.assertEqual(seen[0]['sha256'],ids['A_Q']['source_ref']['sha256'])
        # Record the history *before* any subsequent consumption or diagnostic read.
        src = seen[0]['source']
        entry = (src['root'],(p.parent.stat().st_dev,p.parent.stat().st_ino),
                 os.path.normcase(p.name),src['version'],src['sha256'])
        history = sorted(str(k[1][1]) for k in core._ENTRY_HISTORY.get(entry,()))
        flags = {k:v.source.invalidated for k,v in views.items()}
        expected_ids = sorted({ids['other_root']['file_id']} if no_prior else
                              {ids['A_Q']['file_id'],ids['other_root']['file_id']})
        if p.exists():
            p.unlink()
        missing = f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=fresh))
        q_status = self.check_view(views['A_Q'])
        other = self.check_view(views['other_root'])
        f.relink(r)
        restored = self.check_view(views['A_Q'])
        new = self.check_view(f.read(repo=fresh))
        f.record('handle',dict(initial=ids,event=seen[0],timing=timing,registered=register,
                 expected_history=expected_ids,observed_history=history,first_code=err.code,
                 first=err.evidence,missing=missing.evidence,flags=flags,expected_Q='CURRENT',
                 q_status=q_status,other_root=other,q_restored=restored,fresh=new))
        self.assertEqual(q_status,'CURRENT')
        self.assertEqual(history,expected_ids)
        self.assertFalse(flags['A_Q'] or flags['other_root'])
        self.assertEqual((restored,other,new),('CURRENT',)*3)
        self.assertEqual(err.evidence['source_status'],'UNVERIFIED')
        self.assertIn(expected_file[1],{item['file_id'] for item in err.evidence['p1_observations']})
        if not no_prior:
            for stage,evidence in (('initial',err.evidence),('missing',missing.evidence)):
                with self.subTest(stage=stage):
                    self.assertEqual(evidence['source_identity_status'],'UNVERIFIED')
                    self.assertEqual(evidence['matched_instances'],0)
            self.assertFalse(any(flags.values()))
            f.expect('FACT_SNAPSHOT_INVALIDATED',views['A_P'].verify_current)
        else:
            self.assertTrue(flags['B_R'])
            f.expect('FACT_SNAPSHOT_INVALIDATED',views['B_R'].verify_current)

    def test_A01_removed_after_first_read(self):
        self.exercise('first')

    def test_A01_swapped_back_before_second_read(self):
        self.exercise('swap',swap=True)

    def test_A01_removed_after_both_reads(self):
        self.exercise('second')

    def test_A01_unissued_B_still_seen(self):
        self.exercise('first',register=False)

    def test_A01_only_B_owns_missing_alias(self):
        self.exercise('first',no_prior=True)

    @staticmethod
    def _id(path):
        info = path.stat()
        return info.st_dev, info.st_ino

    @staticmethod
    def _sha(data):
        return hashlib.sha256(data).hexdigest()

    def _case(self, tag, parameters, operation):
        """One synthetic device and one create-only evidence file per subTest."""
        import json
        report = dict(case_id=tag, parameters=parameters, pid=os.getpid(),
                      optimize=sys.flags.optimize, test=self.id())
        out = (self.f.out.parent if os.environ.get('PC01_OUT') else self.f.out)/tag
        out.mkdir()
        fixture = prior.PhysicalCases('test_A01_moved_B_denied_then_missing')
        with patch.dict(os.environ, {'PC01_OUT':str(out)}):
            try:
                fixture.setUp()
                report['root'] = str(fixture.root)
                # PhysicalCases binds its own (disjoint) export directory.
                operation(fixture, report, out)
            finally:
                cleaned = fixture.doCleanups()
                report['cleaned'] = cleaned and not os.path.lexists(fixture.root)
                path = out/'case.json'
                raw = core.canonical(report)
                with path.open('xb') as stream:
                    stream.write(raw)
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(core.canonical(json.loads(path.read_bytes())), raw)
                self.assertTrue(report['cleaned'])
        return report

    @staticmethod
    def _files(f):
        return {p.relative_to(f.root).as_posix():dict(raw_hex=p.read_bytes().hex(),
                sha256=hashlib.sha256(p.read_bytes()).hexdigest(), size=p.stat().st_size,
                physical=[p.stat().st_dev,p.stat().st_ino])
                for p in f.root.rglob('*') if p.is_file()}

    def _error(self, exc):
        graph = core._exception_graph(exc, 'INITIAL_READ')
        return dict(code=exc.code, location=str(exc.location), evidence=exc.evidence,
                    upstream=exc.upstream, graph=graph,
                    endpoints=[n['id'] for n in graph if n['cause'] is None])

    def _missing(self, error):
        self.assertEqual(error['code'], 'SOURCE_UNAVAILABLE')
        self.assertEqual(error['upstream']['code'], error['code'])
        self.assertEqual([n['type'] for n in error['graph']],
                         ['ProductFactError','ProductReadError','SourceReadError'])
        self.assertEqual([n['code'] for n in error['graph']], [error['code']]*3)
        self.assertEqual([n['cause'] for n in error['graph']], [1,2,None])
        self.assertEqual(error['endpoints'], [2])
        e = error['evidence']
        self.assertEqual((e['source_status'], e['source_identity_status'],
                          e['identity_basis'], e['matched_instances']),
                         ('UNVERIFIED','UNVERIFIED','UNAVAILABLE',0))

    @staticmethod
    def _ledger(ref, directory, path):
        # Independently construct the complete entry. No production key helpers.
        k = (ref['root'],directory,os.path.normcase(path.name),ref['version'],ref['sha256'])
        return dict(entry=k, owners=sorted(core._ENTRY_HISTORY.get(k, ())))

    @staticmethod
    def _members():
        return {id(o):s.invalidated for o,s in list(core._SOURCES.items())}

    def _live(self, f, result, out):
        registered = result['parameters']['b_registered']
        a = f.read()
        q = f.read(repo=f.alternate(f.q.name))
        other = f.read(repo=f.alternate(f.r.name,'RESOURCE_ROOT'))
        b = f.read(repo=f.alternate(f.r.name)) if registered else None
        fresh = f.repo()
        self.assertTrue(f.p.samefile(f.q))
        original = self._id(f.q)
        replacement = self._id(f.r)
        parent = self._id(f.root)
        self.assertNotEqual(original, replacement)
        ref = asdict(f.master_refs[f.p.name])
        self.assertEqual(self._sha(f.q.read_bytes()), ref['sha256'])
        self.assertEqual(self._sha(f.r.read_bytes()), ref['sha256'])
        owners = sorted((ref['root'],i,ref['version'],ref['sha256'])
                        for i in (original,replacement))
        f.relink(f.r)
        retained = tuple(core._SOURCES)
        result.update(inputs=self._files(f), ref=ref, expected=owners, parent=parent,
                      Q=original, R=replacement, before=self._members())
        err = f.transient(f.p,lambda:f.read(repo=fresh))
        after = self._members()
        ledger = self._ledger(ref,parent,f.p)
        result.update(first=self._error(err), after=after, first_history=ledger)
        expected = result['before'].copy()
        if b:
            expected[id(b.source)] = True
        self.assertEqual(after, expected)
        self.assertEqual(set(retained), set(core._SOURCES))
        self.assertEqual(err.code,'SOURCE_IO_ERROR')
        self.assertEqual(ledger['owners'], owners)
        e = err.evidence
        self.assertEqual((e['identity_basis'],e['source_status'],e['matched_instances']),
                         ('PHYSICAL_FILE','UNVERIFIED',int(registered)))
        self.assertFalse(e.get('p1_observations'))
        self.assertEqual(e['observed_identity'],dict(source_ref=ref,resolved_path=str(f.p),
                         device=str(replacement[0]),file_id=str(replacement[1])))
        self.assertFalse(any(v.source.invalidated for v in (a,q,other)))
        saved = b.source.first_failure if b else None
        if b:
            self.assertTrue(b.source.invalidated)
            self.assertEqual(saved['source_identities'], f.identity(b))
            result['B_first'] = saved

        f.p.unlink()
        result.update(parent_after=self._id(f.root), Q_after=self._id(f.q),
                      R_after=self._id(f.r), missing_leaf=not os.path.lexists(f.p),
                      after_unlink=self._ledger(ref,parent,f.p))
        self.assertTrue(result['missing_leaf'])
        self.assertEqual((result['parent_after'],result['Q_after'],result['R_after']),
                         (parent,original,replacement))
        self.assertEqual(result['after_unlink'], ledger)
        for label in ('missing','repeat'):
            fault = f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=fresh))
            result[label] = self._error(fault)
            self._missing(result[label])
            self.assertEqual(self._ledger(ref,parent,f.p), ledger)
            self.assertFalse(a.source.invalidated)
            q.verify_current()
            other.verify_current()
            if b:
                f.expect('FACT_SNAPSHOT_INVALIDATED',b.verify_current)
                self.assertEqual(b.source.first_failure, saved)
        result['final'] = self._members()
        self.assertEqual(result['final'], after)

    def test_A01_rejected_live_history(self):
        for n, registered in enumerate((True,False),1):
            tag = f'T1-{n:02}'
            with self.subTest(case_id=tag):
                self._case(tag,dict(b_registered=registered),self._live)

    def _interrupt_read(self, f, repo, path, directory, line, expected):
        self.assertIn('_locate(ref)',Path(reader.__file__).read_text('utf8').splitlines()[line-1])
        self.assertEqual(path.parent, f.root/'D')
        self.assertTrue(path.samefile(f.r))
        truth = self._id(f.r)
        samples = []
        def trace(frame,event,arg):
            if frame.f_code is not reader.ProductSourceReader.read_verified.__code__:
                return None
            if event=='line' and frame.f_lineno==line and frame.f_locals['path']==path:
                local = frame.f_locals
                self.assertFalse(samples)
                self.assertEqual(asdict(local['ref']), expected)
                self.assertEqual(local['stamp'][:2], truth)
                self.assertEqual(self._sha(local['first']), expected['sha256'])
                if line==154:
                    self.assertEqual(local['final'],local['stamp'])
                    self.assertEqual(local['second'],local['first'])
                samples.append(dict(line=line,stamp=local['stamp'],final=local.get('final'),
                                    ref=asdict(local['ref']),sha256=self._sha(local['first'])))
                if directory=='stable':
                    path.unlink()
                else:
                    path.parent.rename(f.root/'away')
                    if directory=='same_name_replacement':
                        path.parent.mkdir()
            return trace
        previous = sys.gettrace()
        try:
            sys.settrace(trace)
            with self.assertRaises(core.ProductFactError) as caught:
                f.read(repo=repo)
        finally:
            sys.settrace(previous)
        self.assertIs(sys.gettrace(), previous)
        self.assertEqual(len(samples),1)
        return self._error(caught.exception),samples[0]

    def _sightings(self, f, ref, path):
        key = ('P1_HANDLE',ref['root'],f.root,path,ref['version'],ref['sha256'])
        return sorted([dict(source_ref=asdict(source),path=str(actual),stage=stage,key=owner)
                       for source,actual,stage,owner in core._ENTRY_HISTORY.get(key,())],
                      key=lambda item:item['stage'])

    def _transition(self, f, result, out):
        import gc
        import weakref
        options = result['parameters']
        change, line = options['directory'], options['p1_line']
        d, moved = f.root/'D', f.root/'away'
        d.mkdir()
        path = d/f.p.name
        os.link(f.q,path)
        self.assertTrue(path.samefile(f.q))
        parent = self._id(d)
        repo = f.alternate('D/'+path.name)
        old = f.read(repo=repo)
        sibling = f.read(repo=f.alternate(f.q.name))
        independent = f.read(repo=f.alternate(f.r.name,'RESOURCE_ROOT'))
        ref = f.identity(old)[0]['source_ref']
        a, b = self._id(f.q), self._id(f.r)
        self.assertNotEqual(a,b)
        self.assertEqual(self._sha(f.q.read_bytes()),ref['sha256'])
        self.assertEqual(self._sha(f.r.read_bytes()),ref['sha256'])
        ka,kb = [(ref['root'],i,ref['version'],ref['sha256']) for i in (a,b)]
        positive = f.root/'unrelated'/path.name
        positive.parent.mkdir()
        positive.write_bytes(f.q.read_bytes())
        control = f.alternate('unrelated/'+path.name)
        peer = f.read(repo=control)
        fresh = f.alternate(ref['relative_path'])
        self.assertEqual(self._ledger(ref,parent,path)['owners'],[ka])
        path.unlink()
        os.link(f.r,path)
        retained = tuple(core._SOURCES)
        result.update(parent=parent, A=ka, B=kb, path=str(path), ref=ref,
                      inputs=self._files(f), before=self._members())
        first,event = self._interrupt_read(f,fresh,path,change,line,ref)
        result.update(first=first,event=event, after=self._members(),
                      initial=self._ledger(ref,parent,path), observed=self._sightings(f,ref,path),
                      parent_at_failure=self._id(d) if d.exists() else None)
        if change=='same_name_replacement':
            result['replacement'] = self._ledger(ref,self._id(d),path)
            self.assertNotEqual(result['parent_at_failure'],parent)
        if change=='displaced':
            self.assertFalse(os.path.lexists(d))
        if change!='stable':
            self.assertEqual(self._id(moved),parent)
            self.assertTrue((moved/path.name).samefile(f.r))
            (moved/path.name).unlink()
            if d.exists():
                d.rename(f.root/'substitute')
            moved.rename(d)
        result.update(restored=self._id(d),leaf_missing=not os.path.lexists(path))
        self.assertEqual(result['restored'],parent)
        self.assertTrue(result['leaf_missing'])

        # On uncorrected R09, capture the observable loss of Q before checking
        # any new internal record. A missing record alone is not the counterexample.
        second = f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=fresh))
        result.update(second=self._error(second),second_flags=self._members(),
                      after_history=self._ledger(ref,parent,path),
                      after_observed=self._sightings(f,ref,path),
                      Q=self.check_view(sibling),other_root=self.check_view(independent))
        self.assertEqual((result['Q'],result['other_root']),('CURRENT','CURRENT'))
        self.assertEqual(set(retained),set(core._SOURCES))
        self.assertEqual(result['before'],result['after'])
        self.assertEqual(result['before'],result['second_flags'])
        self._missing(first)
        self._missing(result['second'])
        self.assertFalse(second.evidence.get('p1_observations'))
        self.assertEqual(self._id(f.q),a)
        self.assertEqual(self._sha(f.q.read_bytes()),ref['sha256'])
        self.assertEqual(self._id(f.r),b)
        stages = ['stamp'] if line==147 else ['stamp','final']
        self.assertEqual(first['evidence']['p1_observations'],
                         [dict(device=str(b[0]),file_id=str(b[1]),stage=s,resolved_path=str(path))
                          for s in stages])
        self.assertEqual(result['observed'],[dict(source_ref=ref,path=str(path),stage=s,key=kb)
                                             for s in sorted(stages)])
        self.assertEqual(result['observed'],result['after_observed'])
        self.assertEqual(result['initial']['owners'],sorted([ka,kb]) if change=='stable' else [ka])
        self.assertEqual(result['initial'],result['after_history'])
        if change=='same_name_replacement':
            self.assertEqual(result['replacement']['owners'],[])

        # A separate directory with an unambiguous owner must still revoke once.
        positive.unlink()
        for label, count in [('unique',1),('again',0)]:
            e = f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=control))
            result[label] = self._error(e)
            self.assertEqual(e.evidence['identity_basis'],'FROZEN_DIRECTORY_ENTRY')
            self.assertEqual(e.evidence['matched_instances'],count)
            self.assertTrue(peer.source.invalidated)
        sibling.verify_current()
        independent.verify_current()
        result['repeat'] = self._error(f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=fresh)))
        self._missing(result['repeat'])
        sibling.verify_current()
        # Existing-snapshot revocation is a separate contract. Retire the Q view
        # first so a deliberate recheck of old P is not confused with a fresh read.
        del retained, sibling
        f.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)
        result['old_first'] = old.source.first_failure
        weak = weakref.ref(old.source)
        del old
        gc.collect()
        self.assertIsNone(weak())
        new_q = f.read(repo=f.alternate(f.q.name))
        result['post_gc'] = self._error(f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=fresh)))
        self._missing(result['post_gc'])
        self.assertEqual(self._sightings(f,ref,path),result['observed'])
        new_q.verify_current()
        independent.verify_current()

    def test_A01_parent_transition(self):
        for i, directory in enumerate(('stable','displaced','same_name_replacement')):
            for j, line in enumerate((147,154),1):
                tag = f'T2-{2*i+j:02}'
                with self.subTest(case_id=tag):
                    params = dict(directory=directory,p1_line=line,restore_same_d=True,leaf='absent')
                    self._case(tag,params,self._transition)

    def _shared_descriptor(self, f, result, out):
        import json
        param = result['parameters']
        order, trigger = param['creation'],param['trigger']
        removed = param['descriptor']=='removed'
        data = f.root/'descriptor.json'
        original = data.read_bytes()
        d = self._id(data)
        other = f.read(repo=f.alternate(f.q.name,'RESOURCE_ROOT'))
        targets = {'A':f.q,'B':f.r}
        views, identities = {}, {}
        for name in order:
            f.relink(targets[name])
            view = f.read()
            views[name] = view
            identities[name] = f.identity(view)
            for item in identities[name]:
                ref = item['source_ref']
                location = f.root/ref['relative_path']
                dev, ino = self._id(location)
                self.assertEqual((item['device'],item['file_id']),(str(dev),str(ino)))
                self.assertEqual(self._sha(location.read_bytes()),ref['sha256'])
            self.assertEqual(identities[name][0]['file_id'],str(self._id(targets[name])[1]))
        self.assertEqual(''.join(views),order)
        a,b = views['A'],views['B']
        self.assertEqual(a.source.digest,b.source.digest)
        self.assertNotEqual(identities['A'][0]['file_id'],identities['B'][0]['file_id'])
        self.assertEqual(identities['A'][0]['source_ref'],identities['B'][0]['source_ref'])
        self.assertEqual(identities['A'][1:],identities['B'][1:])
        self.assertEqual({i['source_ref']['relative_path'] for i in identities['A'][1:]},
                         {'descriptor.json','index.csv'})
        f.relink(targets[trigger])
        result.update(inputs=self._files(f),order=list(views),trigger=trigger,
                      identities=identities, digest=a.source.digest, descriptor_id=d,
                      event_label=result['case_id']+'-shared-fault')
        if removed:
            data.unlink()
            self.assertFalse(os.path.lexists(data))
            actual = None
        else:
            data.write_bytes(original+b' ')
            actual = self._sha(data.read_bytes())
            self.assertNotEqual(actual,f.descriptor_ref.sha256)
            self.assertEqual(self._id(data),d)
        result['actual_sha256'] = actual
        err = f.expect('FACT_SNAPSHOT_INVALIDATED',views[trigger].verify_current)
        first = {key:v.source.first_failure for key,v in views.items()}
        result.update(first=first, trigger_error=self._error(err))
        self.assertTrue(a.source.invalidated and b.source.invalidated)
        other.verify_current()
        self.assertEqual(first['A']['first_failure_time'],first['B']['first_failure_time'])
        self.assertNotEqual(first['A']['failure_id'],first['B']['failure_id'])
        self.assertEqual(first['A']['first_source_error'],first['B']['first_source_error'])
        for key,entry in first.items():
            fault = entry['first_source_error']
            self.assertEqual(entry['source_identities'],identities[key])
            self.assertEqual(entry['source_snapshot_id'],views[key].source.digest)
            self.assertEqual(entry['first_failure_time'],entry['first_detected_at_utc'])
            self.assertEqual(fault['source_ref'],asdict(f.descriptor_ref))
            self.assertEqual((fault['identity_basis'],fault['matched_instances']),('SNAPSHOT',2))
            self.assertEqual(entry['index_identity']['source_ref'],asdict(f.index_ref))
            self.assertEqual(entry['descriptor_identity']['source_ref'],asdict(f.descriptor_ref))
            observations = [o for o in entry['source_observations'] if o['dependency_role']=='DESCRIPTOR']
            self.assertEqual(len(observations),1)
            obs = observations[0]
            self.assertEqual(obs['phase'],'POST_FAILURE_DIAGNOSTIC_ONLY')
            self.assertEqual(obs['source_ref'],asdict(f.descriptor_ref))
            self.assertEqual(obs['expected_sha256'],self._sha(original))
            self.assertEqual(obs['actual_sha256'],actual)
            if removed:
                self.assertEqual((fault['failure_stage'],fault['type']),('STAT','FileNotFoundError'))
                self.assertEqual(entry['cause_chain'][1]['type'],'FileNotFoundError')
                self.assertEqual((obs['state'],obs['dependency_status']),('MISSING','MISSING'))
            else:
                self.assertEqual((fault['failure_stage'],fault['type']),('READ','SourceReadError'))
                self.assertEqual(fault['code'],'SOURCE_SHA_MISMATCH')
                self.assertEqual(entry['reason_code'],fault['code'])
                self.assertIn(fault['code'],[node['code'] for node in entry['cause_chain']])
                self.assertEqual(obs['dependency_status'],'PRESENT_MISMATCH')
            raw = json.dumps(dict(source_snapshot_id=views[key].source.digest,
                                  detected_at=entry['first_failure_time'],source_identities=identities[key]),
                             ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf8')
            self.assertEqual(entry['failure_id'],self._sha(raw))

        # A real create-only publication failure must not affect either snapshot.
        blocked = f.out/'occupied.json'
        with blocked.open('xb') as stream:
            stream.write(b'{}')
        failure = views[trigger].persist_failure(blocked)
        result['failed_write'] = failure
        self.assertEqual(blocked.read_bytes(),b'{}')
        self.assertEqual(failure['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(failure['persistence_error']['type'],'FileExistsError')
        self.assertEqual(failure['first_failure'],first[trigger])
        self.assertTrue(a.source.invalidated and b.source.invalidated)
        for name,v in views.items():
            f.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
            self.assertEqual(v.source.first_failure,first[name])
        files, exports = {}, {}
        result['receipts'] = {}
        for name,v in views.items():
            dest = f.out/(name+'.json')
            receipt = v.persist_failure(dest)
            self.assertEqual(receipt['persistence_status'],'EVIDENCE_PERSISTED')
            files[name] = dest
            raw = dest.read_bytes()
            self.assertEqual(json.loads(raw),first[name])
            self.assertEqual(raw,core.canonical(first[name]))
            result['receipts'][name] = dict(path=dest.relative_to(out).as_posix(),
                       sha256=self._sha(raw),status=receipt['persistence_status'],
                       failure_id=first[name]['failure_id'])
            exports[name] = v.export_evidence()
            self.assertEqual(exports[name]['first_failure'],first[name])
            self.assertEqual(exports[name]['source_identities'],identities[name])
        altered = views[trigger].export_evidence()
        altered['source_identities'][0]['file_id'] = 'forged'
        altered['first_failure']['source_identities'][0]['source_ref']['root'] = 'wrong'
        altered['first_failure']['first_source_error']['type'] = 'changed'
        altered['first_failure']['cause_chain'][0]['message'] = 'changed'
        data.write_bytes(original)
        restored = f.read()
        restored.verify_current()
        other.verify_current()
        for name,v in views.items():
            f.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
            self.assertEqual(v.export_evidence(),exports[name])
            self.assertEqual(v.source.first_failure,first[name])
            self.assertEqual(json.loads(files[name].read_bytes()),first[name])
        result['normalized'] = dict(revoked=sorted(k for k,v in views.items() if v.source.invalidated),
            own_identity={k:first[k]['source_identities']==identities[k] for k in views},
            status=obs['dependency_status'],cause=fault['type'],write_error=failure['persistence_status'],
            unchanged={k:v.export_evidence()==exports[k] for k,v in views.items()},
            other=self.check_view(other),fresh=self.check_view(restored))
        self.assertEqual((result['normalized']['other'],result['normalized']['fresh']),('CURRENT','CURRENT'))

    def test_A02_order_and_export(self):
        baseline = {}
        n = 0
        for order in ('AB','BA'):
            for trigger in ('A','B'):
                for fault in ('removed','in_place_drift'):
                    n += 1
                    tag = f'T3-{n:02}'
                    with self.subTest(case_id=tag):
                        params = dict(creation=order,trigger=trigger,descriptor=fault)
                        report = self._case(tag,params,self._shared_descriptor)
                        row = report['normalized']
                        self.assertEqual(row,baseline.setdefault(fault,row))
                        self.assertEqual(row['revoked'],['A','B'])
                        self.assertEqual(row['own_identity'],{'A':True,'B':True})
                        self.assertEqual(row['unchanged'],{'A':True,'B':True})

    def _product(self, f, result, out):
        import json
        from ecommerce_visual.product_facts.task_facts import TaskFactRequirements
        from test_product_fact_core import ProductFactCoreTests
        payload = dict(id='P',product_id='P',version='R1',material='cotton',color='black',
                       structure='woven',unmapped={'flags':[True,1,None,2.5,'1'],'empty':''})
        f.build([dict(id='P',payload=payload)])
        f.desc = json.loads((f.root/'descriptor.json').read_bytes())
        f.r.write_bytes(f.p.read_bytes())
        self.assertTrue(f.p.samefile(f.q))
        repo = ProductFactCoreTests.sku_repo(f,records=[dict(sku_id='S1',product_id='P',
                pieces=1,label='单只装',size_or_spec='M',color='black')])
        fields = (core.FactField('product_id','/id'),core.FactField('structure','/structure'),
                  core.FactField('color','/color'),core.FactField('material','/material'),
                  core.FactField('sku_id','/sku_id',origin='SKU'),
                  core.FactField('pieces','/packaging/pieces_per_sales_unit','INTEGER','SKU'),
                  core.FactField('size_or_spec','/size_or_spec',origin='SKU'))
        d = f.root/'D'
        d.mkdir()
        p = d/'P.json'
        os.link(f.q,p)
        broken = f.alternate('D/P.json')
        old = f.read(repo=broken)
        ref = f.identity(old)[0]['source_ref']
        root_id = self._id(d)
        stable = [x for x in f.root.iterdir() if x.is_file()]
        raw = {x.name:x.read_bytes() for x in stable}
        result.update(inputs=self._files(f), phases={})
        gate = TaskFactRequirements()
        self.assertEqual(gate.required('MAIN'),('product_id',))
        def typed(value):
            if type(value) is dict:
                return {k:typed(v) for k,v in value.items()}
            if type(value) is list:
                return [typed(v) for v in value]
            return [type(value).__name__,value]

        def sample(phase):
            self.assertEqual({x.name:x.read_bytes() for x in stable},raw)
            p1 = reader.ProductSourceReader(roots=f.binding['roots'])
            desc = p1.load_descriptor(f.descriptor_ref)
            index = p1.inspect_index(desc)
            self.assertEqual(len(index.rows),1)
            self.assertEqual(len(index.rows[0]),7)
            master = p1.read_master(desc,index.rows[0])
            self.assertEqual(master.evidence.raw,raw[f.p.name])
            self.assertEqual(master.product_id,'P')
            view = f.read(fields,repo=repo,sku_id='S1')
            view.verify_current()
            source = view.source.to_dict()
            self.assertEqual(view.source.original_bytes(),raw[f.p.name])
            self.assertEqual(view.source.original_bytes('SKU'),raw['skus.json'])
            product, sku = source['product'],source['sku']
            self.assertEqual(typed(product['source_payload']),typed(payload))
            self.assertEqual((product['product_id'],sku['product_id'],sku['sku_id']),('P','P','S1'))
            self.assertEqual(sku['product_master_ref'],asdict(master.evidence.source))
            self.assertEqual(sku['source'],asdict(f.sku_ref))
            self.assertEqual(sku['ownership_review_ref']['sha256'],self._sha(raw['sku_review_0.json']))
            self.assertTrue(sku['master_applicability'])
            self.assertTrue(sku['field_sources'])
            self.assertEqual(sku['authority_state'],'PINNED_SYNTHETIC_EVIDENCE_ONLY')
            self.assertEqual((product['authorization'],product['fact_authority'],sku['authorization']),
                             ('NOT_EVALUATED',)*3)
            decision = gate.evaluate(view,'MAIN')
            self.assertEqual((decision['required'],decision['decision']),(['product_id'],'BLOCKED'))
            self.assertEqual(set(decision['blockers']),{'product_id'})
            for packet in (view.to_dict(),decision):
                self.assertIs(packet['production_ready'],False)
                self.assertIs(packet['generation_authorized'],False)
            self.assertEqual(view.to_dict()['fact_authority'],'NOT_EVALUATED')
            expected = ['P','woven','black','cotton','S1',1,'M']
            self.assertEqual(len(view.facts),len(expected))
            for field,fact,value in zip(fields,view.facts,expected):
                row = fact.to_dict()
                path = ('/records/0' if field.origin=='SKU' else '')+field.pointer
                origin = source['originals'][field.origin]['source_ref']
                self.assertEqual(row['source_field'],path)
                self.assertEqual(row['source_ref'],origin)
                self.assertEqual(row['source_sha256'],self._sha(raw[origin['relative_path']]))
                self.assertEqual(row['source_version'],origin['version'])
                self.assertEqual(typed(row['authoritative_value']),typed(value))
                self.assertEqual(row['evidence_status'],'UNVERIFIED')
                self.assertEqual(fact.audit()['validation_status'],'NOT_RUN')
                self.assertEqual(fact.audit()['fact_authority'],'NOT_EVALUATED')
            data = dict(raw_sha={x.name:self._sha(x.read_bytes()) for x in stable},
                        typed={k:typed(json.loads(v)) for k,v in raw.items() if k.endswith('.json')},
                        row=index.rows[0], master=asdict(master.evidence.source),
                        snapshot=repo.snapshot_id, export=view.export_evidence(), main=decision)
            result['phases'][phase] = data
            self.assertEqual(core.canonical(data),core.canonical(result['phases']['before']))
            return view

        q = sample('before')
        p.unlink()
        os.link(f.r,p)
        first,event = self._interrupt_read(f,broken,p,'displaced',147,ref)
        result.update(first=first,event=event)
        self._missing(first)
        q.verify_current()
        sample('rejected')
        (f.root/'away'/p.name).unlink()
        (f.root/'away').rename(d)
        self.assertEqual(self._id(d),root_id)
        self.assertFalse(os.path.lexists(p))
        missing = f.expect('SOURCE_UNAVAILABLE',lambda:f.read(repo=broken))
        result.update(missing=self._error(missing), Q=self.check_view(q))
        self.assertEqual(result['Q'],'CURRENT')
        self._missing(result['missing'])
        sample('restored')
        result['differences'] = []
        f.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)
        os.link(f.q,p)
        f.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)
        self.assertEqual({x.name:x.read_bytes() for x in stable},raw)

    def test_A01_product_invariance(self):
        with self.subTest(case_id='T4-01'):
            self._case('T4-01',dict(profile='synthetic_only',product_id='P',sku_id='S1',main='MAIN'),
                       self._product)
