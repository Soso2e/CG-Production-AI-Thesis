"""独立製品のCapabilityを検出して既存Core Registryへ提供。Scanはimportなし。

第一者製品（PRODUCTS）はIDを固定で照合する。それ以外のツールは
tool_info.jsonの`capability_provider`宣言で参加でき、Python Provider
（capability_provider.py）または宣言的定義（capability.json）を選べる。
modulesフォルダはMayaが元々コードを読み込む信頼境界であり、ここに置かれた
ツールだけが対象。RiskはHostが再検証し、read_only以外は承認なしで実行されない。
"""
from __future__ import annotations
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from . import capability_manifest

PRODUCTS = {'AssetChecker': ('asset.validate',),
            'ai_lod_generator': ('lod.analyze','lod.create_plan','lod.generate','lod.evaluate')}
ENTRY_POINTS = ('capability_provider.py', capability_manifest.MANIFEST_NAME)
# Host built-ins (scene.selection / scene.inspect) must never be shadowed by a product.
RESERVED_NAMESPACES = ('scene', 'maya')
NON_PRODUCT_DIRS = ('SonaTools', 'MayaAgent')
MAX_EXTENSION_PRODUCTS = 128


class ManifestError(ValueError):
    """capability.json is malformed; distinct from a provider import failure."""


def _read_info(root):
    return json.loads((root/'tool_info.json').read_text(encoding='utf-8'))


def _extension_products(modules_root):
    """Installed tools, other than first-party products, that declare a provider."""
    try:
        children=sorted(p for p in Path(modules_root).iterdir() if p.is_dir())
    except OSError:
        return []
    names=[]
    for child in children:
        name=child.name
        if name in PRODUCTS or name in NON_PRODUCT_DIRS or name.startswith(('_','.')):continue
        try:
            if 'capability_provider' not in _read_info(child):continue
        except Exception:
            continue  # Not a SonaTools-style tool; ordinary Maya modules are ignored silently.
        names.append(name)
        if len(names)>=MAX_EXTENSION_PRODUCTS:break
    return names


def _declared_ids(product, manifest):
    """First-party IDs are pinned. Extension IDs are declared but may not take reserved names."""
    ids=manifest.get('ids')
    if product in PRODUCTS:
        return list(PRODUCTS[product]) if ids==list(PRODUCTS[product]) else None
    reserved={name for values in PRODUCTS.values() for name in values}
    if not isinstance(ids,list) or not 1<=len(ids)<=capability_manifest.MAX_CAPABILITIES:return None
    if len(ids)!=len(set(map(str,ids))):return None
    for name in ids:
        if not isinstance(name,str) or not capability_manifest.ID_PATTERN.fullmatch(name):return None
        if name in reserved or name.split('.',1)[0] in RESERVED_NAMESPACES:return None
    return list(ids)


def scan_products(modules_root):
    records=[]
    for product in list(PRODUCTS)+_extension_products(modules_root):
        root=Path(modules_root)/product
        record={'product':product,'root':str(root),'status':'unavailable','reason':'not_installed','ids':[]}
        if root.is_dir():
            try:
                info=_read_info(root)
                if info['name']!=product:raise ValueError('product name mismatch')
                manifest=info.get('capability_provider')
                record['version']=info['version']
                entry_point=manifest.get('entry_point') if isinstance(manifest,dict) else None
                allowed=ENTRY_POINTS[:1] if product in PRODUCTS else ENTRY_POINTS
                if manifest is None:
                    record['reason']='legacy_product_without_provider'
                elif manifest.get('enabled') is False:
                    record.update(status='disabled',reason='provider_disabled')
                elif manifest.get('contract_version')!=1 or manifest.get('schema_version')!=1:
                    record.update(status='incompatible',reason='contract_or_schema_version')
                elif entry_point not in allowed:
                    record.update(status='invalid_schema',reason='untrusted_manifest')
                elif _declared_ids(product,manifest) is None:
                    reason='untrusted_manifest' if product in PRODUCTS else 'invalid_or_reserved_capability_id'
                    record.update(status='invalid_schema',reason=reason)
                else:
                    engine_root=root/'scripts' if (root/'scripts/__init__.py').is_file() else root
                    entry=engine_root/entry_point
                    if not entry.is_file() or not (engine_root/'__init__.py').is_file():
                        record['reason']='provider_missing'
                    elif root.resolve() not in entry.resolve().parents:
                        record.update(status='invalid_schema',reason='provider_path_escape')
                    else:
                        record.update(status='unavailable',reason='not_initialized',ids=_declared_ids(product,manifest),
                                      entry=str(entry),engine_root=str(engine_root),
                                      kind='manifest' if entry_point==capability_manifest.MANIFEST_NAME else 'python')
            except Exception:
                record.update(status='initialization_error',reason='invalid_product_metadata')
        records.append(record)
    return records


