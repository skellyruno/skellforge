"""Unified Studio draft graph and reviewed archive dispatch."""
from pathlib import Path
import zipfile
from dataclasses import replace
from .factory_unified_product import Product
from .factory_unified_dsp import design_graph,compile_graph


def open_source(path):
    from .factory_signal_plugin import SignalSession
    from .studio_workbench import Session
    path=Path(path)
    if path.stat().st_size>20_000_000:raise ValueError('Oversize source archive')
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        if len(names)!=len(set(names)):raise ValueError('Duplicate source archive entry')
    kinds=[k for k in ('studio-session.json','signal-session.json','product.skellgraph') if k in names]
    if len(kinds)!=1:raise ValueError('Unknown or ambiguous source project')
    return {'studio-session.json':Session,'signal-session.json':SignalSession,'product.skellgraph':Product}[kinds[0]].open(path)


class UnifiedGraph:
    """A new structural graph gets a new UUID; unchanged stages retain targets by key."""
    def __init__(self,session=None):
        self.original=session if isinstance(session,Product) else None
        self.nodes=list(self.original.graph['stages']) if self.original else []
        self.used={s.key for s in self.nodes};self.serial=0
    def add(self,kind):
        if kind not in ('signal','spectral') or len(self.nodes)>=4:raise ValueError('Unified Instant supports one to four stages')
        clause='signal: soft clip with drive 2' if kind=='signal' else 'spectral: reduce muddiness'
        while True:
            self.serial+=1;key='stage_'+str(self.serial)
            if key not in self.used:break
        stage=replace(design_graph(clause)['stages'][0],key=key)
        self.nodes.append(stage);self.used.add(key)
    def edit(self,index,clause):
        if not 0<=index<len(self.nodes):raise ValueError('Select a stage')
        proposed=design_graph(clause)['stages']
        if len(proposed)!=1:raise ValueError('Edit one stage at a time')
        stage=replace(proposed[0],key=self.nodes[index].key)
        candidate=list(self.nodes);candidate[index]=stage
        compile_graph(candidate);self.nodes=candidate
    def move(self,index,direction):
        other=index+direction
        if 0<=index<len(self.nodes) and 0<=other<len(self.nodes):
            self.nodes[index],self.nodes[other]=self.nodes[other],self.nodes[index];return other
        return index
    def remove(self,index):
        if not 0<=index<len(self.nodes):raise ValueError('Select a stage')
        self.nodes.pop(index)
    def create(self):
        if not 1<=len(self.nodes)<=4:raise ValueError('Unified Instant supports one to four stages')
        p=Product(self.nodes)
        if self.original:
            old={q['key']:self.original.values[q['id']] for q in self.original.manifest['parameters']}
            stages={s.key:s for s in self.original.graph['stages']}
            unchanged={s.key for s in self.nodes if stages.get(s.key)==s}
            for q in p.manifest['parameters']:
                if q['stage'] in unchanged and q['key'] in old:p.set(q['id'],old[q['key']])
        return p
