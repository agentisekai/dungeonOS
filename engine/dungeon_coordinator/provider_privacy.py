"""Shared strict provider content boundary; authority comes from a bound run."""


def prepare_exchange(context, room_id, system, user, schema, *, user_suffix=''):
    if context is None:
        raise ValueError('EXTERNAL_DENIED: run-bound privacy authority is required')
    failed = False
    try:
        from dsh.provider_egress import ArtifactEgress
    except ImportError:
        failed = True
    if failed:
        raise ValueError('PRIVACY_KERNEL_UNAVAILABLE')
    if type(context) is not ArtifactEgress:
        raise ValueError('INVALID_PRIVACY_AUTHORITY')
    return context.prepare(room_id=room_id, destination='external', system=system, user=user,
                           schema=schema, user_suffix=user_suffix)


def code_identity():
    try:
        from dsh.provider_egress import source_identity
    except ImportError:
        return {'schema': 'artifact-egress-code-v1', 'state': 'UNAVAILABLE', 'detector_readiness': 'UNPROBED'}
    return source_identity()
