"""VP05-VP02-JOINT-CONTRACT-R01. Offline trusted fixture host only."""
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from threading import RLock
from weakref import WeakValueDictionary
from uuid import uuid4
from soft_sources import bind_references

from param_rules import RULES, validate, validate_scope, _number
from profile_rules import profile, require, same, encode, catalog, BASE_FILE, PROFILE_VERSION

VERSION = 'VISUAL_PARAMETER_BINDING_R01_1'
FIELDS = set(catalog(BASE_FILE)['parameter_fields'])
RIM = 'lighting.rim_light_enabled'
DIRECTION = 'lighting.rim_light_direction'
OCC = ('composition.subject_occupancy', 'composition.product_occupancy')
SUBJECTS = {'PERSON':('PERSON','MODEL'), 'PRODUCT':('PRODUCT','GOODS'),
            'AUX':('PERSON','AUXILIARY'), 'PART':('PART','DETAIL'), 'FRAME':('FRAME',None)}
LIGHTS = {'K':('KEY','SOFTBOX'), 'F':('FILL','REFLECTOR'), 'R':('RIM','STRIP'),
          'A':('AMBIENT','WINDOW'), 'F2':('FILL','PANEL')}


def digest(data):
    return sha256(encode(data)).hexdigest()


def valid_id(value):
    return type(value) is str and value.isprintable() and value.strip() == value and value.upper() not in (
        '', 'NONE', 'N/A', 'UNKNOWN', 'UNSPECIFIED', 'NULL')


def check_context(ctx):
    line = ctx['production_line']
    fields = set(profile(line)['scope_keys']) | {'production_line'}
    if line == 'CAROUSEL':
        fields.update(('composition_id','carousel_task_id'))
    require(set(ctx) == fields and all(map(valid_id, ctx.values())), 'SCOPE')
    return line


def address(key):
    # Instance suffixes select a plan entry, never a new parameter definition.
    require(type(key) is str and valid_id(key), 'ADDRESS')
    path = key.partition('@')[0]
    require(path in RULES, 'UNKNOWN_PARAMETER')
    return path


CROP = 'composition.crop_boundary'
METHOD = 'visible_union_area/crop_area'
BASIS_VERSION = 'JR-R02/1'


