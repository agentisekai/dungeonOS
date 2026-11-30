"""Configure the optional installed privacy runtime for the selected runner."""
import importlib.metadata
import json
import os
from pathlib import Path
import stat
import tempfile

from .run_privacy import configuration_holds, settings

# Resource tree of the reviewed en_core_web_sm 3.8.0 wheel, checked again by the kernel.
_MODEL_SHA256 = 'd4ca50a5ef57e20ada8a0ff5839e81238cd7444ff8a50d1275cd42f798b63a8a'


def _installed_detector():
    try:
        model = importlib.metadata.distribution('en-core-web-sm')
    except importlib.metadata.PackageNotFoundError:
        raise ValueError('Install the DungeonOS privacy extra and pinned language-model wheel first') from None
    if model.version != '3.8.0':
        raise ValueError('The installed privacy language model must be en_core_web_sm 3.8.0')
    resources = Path(model.locate_file('en_core_web_sm/en_core_web_sm-3.8.0')).absolute()
    return {'model_path': str(resources), 'model_sha256': _MODEL_SHA256}


def _vault_location(config_path, privacy, runtime_root):
    vault = Path(privacy.get('vault_root', config_path.parent / 'privacy-vault'))
    runtime = Path(runtime_root).resolve()
    if vault.resolve() != vault:
        raise ValueError('The privacy vault must use an absolute path without symbolic links')
    if vault.is_relative_to(runtime) or runtime.is_relative_to(vault):
        raise ValueError('The privacy vault must be outside the DungeonOS runtime')
    return vault


def _prepare_vault(vault):
    vault.mkdir(mode=0o700, exist_ok=True)
    info = vault.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700
            or info.st_uid != os.getuid() or vault.resolve() != vault):
        raise ValueError('The privacy vault must be an owner-only directory with mode 0700')


def _replace_config(path, before, config):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), stat.S_IMODE(path.stat().st_mode))
            json.dump(config, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            if path.read_bytes() != before:
                raise ValueError('Runner configuration changed during privacy setup. Run setup again.')
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def provision_privacy(config_path, load_config):
    """Check the pinned local detector before updating an existing selected profile."""
    if not config_path:
        raise ValueError('Select a runner with --config for privacy setup')
    path = Path(config_path).resolve(strict=True)
    before = path.read_bytes()
    raw = json.loads(before)
    config = load_config(path)
    privacy = settings(raw)
    vault = _vault_location(path, privacy, config['runtime_root'])
    if 'detector' not in privacy:
        privacy['detector'] = _installed_detector()
    from dsh.presidio_runtime import create_detector
    detector = create_detector(privacy['detector'])
    spans = detector.detect('Contact detector.smoke@example.com.')
    if detector.ready is not True or not any(span['entity_type'] == 'EMAIL_ADDRESS' for span in spans):
        raise ValueError('The local privacy detector did not pass the synthetic email check')
    _prepare_vault(vault)
    privacy['vault_root'] = str(vault)
    privacy.setdefault('deployment_external', False)
    privacy.setdefault('workspace_external', False)
    changed = raw.get('privacy') != privacy
    raw['privacy'] = privacy
    if changed:
        _replace_config(path, before, raw)
    return {'detector_ready': True, 'config_updated': changed, 'vault_root': str(vault),
            'external_permitted': not configuration_holds(raw), 'identity': detector.identity}
