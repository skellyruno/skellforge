import tempfile,unittest,zipfile,copy
from pathlib import Path
from test_import import fixture,SOURCE
from skellforge.studio_zip_import import inspect_zip,structural_graph,export_source
EDITOR=SOURCE.replace('setSize(640, 360);','setSize(640, 360);\n    juce::AudioProcessorValueTreeState::SliderAttachment a(state, "gain", gain);')
PROCESSOR='''#include "DSP.h"
#include <cmath>
// #include "secret.h"
const char* example = "fake() { std::sin(0); }";
float Processor::shape(float x) { return std::tanh(x * 2.0f); }
void Processor::processBlock() {
    auto g = state.getRawParameterValue("gain");
    float y = shape(0.5f);
    other.shape(0.5f);
    float z = engine::filter(y);
    auto p = juce::AudioParameterFloat("gain", "Gain", 0, 1, .5f);
    // std::sin(2);
}
'''
class Structural(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.path=fixture(self.root/'source.zip',EDITOR)
        with zipfile.ZipFile(self.path,'a') as z:
            z.writestr('Demo/Source/PluginProcessor.cpp',PROCESSOR)
            z.writestr('Demo/Source/DSP.h','float engine::filter(float x) { return x / 2; }')
            z.writestr('Demo/other/DSP.h','float unrelated(float x) { return x; }')
    def tearDown(self):self.tmp.cleanup()
    def graph(self):return structural_graph(inspect_zip(self.path))
    def relations(self,g):
        nodes={n['id']:n for n in g['nodes']};return [(nodes[e['source']]['label'],e['relation'],nodes[e['target']]['label']) for e in g['edges']]
    def test_dependency_resolution(self):
        r=self.relations(self.graph());self.assertIn(('Demo/Source/PluginProcessor.cpp','includes','Demo/Source/DSP.h'),r);self.assertIn(('Demo/Source/PluginProcessor.cpp','include-unresolved','cmath'),r);self.assertFalse(any('secret.h' in a or 'secret.h' in c for a,b,c in r));self.assertNotIn(('Demo/Source/PluginProcessor.cpp','includes','Demo/other/DSP.h'),r)
    def test_functions_calls_and_math(self):
        g=self.graph();r=self.relations(g);self.assertIn(('Processor::processBlock','call-candidate','Processor::shape'),r);self.assertIn(('Processor::processBlock','call-unresolved','shape'),r);self.assertIn(('Processor::processBlock','call-candidate','engine::filter'),r);self.assertIn(('Processor::shape','math-call','std::tanh'),r);self.assertNotIn(('Processor::processBlock','math-call','std::sin'),r);self.assertIn(('engine::filter','operator-token','divide'),r);self.assertTrue(any(n.get('lifecycle')=='processBlock' for n in g['nodes']))
    def test_parameter_evidence(self):
        r=self.relations(self.graph());self.assertIn(('gain','binding-literal','gain'),r);self.assertIn(('Processor::processBlock','parameter-access','gain'),r);self.assertIn(('Demo/Source/PluginProcessor.cpp','parameter-declaration-candidate','gain'),r)
    def test_determinism_and_preservation(self):
        g=self.graph();self.assertEqual(g,self.graph());p=inspect_zip(self.path);r={c['symbol']:c['rect'][:] for c in p.editors[0]['controls']};r['gain'][0]+=5;dest=self.root/'out.zip';export_source(p,0,r,dest);after=structural_graph(inspect_zip(dest));old=set(self.relations(g));new=set(self.relations(after));self.assertEqual(old,new);self.assertNotEqual(g['source_zip_sha256'],after['source_zip_sha256'])
    def test_ambiguous_calls_abstain(self):
        with zipfile.ZipFile(self.path,'a') as z:z.writestr('Demo/Other.cpp','float engine::filter(float x) { return x; }')
        r=self.relations(self.graph());self.assertNotIn(('Processor::processBlock','call-candidate','engine::filter'),r);self.assertIn(('Processor::processBlock','call-unresolved','engine::filter'),r)
    def test_archive_mutation(self):
        p=inspect_zip(self.path)
        with zipfile.ZipFile(self.path,'a') as z:z.writestr('added.cpp','void f() {}')
        self.assertRaises(ValueError,structural_graph,p)
    def test_bounds(self):
        from unittest.mock import patch
        with patch('skellforge.studio_zip_import.STRUCT_MAX_NODES',4),patch('skellforge.studio_zip_import.STRUCT_MAX_EDGES',2):g=self.graph()
        self.assertTrue(g['truncated']);self.assertLessEqual(len(g['nodes']),4);self.assertLessEqual(len(g['edges']),2);ids={n['id'] for n in g['nodes']};self.assertTrue(all(e['source'] in ids and e['target'] in ids for e in g['edges']))