class Layout:
    """One trusted synthetic canvas. No image decoding or external lookup."""
    def __init__(self, line, routes=None, crops=None, *, scope=None, aliases=None, asset=None):
        self.line = line
        self.soft_sources = {}
        self.scope = deepcopy(scope)
        if scope is not None:
            require(check_context(scope)==line, 'SCOPE')
        self.routes = deepcopy(routes or {})
        require(type(self.routes) is dict,'ROUTES')
        self.source_sha = None  # N/A for the original synthetic canvas
        if asset is not None:
            require(type(asset) is dict and set(asset) == {'bytes','sha256','path'} and
                    type(asset['bytes']) is bytes and asset['bytes'] and valid_id(asset['path']),
                    'ASSET_FIELDS')
            self.source_sha = sha256(asset['bytes']).hexdigest()
            require(self.source_sha == asset['sha256'], 'ASSET_SHA')
        self.crops = {'FULL':(0,0,800,1000)}
        for name, box in (crops or {}).items():
            require(valid_id(name) and name != 'FULL' and type(box) in (list,tuple) and len(box)==4 and
                    all(type(v) is int for v in box), 'CROP_SCOPE')
            x,y,w,h = box
            require(0<=x<x+w<=800 and 0<=y<y+h<=1000, 'CROP_SCOPE')
            self.crops[name] = tuple(box)
        # Aliases may name only live crops in this plan. No per-alias frame overrides.
        self.names = {name:name for name in self.crops}
        links = deepcopy(aliases) if aliases is not None else {}
        require(type(links) is dict and not self.names.keys() & links.keys(), 'ALIAS')
        for name, target in links.items():
            if type(target) is dict:
                # Optional typed reference to this immutable plan, never a frame override.
                require(set(target)=={'name','scope','coordinate_frame','transformation_chain',
                                      'source_asset_sha256'}, 'ALIAS_FIELDS')
                require(self.scope is not None and same(target['scope'],self.scope), 'ALIAS_SCOPE')
                require(target['source_asset_sha256']==self.source_sha, 'ALIAS_SOURCE')
                require(target['coordinate_frame']=='SIM-800x1000-px' and
                        same(target['transformation_chain'],[]), 'CONTRACT_UNRESOLVED')
                target = links[name] = target['name']
            require(valid_id(name) and valid_id(target), 'ALIAS')
        for name in links:
            seen, node = set(), name
            while node not in self.names:
                require(node not in seen, 'ALIAS_CYCLE')
                require(node in links, 'INACTIVE_CROP')
                seen.add(node)
                node = links[node]
            self.names[name] = self.names[node]
        for name in self.routes:
            self.route(name)

    def crop(self, name, values):
        box = self.crops[name]
        if name == 'FULL':
            keys = [k for k in values if address(k) == CROP]
            require(len(keys) <= 1, 'AMBIGUOUS_CROP')
            if keys:
                key = keys[0]
                require(self.route(key) == ('FRAME',None,'FULL'), 'CROP_SCOPE')
                pair = values[key]
                require(type(pair) is list and len(pair)==2, 'VALUE_UNIT')
                validate(CROP,*pair)
                box = tuple(pair[0][k] for k in ('x','y','width','height'))
        return dict(source_asset_sha256=self.source_sha,
                    coordinate_frame='SIM-800x1000-px', transformation_chain=[],
                    measurement_geometry=list(box))

    def basis(self, target, unit, crop):
        # A frame has exactly one source and one coordinate convention.
        # Never partition a conflict group by a route, alias or revision.
        require(self.scope is not None, 'SCOPE')
        require(unit=='%', 'CONTRACT_UNRESOLVED')
        body = dict(**crop, canonical_crop_identity=digest(crop), scope=deepcopy(self.scope),
                    subject_id=target, measurement_definition=METHOD,
                    denominator='crop_area', measurement_unit=unit,
                    measurement_version=BASIS_VERSION)
        return dict(**body, measurement_basis_identity=digest(body))

    def route(self, key):
        path = address(key)
        require('@' not in key or key in self.routes, 'UNBOUND_INSTANCE')
        light = None
        target = 'FRAME'
        if path.startswith('lighting.'):
            light = {'fill':'F','rim':'R','ambient':'A'}.get(path.split('.')[1].split('_')[0],'K')
        if path.startswith('composition.subject_'):
            target = 'PRODUCT' if self.line == 'SKU' else 'PERSON'
        if path.startswith('material_presentation.') or path in (OCC[1], 'color.color_protection'):
            target = 'PRODUCT'
        route = self.routes.get(key,(target,light,'FULL'))
        require(type(route) in (tuple,list) and len(route)==3,'UNKNOWN_SCOPE')
        target, light, crop = route
        require(valid_id(target) and valid_id(crop), 'UNKNOWN_SCOPE')
        require(target in SUBJECTS and crop in self.names, 'UNKNOWN_SCOPE')
        crop = self.names[crop]
        require((light in LIGHTS if path.startswith('lighting.') else light is None), 'LIGHT_SCOPE')
        require(crop=='FULL' or path in OCC, 'CROP_SCOPE')
        if not path.startswith(('composition.subject_', 'material_presentation.')) and path not in (
                OCC[1], 'color.color_protection'):
            require(target=='FRAME','FRAME_TARGET')
        return target, light, crop

    def describe(self, key, unit, values):
        p = address(key)
        t,l,c = self.route(key)
        kind, role = SUBJECTS[t]
        lr,lt = LIGHTS.get(l,(None,None))
        basis = None
        if (unit in ('%','lx') and p not in OCC) or p == 'camera.camera_height':
            basis = 'SIM-BASIS-' + digest([t,l,p,unit])[:16]
        crop = self.crop(c,values) if p in OCC else None
        # Profile.check_targets also uses a detached Layout for local checks.
        # Only a scoped ledger can export a usable measurement basis.
        measurement = self.basis(t,unit,crop) if crop and self.scope is not None else None
        source = self.soft_sources.get(key)
        provenance = dict(soft_reference_sha256=source['reference_sha256'],
                          soft_reference_kind=source['reference_kind']) if source else {}
        return dict(**provenance, subject_id=t if role else None, subject_type=kind if role else None,
                    subject_role=role, light_source_id=l, light_role=lr, light_source_type=lt,
                    measurement_scope=dict(target=t, unit=unit, basis_ref=basis,
                        method='visible_union_area/crop_area' if p in OCC else RULES[p]['value_schema']['measurement'],
                        crop=crop["measurement_geometry"] if crop else None,
                        canonical_crop_identity=digest(crop) if crop else None, basis=measurement))

    def check(self, values):
        # Separate independently specified crops, including aliases of the same rectangle.
        groups, refs, origins = {}, {}, {}
        if any(address(k)==OCC[1] for k in values):
            for key in values:
                if address(key)==OCC[0]:
                    require(key in self.routes,'AMBIGUOUS_SUBJECT')
        for key, pair in values.items():
            path = address(key)
            require(type(pair) is list and len(pair)==2, 'VALUE_UNIT')
            v,u = pair
            validate(path,v,u)
            scope = self.describe(key,u,values)
            m = scope['measurement_scope']
            t,l,b = m['target'],scope['light_source_id'],m['basis_ref']
            group = m['canonical_crop_identity']
            if b:
                refs[b] = [t,l,path,u]
            identity = (group,t,l,path)
            if identity in origins:
                old = origins[identity]
                raise ValueError(f'DUPLICATE_OR_CONFLICT {t} {l} {old}={values[old]} {key}={pair}')
            origins[identity] = key
            groups.setdefault(group,[]).append(dict(path=path,target=t,light_id=l,basis_ref=b,value=v,unit=u))
        for group in groups.values():
            validate_scope(group,target_kinds={k:v[0] for k,v in SUBJECTS.items()},
                           light_roles={k:v[0] for k,v in LIGHTS.items()},
                           canvas=dict(width=800,height=1000),references=refs)


