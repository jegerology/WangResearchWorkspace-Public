"""Host-side selection transitions, not an installer or persistence layer."""
from wj_plugin_api import preflight
import hashlib


def transition(state, *, action, plugin_id, expected_generation, raw=None,
               approved_index, granted=(), host_api=1, confirmed=False):
    """Return new state for host CAS commit; caller owns authorization and locking."""
    if confirmed is not True or type(expected_generation) is not int or expected_generation != state['generation']:
        raise ValueError('confirmation or current generation required')
    if action not in ('enable', 'disable', 'upgrade', 'rollback'):
        raise ValueError('unsupported action')
    selected = dict(state['selected'])
    previous = dict(state['previous'])
    current = selected.get(plugin_id)
    if action == 'disable':
        if raw is not None or current is None:
            raise ValueError('invalid disable')
        del selected[plugin_id]
        previous[plugin_id] = current
    else:
        info = preflight(raw, approved_index=approved_index, granted=granted, host_api=host_api)
        if info['state'] != 'eligible' or info['id'] != plugin_id:
            raise ValueError('plugin preflight failed')
        pin = (info['version'], hashlib.sha256(raw).hexdigest())
        if action == 'enable' and current is not None:
            raise ValueError('already enabled')
        if action == 'upgrade' and (current is None or tuple(map(int, pin[0].split('.'))) <= tuple(map(int, current[0].split('.')))):
            raise ValueError('upgrade requires strictly newer version')
        if action == 'rollback' and (previous.get(plugin_id) != pin or current == pin):
            raise ValueError('rollback requires exact retained pin')
        selected[plugin_id] = pin
        if current is not None:
            previous[plugin_id] = current
        else:
            previous.pop(plugin_id, None)
    return {'generation': expected_generation + 1, 'selected': selected, 'previous': previous}
