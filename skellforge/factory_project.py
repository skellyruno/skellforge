"""Validated explicit graph projects, interactive DSP, controls and portable presets.

No free-form code, no implicit host adapter, no catalog reservation. Each new
graph is a DEV product; changes to graph contract invalidate old preset state
unless a separately reviewed migration is implemented.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
from dataclasses import asdict

from .factory_v2 import Node, graph, token
from .factory_identity import canonical_uuid, class_ids, descriptors, Parameter
from .factory_interactive import _generate
from .factory_control_header import render


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def load(path):
    if path.stat().st_size > 262144:
        raise ValueError('Project exceeds 256 KiB')
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object)


def project(spec, previous=None):
    required = {'schema', 'product_uuid', 'nodes', 'edges', 'values'}
    optional = {'variant', 'presets'}
    if not isinstance(spec, dict) or not required <= spec.keys() or spec.keys()-required-optional or type(spec['schema']) is not int or spec['schema'] != 1:
        raise ValueError('Unsupported project schema')
    product_id = canonical_uuid(spec['product_uuid'])
    variant = token(spec.get('variant', 'native-dev'))
    if not isinstance(spec['nodes'], list) or not 2 <= len(spec['nodes']) <= 256:
        raise ValueError('Invalid project nodes')
    if not isinstance(spec['edges'], list) or len(spec['edges']) > 2048:
        raise ValueError('Invalid project edges')
    if not isinstance(spec['values'], dict):
        raise ValueError('Invalid project values')
    for n in spec['nodes']:
        if not isinstance(n, dict) or set(n) != {'id', 'kind', 'channels'}:
            raise ValueError('Invalid node fields')
    for e in spec['edges']:
        if not isinstance(e, list) or len(e) != 2 or not all(isinstance(x, str) for x in e):
            raise ValueError('Invalid edge fields')
    nodes = tuple(Node(**n) for n in spec['nodes'])
    edges = tuple(tuple(e) for e in spec['edges'])
    ir = graph(nodes, edges)
    old, retired = (), ()
    if previous is not None:
        if (previous.get('schema') != 1 or previous.get('product_uuid') != product_id
                or previous.get('variant') != variant or previous.get('processor_fuid') != class_ids(product_id,variant)[0]
                or previous.get('controller_fuid') != class_ids(product_id,variant)[1]):
            raise ValueError('Previous manifest belongs to another product/variant')
        old = tuple(Parameter(**p) for p in previous['parameters'])
        retired = tuple(tuple(p) for p in previous['retired'])
    # Validate raw types/ranges before canonicalizing equivalent numeric values.
    params, tomb = descriptors(product_id,nodes,edges,spec['values'],old,retired)
    values = {p.key: float(p.default) for p in params}
    params, tomb = descriptors(product_id,nodes,edges,values,old,retired)
    if not 1 <= len(params) <= 32:
        raise ValueError('Interactive project supports 1..32 controls')
    # Never splice user identifiers into C++. Assign unique internal symbols
    # deterministically in lexical graph order, preserving external parameter IDs.
    symbols = {n['id']: (n['id'] if n['kind'] in ('input','output') else f'g{i:03d}')
               for i,n in enumerate(ir['nodes'])}
    mapped = tuple(Node(symbols[n.id],n.kind,n.channels) for n in nodes)
    mapped_edges = tuple((symbols[a],symbols[b]) for a,b in edges)
    mapped_values = {symbols[k]:v for k,v in values.items()}
    proc, ctrl = class_ids(product_id,variant)
    manifest = {'schema': 1,'status':'unreserved_dev_manifest','product_uuid':product_id,
                'variant':variant,'processor_fuid':proc,'controller_fuid':ctrl,
                'graph':ir,'parameters':[asdict(p) for p in params],'retired':list(tomb),
                'host_automation_verified':False}
    source, manifest = _generate(mapped,mapped_edges,mapped_values,params,manifest,symbols)
    # Visual metadata is descriptive only. Existing native pilot renderer has
    # three slots; a generalized host/editor adapter is still required.
    order = {key:i for i,key in enumerate(ir['order'])}
    display = sorted(params,key=lambda p:order[p.key])
    cols = min(4,len(display))
    manifest['ui_layout'] = {'schema':1,'columns':cols,'rows':(len(display)+cols-1)//cols,
        'controls':[{'parameter_id':p.id,'title':p.key.replace('-',' ').replace('_',' ').title(),
                     'row':i//cols,'column':i%cols} for i,p in enumerate(display)]}
    manifest['source_kind'] = 'explicit_graph'
    manifest['vst3_export_verified'] = False
    presets = spec.get('presets',{})
    if not isinstance(presets,dict) or len(presets)>32 or 'factory-default' in presets:
        raise ValueError('Invalid or reserved preset name')
    known = {p.key for p in params}
    blobs = {}
    for name, overrides in [('factory-default',{}),*sorted(presets.items())]:
        token(name)
        if not isinstance(overrides,dict) or set(overrides)-known:
            raise ValueError('Unknown preset parameter')
        vals = [p.normalize(overrides.get(p.key,p.default)) for p in params]
        blobs[name] = bytes.fromhex(manifest['state_fingerprint'])+struct.pack('<'+'d'*len(vals),*vals)
    return source,manifest,render(params,named=True),blobs


def export(spec, output, previous=None):
    source, manifest, header, presets = project(spec,previous)
    output.mkdir()  # exclusive; never replace an existing project
    (output/'graph.cpp').write_text(source,encoding='utf-8',newline='\n')
    (output/'GeneratedControls.h').write_text(header,encoding='utf-8',newline='\n')
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    folder=output/'presets'
    folder.mkdir()
    for name,blob in presets.items():
        (folder/(name+'.forgepreset')).write_bytes(blob)
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec',type=pathlib.Path,required=True)
    p.add_argument('--previous',type=pathlib.Path)
    p.add_argument('--out',type=pathlib.Path,required=True)
    a=p.parse_args()
    try:
        export(load(a.spec),a.out,load(a.previous) if a.previous else None)
    except (ValueError,TypeError,KeyError,OSError) as exc:
        p.error(str(exc))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