def obligation(rule, condition=None, otherwise='OPTIONAL'):
    require(rule in ('REQUIRED','OPTIONAL','CONDITIONAL','NOT_APPLICABLE'), 'REQUIREDNESS')
    if rule == 'CONDITIONAL':
        require(type(condition) is bool and otherwise in ('OPTIONAL','NOT_APPLICABLE'), 'PENDING_CONDITION')
        return 'REQUIRED' if condition else otherwise
    return rule


# Trusted only inside the synthetic host process. No snapshot can register itself.
_LIVE = WeakValueDictionary()
_DIRECTORY_LOCK = RLock()
CONTENT_ALGORITHM = 'SHA256-CANONICAL-JSON-R01'


def verify_snapshot(row):
    """Verify transport integrity alone. Selection also needs an authoritative head."""
    require(type(row) is dict and row.get('content_algorithm') == CONTENT_ALGORITHM,
            'SNAPSHOT_ALGORITHM')
    body = {k:v for k,v in row.items() if k != 'content_sha256'}
    require(row.get('content_sha256') == digest(body), 'SNAPSHOT_DIGEST')
    return True


def _owner(token):
    with _DIRECTORY_LOCK:
        owner = _LIVE.get(token) if type(token) is str else None
        require(owner is not None, 'UNKNOWN_LEDGER')
        return owner


