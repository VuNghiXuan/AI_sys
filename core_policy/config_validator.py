VALID_ZONES = ('vibe_sys', 'vibe_customer')
VALID_MODEL_STRATEGIES = ('local_first', 'free_cloud_hybrid', 'paid_commercial')
VALID_SYNC_MODES = ('manual', 'on_demand')


def validate_zone_patch(zone, patch):
    errors = []
    z = str(zone or '').strip()
    if z not in VALID_ZONES:
        errors.append(f'zone khong hop le: {z}')
    if not isinstance(patch, dict):
        return [f'patch phai la dict'] + errors
    if 'max_checkpoints' in patch:
        val = patch['max_checkpoints']
        if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 20):
            errors.append('max_checkpoints phai la so nguyen 1..20')
    if 'model_strategy' in patch:
        ms = str(patch['model_strategy'] or '').strip()
        if ms not in VALID_MODEL_STRATEGIES:
            errors.append(f'model_strategy khong hop le: {ms}')
    if 'inherit_main_ratio' in patch:
        ratio = patch['inherit_main_ratio']
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not (0.0 <= float(ratio) <= 1.0):
            errors.append('inherit_main_ratio phai trong khoang 0.0..1.0')
    if 'sync_mode' in patch:
        sm = str(patch['sync_mode'] or '').strip()
        if sm not in VALID_SYNC_MODES:
            errors.append(f'sync_mode khong hop le: {sm}')
    for path_key in ('venv_path', 'workspace_dir'):
        if path_key in patch:
            raw = str(patch[path_key] or '').strip()
            if not raw or 'session' in raw.lower():
                errors.append(f'{path_key} khong hop le')
    return errors
