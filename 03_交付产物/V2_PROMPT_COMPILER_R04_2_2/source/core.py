"""The one R01-derived {{variable}} expansion implementation.

No fact approval, semantic inference or lifecycle engine. A local issued plan
guards ordinary accidental raw calls; it is not a hostile-Python-host sandbox.
"""
import re
from contracts import canonical,require
_SEAL=object()
class _Plan:
    __slots__=('segments','variables','declared','seal','expanded')
    def __init__(self,seal,segments,variables,declared):
        require(seal is _SEAL,'UNVALIDATED_PLAN');self.segments=segments;self.variables=variables;self.declared=declared;self.seal=seal;self.expanded=[]
def _plan(segments,variables,declared):return _Plan(_SEAL,tuple(segments),dict(variables),frozenset(declared))
def _render_verified(plan):
    require(type(plan) is _Plan and plan.seal is _SEAL,'UNVALIDATED_PLAN')
    def render(match):
        nonlocal cursor
        name=match[1];require(name in plan.declared and name in plan.variables,'UNKNOWN_VARIABLE',name)
        value=plan.variables[name]
        replacement = value if isinstance(value,str) else canonical(value).decode('utf-8')
        parts.append((None, segment[cursor:match.start()]))
        parts.append((name, replacement))
        cursor = match.end()
        return replacement
    results=[]
    plan.expanded.clear()
    for segment in plan.segments:
        # Keep literal/value boundaries during this exact substitution pass.
        cursor, parts = 0, []
        text=re.sub(r'\{\{([^{}]+)\}\}',render,segment)
        require(re.search(r'\{\{|\}\}|\[\[|\]\]',text) is None,'UNRESOLVED_VARIABLE');results.append(text)
        parts.append((None, segment[cursor:]))
        plan.expanded.append(tuple(parts))
    return results