class Ledger:
    """One synthetic specification per trusted scope. Only the host constructs and reviews.
    Untrusted callers can submit a proposal, never issue a review or change the plan.
    """
    def __init__(self, context, initial, *, facts, policy=None, routes=None, crops=None,
                 legacy=(), version=VERSION, aliases=None, asset=None, reference_assets=None):
        require(version==VERSION,'POLICY_VERSION')
        line = check_context(context)
        self._profile = profile(line)
        self._ctx = deepcopy(context)
        self._layout = Layout(line,routes,crops,scope=context,aliases=aliases,asset=asset)
        require(type(facts) is dict and valid_id(facts.get('source_ref')) and
                same(facts['scope'],context) and all(k in facts and facts[k] not in ('',None)
                for k in catalog(BASE_FILE)['fact_keys']) and (line!='SKU' or facts['sku_spec']==context['sku_id'])
                and facts['status']=='SYNTHETIC_VERIFIED','FACT_BINDING')
        self._facts = deepcopy(facts)
        self._policy = deepcopy(policy or {})
        self._locks = set(legacy)
        # Serialize publication, mutation and selection across competing live ledgers.
        self._lock = _DIRECTORY_LOCK
        self._tick = 0
        self._id = uuid4().hex
        self._log = ()
        self._issued = {}
        self.revoked = set()
        self.diagnostics = []
        for key in self._locks:
            require(key in initial,'ORIGINAL_CONFIRMATIONS')
        for key in self._policy:
            self._layout.route(key)
            require(set(self._policy[key]) <= {'requiredness','condition','otherwise','level','locked','limits','reference','reference_sha256'},'POLICY')
            self.policy(key)
        for k in initial:
            if self.policy(k)[3]:
                if self.policy(k)[2]=='HARD':
                    self._locks.add(k)
        self._layout.soft_sources = bind_references(self._policy,reference_assets)
        self._check(initial)
        initial_row = self._snapshot(initial, None, None, False)
        self._log = (encode(initial_row),)
        self._anchors = (initial_row['content_sha256'],)
        with _DIRECTORY_LOCK:
            _LIVE[self._id] = self

    def policy(self, key):
        p = address(key)
        require(p not in self._profile['readonly'],'READ_ONLY_FACT')
        item = self._policy.get(key,{})
        required = key in self._profile['required_parameters']
        mode = item.get('requiredness','REQUIRED' if required else 'OPTIONAL')
        require(not required or mode=='REQUIRED','PROFILE_REQUIRED')
        resolved = obligation(mode,item.get('condition'),item.get('otherwise','OPTIONAL'))
        level = item.get('level','VARIABLE')
        locked = item.get('locked',False)
        require(level in RULES[p]['constraint_level'] and type(locked) is bool, 'POLICY_LEVEL')
        if key in self._locks:
            level,locked = 'HARD',True
        if level=='SOFT':
            require(valid_id(item.get('reference')),'SOFT_REFERENCE')
        return mode,resolved,level,locked

    def _check(self, values):
        require(type(values) is dict, 'VALUES')
        for k in set(self._profile['required_parameters']) | set(values) | set(self._policy):
            _, need, _, _ = self.policy(k)
            require(need!='REQUIRED' or k in values, 'MISSING:'+k)
            require(need!='NOT_APPLICABLE' or k not in values, 'NOT_APPLICABLE:'+k)
            if k in values:
                pair = values[k]
                require(type(pair) is list and len(pair)==2,'VALUE_UNIT')
                validate(address(k),*pair)
                if 'limits' in self._policy.get(k,{}):
                    lo,hi,unit = self._policy[k]['limits']
                    require(pair[1]==unit and _number(lo)<=_number(pair[0])<=_number(hi),'OUTSIDE_GRANT')
        self._layout.check(values)
        for key in values:
            if address(key)==DIRECTION:
                target,lamp,_=self._layout.route(key)
                require(any(address(k)==RIM and self._layout.route(k)[:2]==(target,lamp)
                            and values[k][0] is True for k in values),'RIM_DISABLED')

    def read(self, version=None):
        rows = self._log
        v = len(rows) if version is None else version
        require(type(v) is int and 1<=v<=len(rows), 'VERSION')
        row = json.loads(rows[v-1])
        verify_snapshot(row)
        require(row['content_sha256']==self._anchors[v-1] and row['version']==v and
                row['ledger_id']==self._id, 'HISTORY_CHANGED')
        return row

    def state(self, key, version):
        row = self.read(version)
        return 'SUPERSEDED' if version<len(self._log) else row['bindings'][key]['value_state']

    def audit(self, rows):
        with self._lock:
            require(tuple(map(encode,rows))==self._log,'HISTORY_CHANGED')
            for version in range(1,len(self._log)+1):
                self.read(version)
        return True

    def _snapshot(self, values, old, req, pending):
        version = len(self._log)+1
        instances, bindings = {}, {}
        event = None
        ref = 'SIM-INITIAL' if req is None else req['authorization_ref']
        if req:
            event = deepcopy(req)
            # Keep the grant and diff as references to the two immutable snapshots.
            event['changed_keys'] = sorted(event.pop('changes'))
            event['measurement'] = self._measurement_event(old,values,req,version,pending)
            event['changed_keys'] = sorted(set(event['changed_keys']) |
                                           set(event['measurement']['basis_changes']))
            event['soft_changes'] = self._soft_event(old,values,event)
            event['created_at'] = datetime.now(timezone.utc).isoformat()
        at = datetime.now(timezone.utc).isoformat()
        for key,(v,u) in values.items():
            p = address(key)
            mode,need,level,locked = self.policy(key)
            desc = self._layout.describe(key,u,values)
            aid = digest([self._ctx,key,desc])
            changed = old is None or key in event['changed_keys']
            evidence = ref if changed else old['parameters'][key]['evidence_ref']
            instance = dict(parameter_id=RULES[p]['parameter_id'], parameter_value=v,
                parameter_unit=u, constraint_level=level, evidence_status='DECLARED',
                evidence_ref=evidence, source_type='USER',profile_id=self._profile['profile_id'],
                profile_version=PROFILE_VERSION,applicability=dict(self._ctx,target_id=desc['measurement_scope']['target']),
                default_status='NONE')
            require(set(instance)==FIELDS,'INSTANCE_FIELDS')
            instances[key] = instance
            b = dict(**self._ctx, **desc, binding_id=aid, binding_version=VERSION,
                specification_id=digest(self._ctx), specification_version=version,
                parameter_id=p, requiredness=mode, resolved_requiredness=need, constraint_level=level,
                value_state='DRAFT' if pending and changed else ('LOCKED' if locked else 'CONFIRMED'),
                modification_permission='REAUTHORIZE' if locked or level=='HARD' else level,
                authorization_ref=evidence, current_value_ref=[version,key,digest(instance)],
                parent_version=version-1 or None, created_at=at,
                policy_sha256=digest(self._policy.get(key,{})))
            if level=='SOFT':
                b['soft_reference'] = self._policy[key]['reference']
            b['record_sha256'] = digest(b)
            bindings[key] = b
        row = dict(version=version,scope=self._ctx,parameters=instances,bindings=bindings,
                    ledger_id=self._id,content_algorithm=CONTENT_ALGORITHM,
                    facts=self._facts,event=event,synthetic_only=True,
                    confirmed_requirements=sorted(self._locks),approval_status='PENDING' if pending else 'SIM_CONFIRMED')

        row['content_sha256'] = digest(row)
        return row

    @staticmethod
    def pairs(row):
        return {k:[v['parameter_value'],v['parameter_unit']] for k,v in row['parameters'].items()}

    def _bases(self, values):
        return {k:self._layout.describe(k, pair[1], values)['measurement_scope']['basis']
                for k,pair in values.items() if address(k) in OCC}

    def _impact(self, base, values):
        previous = {k:b['measurement_scope']['basis'] for k,b in base['bindings'].items()
                    if address(k) in OCC}
        current = self._bases(values)
        changed = sorted(k for k in previous.keys() | current.keys()
                         if not same(previous.get(k),current.get(k)))
        affected = {}
        for k in sorted(previous.keys() & current.keys()):
            _,_,level,locked = self.policy(k)
            if k in changed and (locked or level == 'HARD'):
                affected[k] = dict(parent_version=base['version'], parent_sha256=digest(base),
                    original_measurement_basis=previous[k], new_measurement_basis=current[k],
                    original_pair=self.pairs(base)[k], new_pair=values[k])
        return changed, affected

    def measurement_changes(self, changes):
        """Preview only. The host must explicitly confirm each exact protected transition."""
        with self._lock:
            base = self.read()
            values = self._proposed(base,deepcopy(changes))
            return deepcopy(self._impact(base,values)[1])

    def _proposed(self, base, changes):
        original = self.pairs(base)
        values = deepcopy(original)
        for key,pair in changes.items():
            if pair is None:
                require(key in values,'ABSENT')
                del values[key]
            else:
                values[key] = pair
        diff = {k for k in values.keys() | original.keys() if not same(values.get(k),original.get(k)) or
                (k in values)!=(k in original)}
        require(diff==changes.keys(),'DIFF')
        self._check(values)
        return values

    def _measurement_event(self, old, values, req, version, pending):
        previous = self.pairs(old)
        changed, affected = self._impact(old,values)
        hard = sorted(k for k in set(changed) | req['changes'].keys()
                      if self.policy(k)[2]=='HARD' or self.policy(k)[3])
        data = dict(original_specification_version=old['version'], new_specification_version=version,
            parent_version=old['version'], original_crop_identity=digest(self._layout.crop('FULL',previous)),
            new_crop_identity=digest(self._layout.crop('FULL',values)),
            original_measurement_basis=self._bases(previous), new_measurement_basis=self._bases(values),
            affected_hard_parameters=hard, basis_changes=changed,
            reconfirmed_bases=sorted(affected), authorization_ref=req['authorization_ref'],
            reconfirmation_status=('PENDING' if pending else 'SIM_RECONFIRMED') if hard else 'NOT_REQUIRED',
            modification_reason=req['reason'])
        return dict(**data, evidence_sha256=digest(data))

    def _soft_references(self, base, changes):
        keys = set(changes)
        # Review also accepts invalid proposals for rejection at commit.
        # Inspect geometry only for SOFT measurements that depend on the frame.
        if any(address(k)==CROP for k in changes):
            candidate = self.pairs(base)
            for key,pair in changes.items():
                if pair is None:
                    candidate.pop(key,None)
                else:
                    candidate[key] = pair
            for key, binding in base['bindings'].items():
                if (key not in keys and address(key) in OCC and binding['constraint_level']=='SOFT'):
                    old = binding['measurement_scope']['basis']
                    new = self._layout.describe(key,candidate[key][1],candidate)['measurement_scope']['basis']
                    if not same(old,new):
                        keys.add(key)
        return {k:self._policy[k]['reference'] for k in sorted(keys) if self.policy(k)[2]=='SOFT'}

    def _soft_event(self, old, values, event):
        records = {}
        for key, ref in event['references'].items():
            prior = old['bindings'].get(key)
            source = prior['soft_reference'] if prior else None
            target = ref if key in values else None
            before = event['measurement']['original_measurement_basis'].get(key)
            after = event['measurement']['new_measurement_basis'].get(key)
            records[key] = dict(
                original_reference=source, new_reference=target,
                original_reference_sha256=prior['soft_reference_sha256'] if prior else None,
                new_reference_sha256=event['soft_sources'][key]['reference_sha256'] if target else None,
                reference_kind=event['soft_sources'][key]['reference_kind'],
                original_version=old['version'], new_version=old['version']+1,
                relationship='ADDED' if not prior else 'REMOVED' if key not in values else 'RETAINED',
                original_evidence=prior['authorization_ref'] if prior else None,
                new_evidence=event['authorization_ref'], reason=event['reason'],
                original_pair=self.pairs(old).get(key), new_pair=values.get(key),
                original_basis=before, new_basis=after,
                original_crop_identity=before['canonical_crop_identity'] if before else None,
                new_crop_identity=after['canonical_crop_identity'] if after else None)
        return records

    def measurement_ref(self, key):
        """Issue a locator for a measured instance, never a caller-defined geometry."""
        with self._lock:
            # A locator contains no effective value. Re-check uniqueness on consumption.
            row = _checked_head(self.read())
            require(key in row['bindings'] and address(key) in OCC, 'UNKNOWN_MEASUREMENT')
            for peer in _peers(self):
                alt = _checked_head(peer.read())
                basis = row['bindings'][key]['measurement_scope']
                matches = [k for k,v in alt['bindings'].items()
                           if same(v['measurement_scope'],basis)]
                require(matches and all(same(self.pairs(alt)[k],self.pairs(row)[key])
                                        for k in matches), 'AMBIGUOUS_CURRENT')
            return dict(ledger_id=self._id, version=row['version'], instance_key=key,
                        content_sha256=row['content_sha256'])

    def review(self, changes, *, reason, renew=(), visibility='INTACT', start=1, end=10,
               restore=None, actor='SIM-EDITOR', reconfirm=None):
        """Trusted synthetic authority only. Issue a scoped exact proposal, not a bearer status."""
        with self._lock:
            base = self.read()
            require(type(changes) is dict and changes and valid_id(reason),'PLAN')
            require(type(renew) in (list,tuple,set) and all(valid_id(k) for k in renew),'RECONFIRM')
            references = self._soft_references(base,changes)
            request = dict(scope=self._ctx,parent_version=base['version'],parent_sha256=digest(base),
                policy_version=VERSION,actor=actor,reason=reason,changes=changes,
                confirmation_set=base['confirmed_requirements'],renew=sorted(renew),
                reconfirm={} if reconfirm is None else deepcopy(reconfirm),
                visibility=visibility, start=start,end=end,restore=restore,references=references,
                soft_sources={k:self._layout.soft_sources[k] for k in references},
                targets={k:self._layout.route(k) for k in changes})
            ref = 'SIM-'+digest(request)
            request['authorization_ref'] = ref
            self._issued[ref] = encode(request)
            return json.loads(self._issued[ref])

    def _candidate(self, req, actor, tick):
        base = self.read()
        ref = req['authorization_ref']
        require(ref in self._issued and self._issued[ref]==encode(req),'UNISSUED_OR_CHANGED')
        self.advance_tick(tick)
        require(ref not in self.revoked and actor==req['actor'] and type(tick) is int and
                req['start']<=tick<req['end'],'AUTHORIZATION')
        require(req['parent_sha256']==digest(base) and same(req['scope'],self._ctx),'STALE')
        require(req['visibility']=='INTACT','PENDING_VISIBILITY' if req['visibility']=='UNKNOWN' else 'HARD_CROP')
        values = self._proposed(base,req['changes'])
        changed, affected = self._impact(base,values)
        actual_refs = {k:self._policy[k]['reference'] for k in set(changed) | req['changes'].keys()
                       if self.policy(k)[2]=='SOFT'}
        require(same(req['references'],actual_refs),'SOFT_REFERENCE_SCOPE')
        require(same(req['soft_sources'],{k:self._layout.soft_sources[k] for k in actual_refs}),
                'SOFT_SOURCE_SCOPE')
        protected = set(affected)
        for key,pair in req['changes'].items():
            _,_,level,locked = self.policy(key)
            if locked or level=='HARD':
                require(pair is not None,'RECONFIRM:'+key)
                protected.add(key)
        require(sorted(protected)==req['renew'],'RECONFIRM:'+','.join(sorted(protected)))
        require(same(affected,req['reconfirm']), 'RECONFIRM_BASIS:'+','.join(sorted(affected)))
        if req['restore'] is not None:
            prior = self.read(req['restore'])
            require(same(values,self.pairs(prior)) and same(self._bases(values),
                    {k:b['measurement_scope']['basis'] for k,b in prior['bindings'].items()
                     if address(k) in OCC}), 'RESTORE')
            require(all(prior['bindings'][k]['soft_reference']==self._policy[k]['reference'] and
                        prior['bindings'][k]['soft_reference_sha256']==self._layout.soft_sources[k]['reference_sha256'] and
                        prior['bindings'][k]['soft_reference_kind']==self._layout.soft_sources[k]['reference_kind']
                        for k in values if self.policy(k)[2]=='SOFT'), 'RESTORE_REFERENCE')
        return base,values

    def advance_tick(self, tick):
        """Trusted synthetic host time. A rejected expired request cannot turn it back."""
        with self._lock:
            require(type(tick) is int and tick >= self._tick, 'AUTHORIZATION_CLOCK')
            self._tick = tick

    def effective(self):
        # A consumer must see the sole current revision from this ledger.
        with self._lock:
            row = select_current([self.read()])
            return [dict(path=address(k),target=b['measurement_scope']['target'],
                         light_id=b['light_source_id'],basis_ref=b['measurement_scope']['basis_ref'],
                         value=row['parameters'][k]['parameter_value'],unit=b['measurement_scope']['unit'],
                         crop=b['measurement_scope']['crop'])
                    for k,b in row['bindings'].items()]

    def _apply(self, request, *, actor='SIM-EDITOR', tick=2, confirm=False, precheck=True):
        with self._lock:
            try:
                req = deepcopy(request)
                old,values = self._candidate(req,actor,tick)
                result = self._snapshot(values,old,req,not confirm)
                payload = encode(result)
                if confirm:
                    require(precheck is True,'PRECHECK')
                    verify_snapshot(result)
                    self._anchors += (result['content_sha256'],)
                    self._log += (payload,)
                return json.loads(payload)
            except (KeyError, TypeError, AttributeError, ValueError, RecursionError, OverflowError) as exc:
                msg = dict(status='BLOCKED',scope=deepcopy(self._ctx),parent=len(self._log),
                           reason=str(exc), sources={k:v['evidence_ref'] for k,v in self.read()['parameters'].items()},
                           proposal=str(request.get('authorization_ref')) if type(request) is dict else None)
                self.diagnostics.append(msg)
                raise ValueError(json.dumps(msg,ensure_ascii=False)) from exc

    def submit(self, request, *, actor='SIM-EDITOR', tick=2):
        return self._apply(request, actor=actor, tick=tick)

    def commit(self, request, **opts):
        """Confirmation operation reserved to the synthetic host."""
        return self._apply(request,confirm=True,**opts)


