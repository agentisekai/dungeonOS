"""Import supplied markdown as inert source data, never as an installed skill."""
import hashlib
from .doctor_sessions import owner_text
from .library import require_project_source
from .skill_compiler import baseline_skill_markdown


def import_markdown(library, markdown, *, source_ref='inline'):
    source_ref = owner_text(source_ref, limit=4096)
    compiled = baseline_skill_markdown(markdown, source_ref=source_ref)['compiled']
    name = owner_text(compiled['skill_name'], limit=120)
    require_project_source({'name': name, 'source': source_ref})
    source_key = hashlib.sha256((source_ref + '\0' + name).encode()).hexdigest()
    module = {**compiled, 'name': name, 'description': 'Complete original source; execution adapter and task checks remain unbound.',
              'source_key': source_key, 'library_id': None, 'module_type': 'source', 'source_baseline': True,
              'source_author': compiled.get('source_author') or 'Unspecified (source retained)',
              'source_version': compiled.get('source_version') or compiled['source_sha256'],
              'decomposition_status': 'SOURCE_BASELINE_UNBOUND', 'qualification': 'SOURCE_BASELINE_UNBOUND',
              'dependency_status': 'EXPLICIT_DEPENDENCIES_REQUIRED', 'test_evidence': []}
    with library.lock:
        record = library._retain(module)
        index = library._index()
        history = list(index['sources'].get(source_key, {}).get('versions', []))
        if record['module_id'] not in history:
            history.append(record['module_id'])
        index['sources'][source_key] = {'current': record['module_id'], 'versions': history}
        library._write_index(index)
        return record