def _load_provider(record):
    """Private import namespace avoids LOD scripts collisions; no arbitrary entrypoints."""
    root=Path(record['engine_root'])
    digest=hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]
    namespace='_sona_capability_'+record['product'].lower()+'_'+digest
    # Private provider namespace is rebuilt each discovery, so reinstall is not cached.
    for name in list(sys.modules):
        if name==namespace or name.startswith(namespace+'.'):
            del sys.modules[name]
    package=ModuleType(namespace);package.__path__=[str(root)];sys.modules[namespace]=package
    if record.get('kind')=='manifest':
        # JSON only at this point; product modules are imported later by initialize().
        try:
            return capability_manifest.ManifestProvider(capability_manifest.parse_manifest(record['entry']),namespace)
        except Exception as error:
            raise ManifestError('invalid capability manifest') from error
    spec=importlib.util.spec_from_file_location(namespace+'.capability_provider',record['entry'])
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module


def discover(modules_root, *, loader=None):
    """Call on Maya main thread. Validate actual provider before making it available."""
    records=scan_products(modules_root)
    staged=[]
    for record in records:
        if record['reason']!='not_initialized':continue
        try:
            from sona_agent_core.models import ToolDefinition
            from sona_agent_core.adapters.capability import validate_definition
        except ImportError:
            record.update(status='incompatible',reason='core_capability_host_unavailable');continue
        try:
            module=(loader or _load_provider)(record)
        except ManifestError:
            record.update(status='invalid_schema',reason='invalid_capability_manifest');continue
        except Exception:
            record.update(status='initialization_error',reason='provider_import_failed');continue
        try:
            raw=module.definitions()
            definitions=[ToolDefinition.model_validate(value) for value in raw]
            for definition in definitions:
                validate_definition(definition)
                capability_manifest.normalize_agent(definition.metadata.get('agent'))
            ids=[d.name for d in definitions]
            if len(ids)!=len(set(ids)):
                record.update(status='duplicate',reason='duplicate_capability_id');continue
            if set(ids)!=set(record['ids']):
                record.update(status='invalid_schema',reason='provider_manifest_mismatch');continue
        except Exception:
            record.update(status='invalid_schema',reason='invalid_provider_contract');continue
        try:
            callbacks=module.initialize()
            if set(callbacks)!=set(ids) or not all(callable(callbacks[name]) for name in ids):
                raise ValueError('implementation_missing')
            record.update(status='available',reason='engine_initialized')
            guide=capability_manifest.read_guide(record['engine_root']) if record.get('engine_root') else ''
            staged.extend({'product':record['product'],'definition':definition,'callback':callbacks[definition.name],
                           'guide':guide} for definition in definitions)
        except Exception:
            record.update(status='initialization_error',reason='engine_initialization_failed')
    # Detect all duplicates before registration, do not let first product silently win.
    counts={}
    for binding in staged:
        name=binding['definition'].name;counts[name]=counts.get(name,0)+1
    duplicates={name for name,count in counts.items() if count>1}
    for record in records:
        if set(record['ids'])&duplicates:record.update(status='duplicate',reason='duplicate_capability_id')
    invalid_products={r['product'] for r in records if r['status']!='available'}
    staged=[b for b in staged if b['product'] not in invalid_products]
    return {'products':records,'bindings':sorted(staged,key=lambda b:b['definition'].name)}


def register_discovered(discovered, registry, dispatcher, *, read_only=False):
    """Use only upstream Core handlers/registry; Host owns dispatcher and policy."""
    from sona_agent_core.adapters.capability import SyncCapabilityHandler
    eligible=[b for b in discovered['bindings'] if not read_only or b['definition'].risks==('read_only',)]
    for binding in eligible:
        if registry.get(binding['definition'].name) is not None:
            raise ValueError('duplicate capability: '+binding['definition'].name)
    registered=[]
    for binding in eligible:
        definition=binding['definition']
        if read_only and definition.risks!=('read_only',):continue
        if registry.get(definition.name) is not None:
            raise ValueError('duplicate capability: '+definition.name)
        callback=binding['callback']
        def facade(invocation, callback=callback):
            data=callback(invocation.call.arguments,invocation.call.tool_call_id)
            return {'status':'success','data':data}
        registry.register(SyncCapabilityHandler(definition,facade,dispatcher),replace=False)
        registered.append(definition.name)
    return registered