def _current_grant(book, ref):
    require(ref not in book.revoked, 'AUTHORIZATION')
    if ref=='SIM-INITIAL':
        return
    require(ref in book._issued, 'AUTHORIZATION')
    grant = json.loads(book._issued[ref])
    require(grant['authorization_ref']==ref and same(grant['scope'],book._ctx) and
            grant['start'] <= book._tick < grant['end'], 'AUTHORIZATION_EXPIRED')


def _peers(book):
    # No UUID, policy, crop, alias or outside caller is allowed to partition this scope.
    with _DIRECTORY_LOCK:
        return [other for other in list(_LIVE.values())
                if other is not book and same(other._ctx,book._ctx)]


def _checked_head(row):
    verify_snapshot(row)
    require(row.get('approval_status')=='SIM_CONFIRMED' and row.get('synthetic_only') is True,
            'NOT_CONFIRMED')
    book = _owner(row.get('ledger_id'))
    with book._lock:
        head = book.read()
        require(row.get('version')==head['version'], 'SUPERSEDED')
        require(same(row,head), 'NOT_AUTHORITATIVE_HEAD')
        for key,binding in head['bindings'].items():
            require(binding['value_state'] in ('CONFIRMED','LOCKED'), 'INACTIVE_BINDING:'+key)
            ref = binding['authorization_ref']
            require(ref==head['parameters'][key]['evidence_ref'], 'AUTHORIZATION:'+key)
            _current_grant(book,ref)
        if head['event']:
            _current_grant(book,head['event']['authorization_ref'])
        return head


