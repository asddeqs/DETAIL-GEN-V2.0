"""Persistent, immutable fitting work orders. Live asset admission stays with the host."""
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
import sqlite3
from uuid import uuid4

from ecommerce_visual.rendering.product_fitter import FitDispatch, FitError, FitRequest


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _binding(request):
    """Store geometry and content identities without duplicating authoritative asset bytes."""
    def geometry(value):
        return dict(image_sha256=value.image_sha256, view=value.view, region=value.region,
                    anchors=value.anchors, mask_sha256=value.mask.sha256)

    return dict(dispatch=asdict(request.dispatch), product_id=request.product_id,
                photo_product_id=request.product.product_id, category=request.product.category,
                photo_sha256=request.product.photo.sha256, product_geometry=geometry(request.product.geometry),
                model_sha256=request.model.sha256, model_geometry=geometry(request.model_geometry),
                policy=asdict(request.policy))


class ProductFitOrders:
    """Host-owned SQLite store, with a fresh independent asset resolver for every read."""

    def __init__(self, database, resolve_current):
        self.database = database
        self.resolve_current = resolve_current
        with closing(sqlite3.connect(database)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS fit_order (
                order_id TEXT PRIMARY KEY, confirmation TEXT UNIQUE NOT NULL, product_id TEXT NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS fit_task (
                task_id TEXT PRIMARY KEY, run_id TEXT UNIQUE NOT NULL, order_id TEXT NOT NULL,
                line TEXT NOT NULL, slot TEXT NOT NULL, binding BLOB NOT NULL,
                binding_sha TEXT NOT NULL, template_sha TEXT NOT NULL,
                UNIQUE(order_id, line, slot), FOREIGN KEY(order_id) REFERENCES fit_order(order_id))''')

    def reserve(self, confirmation, product_id):
        if not all(type(value) is str and value.strip() for value in (confirmation, product_id)):
            raise FitError('Confirmed order and product required')
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT order_id, product_id FROM fit_order WHERE confirmation=?',
                             (confirmation,)).fetchone()
            if row is not None:
                if row[1] != product_id:
                    raise FitError('Confirmation belongs to another product')
                return row[0]
            order_id = uuid4().hex
            db.execute('INSERT INTO fit_order VALUES (?,?,?)', (order_id, confirmation, product_id))
            return order_id

    def freeze(self, request, template_sha):
        if (type(request) is not FitRequest or type(request.dispatch) is not FitDispatch
                or request.product.product_id != request.product_id
                or type(template_sha) is not str or len(template_sha) != 64
                or any(c not in '0123456789abcdef' for c in template_sha)):
            raise FitError('Invalid fitting task or template identity')
        d = request.dispatch
        if (d.line not in ('MAIN', 'CAROUSEL', 'DETAIL')
                or any(type(value) is not str or not value.strip()
                       for value in (d.work_order_id, d.task_id, d.run_id, d.slot))):
            raise FitError('Incomplete dispatch')
        raw = _canonical(_binding(request))
        row = (d.task_id, d.run_id, d.work_order_id, d.line, d.slot, raw, sha256(raw).hexdigest(), template_sha)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            owner = db.execute('SELECT product_id FROM fit_order WHERE order_id=?', (d.work_order_id,)).fetchone()
            if owner != (request.product_id,):
                raise FitError('Order belongs to another product')
            prior = db.execute('SELECT * FROM fit_task WHERE task_id=?', (d.task_id,)).fetchone()
            if prior is not None:
                if prior != row:
                    raise FitError('Frozen fitting task changed')
                return
            try:
                db.execute('INSERT INTO fit_task VALUES (?,?,?,?,?,?,?,?)', row)
            except sqlite3.IntegrityError as exc:
                raise FitError('Run or order slot already assigned') from exc

    def _read(self, dispatch):
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute('''SELECT binding, binding_sha, template_sha FROM fit_task
                WHERE task_id=? AND run_id=? AND order_id=? AND line=? AND slot=?''',
                (dispatch.task_id, dispatch.run_id, dispatch.work_order_id, dispatch.line, dispatch.slot)).fetchone()
        if row is None or sha256(row[0]).hexdigest() != row[1]:
            raise FitError('Fitting task missing or changed')
        return row

    def read(self, dispatch):
        raw, _, _ = self._read(dispatch)
        request = self.resolve_current(dispatch)
        if type(request) is not FitRequest or _canonical(_binding(request)) != raw:
            raise FitError('Live inputs differ from frozen fitting task')
        return request

    def check_template(self, dispatch, template_sha):
        if self._read(dispatch)[2] != template_sha:
            raise FitError('Template differs from frozen fitting task')
