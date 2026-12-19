"""PC01 R09.3. Real synthetic files, the existing isolated dependency harness only."""
import os
import sys
from pathlib import Path
from unittest import TestCase

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product import reader
import test_pc01_r09_sources as history


class AcquisitionContinuity(TestCase):
    def test_completed_read_then_renamed_missing_entry(self):
        # Keep the physical fixture, without inheriting or invoking prior tests.
        f = history.prior.PhysicalCases('test_A01_moved_B_denied_then_missing')
        self.addCleanup(f.doCleanups)
        f.setUp()
        old_dir, new_dir, away = (f.root / name for name in ('D', 'E', 'moved'))
        old_dir.mkdir()
        p = old_dir / f.p.name
        os.link(f.q, p)
        oid = history.HandleCases._id
        directory, a, b = oid(old_dir), oid(f.q), oid(f.r)
        self.assertNotEqual(a, b)
        self.assertEqual(f.q.read_bytes(), f.r.read_bytes())
        repo = f.alternate('D/' + p.name)
        old = f.read(repo=repo)
        sibling = f.read(repo=f.alternate(f.q.name))
        p.rename(f.root/'old_link')
        os.link(f.r, p)
        old_dir.rename(new_dir)
        other = f.alternate('E/' + p.name)
        ref = f.identity(old)[0]['source_ref']
        lines = Path(core.__file__).read_text(encoding='utf8').splitlines()
        points = [n for n, line in enumerate(lines, 1)
                  if line.strip().startswith('ev = ProductSourceReader.read_verified(ctx.reader,ref,')]
        self.assertEqual(len(points), 1)
        stamps = []
        inputs = history.HandleCases._files(f)

        def interrupt(frame, event, value):
            if frame.f_code is reader.ProductSourceReader.read_verified.__code__:
                if event == 'return' and value and value.source.relative_path == 'E/' + p.name:
                    stamps.append(frame.f_locals['final'])
            elif frame.f_code is core._read_source_once.__code__:
                if event == 'line' and frame.f_lineno == points[0] and stamps:
                    self.assertEqual(stamps[-1][:2], b)
                    new_dir.rename(away)
            else:
                return None
            return interrupt

        previous = sys.gettrace()
        try:
            sys.settrace(interrupt)
            first = f.expect('SOURCE_UNAVAILABLE', lambda: f.read(repo=other))
        finally:
            sys.settrace(previous)
        self.assertEqual(len(stamps), 1)
        self.assertEqual(first.evidence['matched_instances'], 0)
        (away / p.name).rename(f.root/'removed_leaf')
        away.rename(old_dir)
        self.assertEqual(oid(old_dir), directory)
        second = f.expect('SOURCE_UNAVAILABLE', lambda: f.read(repo=repo))
        self.assertEqual(second.evidence['source_identity_status'], 'UNVERIFIED')
        self.assertEqual(second.evidence['matched_instances'], 0)
        sibling.verify_current()
        os.link(f.q, p)
        old.verify_current()
        self.assertEqual(oid(f.q), a)
        self.assertEqual(oid(f.r), b)
        self.assertEqual(history.HandleCases._sha(p.read_bytes()), ref['sha256'])
        f.record('continuity', dict(inputs=inputs, outputs=history.HandleCases._files(f),
                 root=str(f.root), paths=[str(x) for x in (old_dir,new_dir,away,old_dir)],
                 parent=directory, A=a, B=b, source=ref, stamps=stamps,
                 first=first.evidence, second=second.evidence, expected_matches=0,
                 Q='CURRENT', restored='CURRENT'))