def select_current(active):
    """A single submitted row is not proof that the scope has only one live head."""
    require(len(active)==1, 'AMBIGUOUS_CURRENT')
    row = deepcopy(active[0])
    verify_snapshot(row)
    book = _owner(row.get('ledger_id'))
    with book._lock:
        head = _checked_head(row)
        require(not _peers(book), 'AMBIGUOUS_CURRENT')
        return head



def check_effective_claims(rows, stage):
    """One conflict rule for both handoff phases and the historical change interface."""
    require(stage in ('PRECHECK','EXPANDED','CHANGE'), 'STAGE')
    require(type(rows) is list and rows, 'STAGE')
    with _DIRECTORY_LOCK:
        _check_rows(deepcopy(rows), stage)


def _check_rows(rows, stage):
    locked = []
    legacy = stage == 'CHANGE'
    fields = {'path','target','value','unit'}
    fields |= {'level'} if legacy else {'origin','constraint_level','execution_strength',
                                        'evidence_status','evidence_ref'}
    used, heads = {}, {}
    scoped = None
    for index,row in enumerate(rows):
        require(type(row) is dict and set(row) in (fields,fields | {'measurement_ref'}),'CLAIM')
        key, target = row['path'], row['target']
        ref = row.get('evidence_ref', 'row-'+str(index+1))
        require(all(type(x) is str and x.strip() for x in (key,target,ref)), 'LOCATOR')
        path = address(key)
        if legacy:
            require(row['level'] in ('HARD','SOFT','VARIABLE'), 'LEVEL')
        else:
            require(row['constraint_level'] in ('HARD','SOFT','VARIABLE')
                    and row['execution_strength'] in ('HARD','SOFT'), 'PERMISSION')
            require(row['evidence_status'] in ('DECLARED','OBSERVED'), 'UNCONFIRMED')
            require(row['origin'] in ('variable','fixed','default_used'), 'NOT_EFFECTIVE')
        validate(path,row['value'],row['unit'])
        bound = 'measurement_ref' in row
        identity = (path,target)
        if path in OCC:
            require(scoped is None or scoped==bound,'AMBIGUOUS_MEASUREMENT')
            scoped = bound
            if bound:
                loc = row['measurement_ref']
                require(type(loc) is dict and set(loc)=={'ledger_id','version','instance_key',
                                                        'content_sha256'}, 'MEASUREMENT_REF')
                book = _owner(loc['ledger_id'])
                instance = loc['instance_key']
                require(type(instance) is str and key==instance,'MEASUREMENT_PATH')
                head = _checked_head(book.read())
                require(type(loc['version']) is int and loc['version']==head['version'] and
                        loc['content_sha256']==head['content_sha256'], 'STALE_MEASUREMENT')
                require(instance in head['bindings'], 'UNKNOWN_MEASUREMENT')
                spec = digest(head['scope'])
                require(heads.setdefault(spec,book) is book, 'AMBIGUOUS_CURRENT')
                # Resolve aliases and the active @frame again through the original plan.
                scope = book._layout.describe(instance,row['unit'],book.pairs(head))['measurement_scope']
                require(same(scope,head['bindings'][instance]['measurement_scope']) and
                        target==scope['target'], 'MEASUREMENT_TARGET')
                basis = scope['basis']
                # A second parameter may describe this very same protected measurement.
                for k, binding in head['bindings'].items():
                    if (address(k) in OCC and
                            same(binding['measurement_scope']['basis'],basis) and
                            (binding['value_state']=='LOCKED' or binding['constraint_level']=='HARD')):
                        locked.append((k,book.pairs(head)[k],row))
                identity = ('occupancy',spec,target,scope['canonical_crop_identity'],
                            basis['measurement_basis_identity'])
            else:
                # Legacy rows describe one simultaneous batch with no evidence of
                # distinct frames. Only registered subjects can distinguish targets.
                require(path==key and target in SUBJECTS and target!='FRAME' and
                        (path!=OCC[1] or target=='PRODUCT'), 'UNBOUND_MEASUREMENT')
                identity = ('occupancy','UNRESOLVED_SHARED_FRAME',target)
        else:
            require(not bound and path==key,'UNBOUND_INSTANCE')
        old = used.get(identity)
        if old:
            prev, prev_ref = old
            equal = (_number(prev['value'])==_number(row['value']) if path in OCC else
                     same([prev['value'],prev['unit']],[row['value'],row['unit']]))
            if not equal:
                raise ValueError(f"{stage}:CONFLICT:{key}:{target}:{prev_ref}:{ref} "
                                 f"{prev['path']}={prev['value']} {key}={row['value']} {identity}")
        else:
            used[identity] = deepcopy(row),ref

    # Keep the more specific two-row conflict diagnostic even for protected claims.
    for key,(value,unit),row in locked:
        require(unit==row['unit'] and _number(value)==_number(row['value']),
                f"{stage}:LOCKED_VALUE_CONFLICT:{key}:{value}:{row['value']}")
    for book in heads.values():
        select_current([book.read()])
