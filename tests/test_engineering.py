import ctypes as c
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from skellforge.factory_engineering import analyze_pitch,fit_preferences,campaign,Knowledge,interface_contract
from skellforge.factory_unified_dsp import emit
from skellforge.factory_signal_ir import compile_signal
import struct,zlib

class Contracts(unittest.TestCase):
    def test_pitch_and_preferences(self):
        for rate in (44100,48000,96000):
            for hz in (110.,220.,440.):
                x=[.4*math.sin(2*math.pi*hz*i/rate)+.1*math.sin(4*math.pi*hz*i/rate) for i in range(8192)]
                r=analyze_pitch(rate,x);self.assertLess(abs(r['hz']-hz)/hz,.01);self.assertGreater(r['confidence'],.9)
                self.assertGreater(r['harmonics'][0],r['harmonics'][1])
        self.assertIsNone(analyze_pitch(48000,[0.]*2048)['hz'])
        rng=random.Random(7);self.assertIsNone(analyze_pitch(48000,[rng.uniform(-1,1) for _ in range(4096)])['hz'])
        # Synthetic labels verify mechanics, not human listening.
        def pairs(prefix):
            return [(prefix+str(i),(.1,.9,.9,.9),(.8,.1,.1,.1),'a') for i in range(4)]
        q=fit_preferences(pairs('train'),pairs('held'))
        self.assertTrue(q['promoted']);self.assertEqual(q['challenger_accuracy'],1.)
        with self.assertRaises(ValueError):fit_preferences(pairs('train'),pairs('train'))
        with tempfile.TemporaryDirectory() as root:
            k=Knowledge(root);a=k.append(q);b=k.append({'release_qualified':False,'result':'child'},(a,))
            self.assertEqual(len(Knowledge(root).read()),2)
            self.assertIn(a,k.read()[b]['parents'])
            with self.assertRaises(ValueError):k.append(q,('0'*64,))
            (Path(root)/(a+'.json')).write_text('{}')
            with self.assertRaises(ValueError):k.read()

@unittest.skipUnless(os.environ.get('FORGE_ENGINEERING_TEST'),'Native campaign qualification')
class Native(unittest.TestCase):
    def test_native(self):
        if not os.environ.get('FORGE_ENGINEERING_WORKER'):
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_engineering.py','-v'],
                               env=dict(os.environ,FORGE_ENGINEERING_WORKER=tmp),check=True,timeout=180)
            return
        root=Path(os.environ['FORGE_ENGINEERING_WORKER']);emit(root/'src')
        # Measure prepared native processing, outside the audio callback.
        cpp=root/'src/unified.cpp'
        with cpp.open('a',encoding='utf-8') as f:
            f.write(r'''
#include <chrono>
extern "C" double forge_measure(void* h,unsigned blocks) noexcept {
    if(!h||!blocks||blocks>1024)return -1.;
    std::array<double,256> a{},b{},u{},v{};
    for(unsigned i=0;i<256;++i)a[i]=.4*std::sin(.13*i);
    const double* in[2]={a.data(),b.data()};double* out[2]={u.data(),v.data()};
    for(unsigned i=0;i<8;++i)if(!forge_graph_process64(h,in,out,256))return -1.;
    auto start=std::chrono::steady_clock::now();
    for(unsigned i=0;i<blocks;++i)if(!forge_graph_process64(h,in,out,256))return -1.;
    return std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-start).count()/(256.*blocks);
}
''')
        with (root/'src/unified.def').open('a') as f:f.write('    forge_measure\n')
        subprocess.run(['cmake','-S',str(root/'src'),'-B',str(root/'build')]+
                       (['-A','x64'] if os.name=='nt' else ['-DCMAKE_BUILD_TYPE=Release']),check=True)
        subprocess.run(['cmake','--build',str(root/'build'),'--config','Release'],check=True)
        d=c.CDLL(str(next((root/'build').rglob('forge-unified.dll' if os.name=='nt' else 'libforge-unified.so'))))
        d.forge_graph_create.argtypes=[c.c_double,c.c_uint,c.c_void_p,c.c_size_t];d.forge_graph_create.restype=c.c_void_p
        d.forge_graph_destroy.argtypes=[c.c_void_p];d.forge_graph_destroy.restype=None
        d.forge_measure.argtypes=[c.c_void_p,c.c_uint];d.forge_measure.restype=c.c_double
        P=c.POINTER(c.c_double);fn=d.forge_graph_process64
        fn.argtypes=[c.c_void_p,c.POINTER(P),c.POINTER(P),c.c_size_t];fn.restype=c.c_int
        def render(blob,rate,x,block):
            h=d.forge_graph_create(rate,block,blob,len(blob));self.assertTrue(h);out=[]
            try:
                for i in range(0,len(x),block):
                    n=min(block,len(x)-i);A=c.c_double*n;a,b,u,v=A(*x[i:i+n]),A(),A(),A()
                    self.assertEqual(fn(h,(P*2)(a,b),(P*2)(u,v),n),1)
                    self.assertTrue(all(t==0 for t in v));out.extend(u)
            finally:d.forge_graph_destroy(h)
            return out
        def measure(blob,rate):
            h=d.forge_graph_create(rate,256,blob,len(blob));self.assertTrue(h)
            try:return min(d.forge_measure(h,64) for _ in range(3))
            finally:d.forge_graph_destroy(h)
        def fixture(rate,hz,phase):
            x=[.6*math.sin(2*math.pi*hz*i/rate+phase) for i in range(6000)]
            y=[.5*v+.5*v*v*v for v in x]
            return rate,x,y
        p,q=campaign(render,measure,'harmonics',[fixture(48000,193.,.1)],
                     [fixture(44100,233.,.7),fixture(96000,311.,1.2)])
        self.assertTrue(q['promoted']);self.assertLess(max(q['accepted_holdout']),1e-10)
        self.assertTrue(q['adversarial_pass']);self.assertGreater(q['candidate_count'],10)
        self.assertEqual(q['accepted']['hypothesis']['origin'],'harmonic-polynomial')
        self.assertEqual(q['accepted']['hypothesis']['defaults'][0],.5)
        ui=interface_contract(p);self.assertEqual(len(ui['panels'][0]['controls']),5)
        self.assertEqual(sum(x['active'] for x in ui['panels'][0]['controls']),2)
        # Verify existing compiler optimization on actual discovered source.
        source=q['accepted']['hypothesis']['source'];params=q['accepted']['hypothesis']['defaults']
        def wrap(blob):
            data=struct.pack('<8sI',b'SKFUG001',1)+struct.pack('<II5d',1,len(blob),*params,1.)+blob
            return data+struct.pack('<I',zlib.crc32(data)&0xffffffff)
        raw=compile_signal(source,optimize=False);opt=compile_signal(source)
        self.assertLessEqual(opt[8],raw[8])
        for rate in (44100,48000,96000):
            x=fixture(rate,287.,.8)[1]
            self.assertEqual(render(wrap(raw),rate,x,17),render(wrap(opt),rate,x,256))
        with tempfile.TemporaryDirectory() as tmp:
            k=Knowledge(tmp);key=k.append(q);self.assertEqual(k.read()[key]['report']['accepted']['sha256'],q['accepted']['sha256'])
        print('PASS autonomous native campaign',q['candidate_count'],q['baseline_holdout'],q['accepted_holdout'],
              'ns/frame',q['baseline']['ns_per_frame'],q['accepted']['ns_per_frame'],
              'compiler registers',raw[8],opt[8],'Pareto',len(q['pareto']),flush=True)
        # The exact V37 primitive bank is frozen before the test-only oracle
        # supplies audio. The solver has no target name or reference source.
        from skellforge.factory_generalization import grammar,plan,assess,HoldoutLedger
        from generalization_oracles import TASKS,fixture as external
        import hashlib,json
        frozen_grammar=grammar()
        fingerprint=hashlib.sha256(json.dumps(frozen_grammar,sort_keys=True,separators=(',',':'),
                                               allow_nan=False).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            ledger=HoldoutLedger(tmp)
            results=[]
            for i,task in enumerate(TASKS):
                training=[external(task,48000,.15+i,700,.79)]
                frozen=plan(render,measure,training,budget=48)
                self.assertEqual(frozen['plan']['grammar_sha256'],fingerprint)
                self.assertGreater(frozen['plan']['single_candidates'],40)
                self.assertLessEqual(frozen['plan']['composition_attempts'],48)
                # No holdout data is supplied until the plan is frozen.
                held=[external(task,44100,.73+i,1100,.64),external(task,96000,1.31+i,510,.88)]
                result=assess(render,frozen,held,ledger=ledger)
                self.assertEqual(result['solved'],max(result['accepted_errors'])<=.05)
                self.assertTrue(all(b<=a+1e-9 for a,b in zip(result['baseline_errors'],result['accepted_errors'])))
                self.assertEqual(result['plan_sha256'],frozen['sha256'])
                if result['promoted']:
                    self.assertLess(max(result['accepted_errors']),.95*max(result['baseline_errors']))
                    self.assertEqual(len(result['accepted_stages']),2)
                if task=='fractional_echo':
                    self.assertFalse(result['solved'],'Grammar lacks delayed waveform history')
                with self.assertRaisesRegex(ValueError,'spent'):assess(render,frozen,held,ledger=HoldoutLedger(tmp))
                with self.assertRaisesRegex(ValueError,'Previously used'):assess(render,frozen,training)
                corrupt={'plan':{**frozen['plan'],'budget':1},'sha256':frozen['sha256']}
                with self.assertRaisesRegex(ValueError,'changed'):assess(render,corrupt,held)
                results.append(result)
                print('PASS unseen black-box challenge',task,
                      {k:result[k] for k in ('single_candidates','candidate_count','composition_attempts',
                                             'baseline_errors','challenger_errors','accepted_errors','promoted','solved')},
                      'accepted',result['accepted_sha256'],flush=True)
            print('UNSEEN suite summary',sum(r['promoted'] for r in results),'promoted',
                  sum(r['solved'] for r in results),'under absolute error limit; grammar',fingerprint,flush=True)
            # Repair an unsolved frozen problem without seeing its source or
            # reusing spent fixtures. New broadband probe is authored in the
            # independent oracle module; no task labels reach the solver.
            from skellforge.factory_failure_intelligence import diagnose,qualify_extension
            from generalization_oracles import broadband_echo
            # Last task was fractional echo; the preceding V38 plan is frozen.
            failure=results[-1]
            self.assertFalse(failure['solved'])
            repair=diagnose(render,measure,frozen,failure,[broadband_echo(48000,1941,.72)])
            self.assertEqual(repair['plan']['hypothesis'],'missing-delayed-waveform')
            self.assertEqual(repair['plan']['selected']['family'],'delayed-waveform')
            held=[broadband_echo(44100,7431,.61),broadband_echo(96000,8532,.86)]
            repaired=qualify_extension(render,measure,repair,held,ledger=ledger)
            self.assertTrue(repaired['promoted'],repaired)
            self.assertTrue(repaired['solved'],repaired)
            self.assertLess(max(repaired['accepted_errors']),.01)
            self.assertTrue(repaired['adversarial_pass'])
            with self.assertRaisesRegex(ValueError,'spent'):
                qualify_extension(render,measure,repair,held,ledger=HoldoutLedger(tmp))
            with self.assertRaisesRegex(ValueError,'Previously used'):
                diagnose(render,measure,frozen,failure,training)
            # Negative control: pure instantaneous polynomial. Delay must not
            # be exposed solely because a prior task failed.
            rate,x,_=broadband_echo(48000,5551,.7)
            control=diagnose(render,measure,frozen,failure,[(rate,x,[.6*v+.2*v*v for v in x])])
            self.assertEqual(control['plan']['hypothesis'],'delay-not-supported-by-fit')
            self.assertTrue(all(r['family']!='delayed-waveform' for r in control['plan']['trials']))
            key=Knowledge(Path(tmp)/'research').append({'release_qualified':False,'result':failure})
            child=Knowledge(Path(tmp)/'research').append({'release_qualified':False,'plan':repair,'result':repaired},(key,))
            self.assertIn(key,Knowledge(Path(tmp)/'research').read()[child]['parents'])
            print('PASS failure-driven native extension',repair['plan']['hypothesis'],
                  'offline attempts',repair['plan']['offline_delay_attempts'],'native candidates',repair['plan']['native_candidates'],
                  'delay seconds',repair['plan']['selected']['delay_seconds'],
                  'prior',repaired['prior_errors'],'comparator',repaired['memoryless_comparator_errors'],
                  'accepted',repaired['accepted_errors'],'hash',repaired['accepted_sha256'],flush=True)
            # New challenge: a stable discrete-time recurrence outside V38's
            # primitive bank. Independent oracle, no topology/coefficients
            # supplied to the solver. Different seeds and rates.
            from skellforge.factory_capability_synthesis import synthesize,qualify_synthesis,load_capability
            def recurrence_fixture(rate,seed,amp):
                rng=random.Random(seed);x=[];y=[]
                for i in range(4096):
                    v=amp*rng.uniform(-1,1);x.append(v)
                    z=.29*v+.17*(x[-2] if i>=1 else 0.)
                    z+=.51*(y[-1] if i>=1 else 0.)-.27*(y[-2] if i>=2 else 0.)
                    y.append(z)
                return rate,x,y
            training=[recurrence_fixture(48000,6341,.8)]
            prior=plan(render,measure,training,budget=48)
            failed=assess(render,prior,[recurrence_fixture(44100,6342,.7)],ledger=ledger)
            self.assertFalse(failed['solved'])
            cap_plan=synthesize(render,measure,prior,failed,[recurrence_fixture(48000,6343,.75)])
            self.assertEqual(cap_plan['plan']['structural_attempts'],9)
            result=qualify_synthesis(render,measure,cap_plan,[recurrence_fixture(44100,6344,.7),
                                                            recurrence_fixture(96000,6345,.85)],ledger=ledger)
            self.assertTrue(result['promoted'],result)
            self.assertTrue(result['solved'])
            self.assertLess(max(result['accepted_errors']),1e-10)
            self.assertEqual(result['semantic_check']['cases'],16)
            self.assertTrue(result['semantic_check']['passed'])
            cap=load_capability(result['accepted_capability'])
            self.assertEqual(len(cap.feedback),2)
            # Reuse the generated operator as a first stage in a separate
            # composed graph; verify against an independent sequence oracle.
            from skellforge.factory_unified_dsp import Stage,compile_graph
            g=compile_graph([Stage('first','signal',cap.source()),Stage('second','signal','out=x*.5')])
            rate,x,y=recurrence_fixture(96000,6346,.9)
            got=render(g['capsule'],rate,x,17)
            self.assertLess(max(abs(u-.5*v) for u,v in zip(got,y)),1e-10)
            knowledge=Knowledge(Path(tmp)/'research')
            failure_key=knowledge.append({'release_qualified':False,'result':failed})
            record=knowledge.append({'release_qualified':False,'plan':cap_plan,'result':result},(failure_key,))
            self.assertIn(failure_key,knowledge.read()[record]['parents'])
            print('PASS synthesized recurrence capability',cap_plan['plan']['native_candidates'],
                  'prior',result['prior_errors'],'baseline',result['baseline_errors'],'accepted',result['accepted_errors'],
                  'semantics',result['semantic_check'],'certificate',cap.certificate(),
                  'capability',result['accepted_capability']['sha256'],flush=True)
            # Second qualification before a capability is admitted. Then reuse
            # it on a new composed target without changing its coefficients.
            from skellforge.factory_capability_registry import admit,admitted,reuse_plan,qualify_reuse
            admission,decision=admit(render,measure,knowledge,record,
                [recurrence_fixture(44100,6350,.71),recurrence_fixture(192000,6351,.81)],ledger=ledger)
            self.assertTrue(decision['admitted'])
            reopened=Knowledge(Path(tmp)/'research')
            self.assertEqual(admitted(reopened,admission)[0],cap)
            with self.assertRaisesRegex(ValueError,'Previously used'):
                admit(render,measure,reopened,record,[recurrence_fixture(44100,6344,.7),
                                                    recurrence_fixture(96000,6345,.85)],ledger=ledger)
            with self.assertRaises(ValueError):admitted(reopened,record)
            # A distinct target composition, independently evaluated in Python.
            def composed(rate,seed,amp):
                rate,x,y=recurrence_fixture(rate,seed,amp)
                return rate,x,[.5*v+.5*v*v*v for v in y]
            reuse=reuse_plan(render,measure,reopened,admission,[composed(48000,6360,.83)])
            self.assertLessEqual(reuse['plan']['additional_candidates'],7)
            newheld=[composed(44100,6361,.76),composed(96000,6362,.91)]
            reuse_result=qualify_reuse(render,measure,reopened,reuse,newheld,ledger=ledger)
            self.assertTrue(reuse_result['promoted'],reuse_result)
            self.assertTrue(reuse_result['solved'],reuse_result)
            self.assertLess(max(reuse_result['accepted_errors']),.05)
            with self.assertRaisesRegex(ValueError,'spent'):
                qualify_reuse(render,measure,reopened,reuse,newheld,ledger=ledger)
            # A wrong-target qualification cannot admit this capability.
            def unrelated(rate,seed,amp):
                rate,x,_=recurrence_fixture(rate,seed,amp)
                return rate,x,list(x)
            rejected,rejection=admit(render,measure,reopened,record,
                [unrelated(44100,6371,.7),unrelated(96000,6372,.8)],ledger=ledger)
            self.assertFalse(rejection['admitted'])
            with self.assertRaisesRegex(ValueError,'not admitted'):admitted(reopened,rejected)
            reused_key=reopened.append({'release_qualified':False,'plan':reuse,'result':reuse_result},(admission,))
            self.assertIn(admission,reopened.read()[reused_key]['parents'])
            print('PASS capability admission and reuse',
                  'admission errors',decision['result']['accepted_errors'],
                  'reuse baseline',reuse_result['baseline_errors'],'reuse accepted',reuse_result['accepted_errors'],
                  'baseline candidates',reuse['plan']['baseline_candidates'],
                  'additional candidates',reuse['plan']['additional_candidates'],
                  'wrong target rejected',not rejection['admitted'],flush=True)
            # Independently admit a second member with the same lag topology.
            def second_fixture(rate,seed,amp):
                rng=random.Random(seed);x=[];y=[]
                for i in range(4096):
                    v=amp*rng.uniform(-1,1);x.append(v)
                    z=.37*v-.13*(x[-2] if i>=1 else 0.)
                    z+=.42*(y[-1] if i>=1 else 0.)+.19*(y[-2] if i>=2 else 0.)
                    y.append(z)
                return rate,x,y
            second_prior=plan(render,measure,[second_fixture(48000,6400,.8)],budget=48)
            second_failure=assess(render,second_prior,[second_fixture(44100,6401,.7)],ledger=ledger)
            self.assertFalse(second_failure['solved'])
            second_plan=synthesize(render,measure,second_prior,second_failure,[second_fixture(48000,6402,.75)])
            second_result=qualify_synthesis(render,measure,second_plan,[second_fixture(44100,6403,.7),
                        second_fixture(96000,6404,.85)],ledger=ledger)
            self.assertTrue(second_result['promoted'],second_result)
            fk=reopened.append({'release_qualified':False,'result':second_failure})
            sk=reopened.append({'release_qualified':False,'plan':second_plan,'result':second_result},(fk,))
            ak,ad=admit(render,measure,reopened,sk,[second_fixture(44100,6405,.73),
                         second_fixture(96000,6406,.81)],ledger=ledger)
            self.assertTrue(ad['admitted'])
            from skellforge.factory_abstraction import abstract_family,discover,qualify_abstraction
            family=abstract_family(reopened,[admission,ak])
            self.assertEqual((family['family']['input_order'],family['family']['output_order']),(1,2))
            # A distinct nonlinear target uses the inferred lag topology.
            def nonlinear(rate,seed,amp):
                rng=random.Random(seed);x=[];y=[]
                for i in range(4096):
                    v=amp*rng.uniform(-1,1);x.append(v)
                    z=.61*v+.17*(x[-2] if i>=1 else 0.)
                    z+=.57*math.tanh(y[-1] if i>=1 else 0.)-.24*math.tanh(y[-2] if i>=2 else 0.)
                    y.append(z)
                return rate,x,y
            abstract=discover(render,measure,reopened,family,[nonlinear(48000,6450,.89)])
            held=[nonlinear(44100,6451,.77),nonlinear(96000,6452,.96)]
            report=qualify_abstraction(render,measure,reopened,abstract,held,ledger=ledger)
            self.assertTrue(report['promoted'],report)
            self.assertLess(max(report['accepted_errors']),1e-10)
            self.assertEqual(report['accepted_descriptor']['operator']['operator']['basis'],'tanh-feedback')
            key=reopened.append({'release_qualified':False,'plan':abstract,'result':report},(admission,ak))
            self.assertEqual(set(reopened.read()[key]['parents']),{admission,ak})
            print('PASS recursive abstraction',family['sha256'],'linear',report['baseline_errors'],
                  'nonlinear',report['accepted_errors'],'semantic error',report['native_reference_error'],
                  'simplification',report['simplification_error'],'cases',report['semantic_cases'],flush=True)
            # Qualify moving a pure activation across the history register.
            # Retain baseline when timing improvement is not reproducible.
            from skellforge.factory_transformations import discover as discover_transform,qualify_transformation
            transform=discover_transform(report['accepted_descriptor'],measure)
            self.assertEqual(transform['plan']['baseline']['tanh_instructions'],2)
            self.assertEqual(transform['plan']['selected']['tanh_instructions'],1)
            transformed=qualify_transformation(render,measure,transform,
                [nonlinear(44100,6461,.78),nonlinear(96000,6462,.93)],ledger=ledger,
                prior_inputs=abstract['plan']['training_inputs']+report['holdout_inputs'])
            self.assertTrue(transformed['equivalent'],transformed)
            self.assertEqual(transformed['semantic_cases'],16)
            self.assertLessEqual(transformed['max_native_difference'],1e-10)
            self.assertLessEqual(transformed['max_reference_difference'],1e-10)
            self.assertEqual(transformed['accepted'],transformed['challenger'] if transformed['promoted'] else transformed['baseline'])
            tk=reopened.append({'release_qualified':False,'plan':transform,'result':transformed},(key,))
            self.assertIn(key,reopened.read()[tk]['parents'])
            print('PASS qualified state transformation',
                  'tanh',transformed['baseline']['tanh_instructions'],transformed['challenger']['tanh_instructions'],
                  'registers',transformed['baseline']['registers'],transformed['challenger']['registers'],
                  'semantic cases',transformed['semantic_cases'],'max difference',transformed['max_native_difference'],
                  'reference',transformed['max_reference_difference'],'promoted',transformed['promoted'],
                  'timing',transformed['timing'],flush=True)
            # Exact algebraic proof and native qualification of two distinct
            # linear cascade families. Reference uses direct separate histories.
            from skellforge.factory_capability_synthesis import Recurrence
            from skellforge.factory_rational_transform import discover as discover_fusion,qualify_fusion
            for j,pair in enumerate((
                    (Recurrence((.25,),(.5,)),Recurrence((.5,-.25),())),
                    (Recurrence((.25,),(.25,)),Recurrence((.5,),(-.25,))))):
                fusion=discover_fusion([c.descriptor() for c in pair],measure)
                def probe(rate,seed):
                    rng=random.Random(seed);x=[.85*rng.uniform(-1,1) for _ in range(4096)]
                    return rate,x,list(x)
                result_fusion=qualify_fusion(render,measure,fusion,
                    [probe(44100,6500+2*j),probe(96000,6501+2*j)],ledger=ledger)
                self.assertTrue(result_fusion['equivalent'],result_fusion)
                self.assertEqual(result_fusion['semantic_cases'],16)
                self.assertEqual(result_fusion['challenger']['stage_count'],1)
                self.assertTrue(result_fusion['challenger']['proof']['cross_product_equal'])
                self.assertEqual(result_fusion['accepted'],result_fusion['challenger'] if result_fusion['promoted'] else result_fusion['baseline'])
                if j==0:
                    self.assertEqual(result_fusion['challenger']['kind'],'cancelled')
                    self.assertEqual(result_fusion['challenger']['state_slots'],0)
                fk=reopened.append({'release_qualified':False,'plan':fusion,'result':result_fusion})
                self.assertIn(fk,reopened.read())
                print('PASS exact rational transformation',j,result_fusion['challenger']['kind'],
                    'stages',result_fusion['baseline']['stage_count'],result_fusion['challenger']['stage_count'],
                    'state',result_fusion['baseline']['state_slots'],result_fusion['challenger']['state_slots'],
                    'registers',result_fusion['baseline']['registers'],result_fusion['challenger']['registers'],
                    'native error',result_fusion['native_difference'],'reference',result_fusion['reference_difference'],
                    'promoted',result_fusion['promoted'],'timing',result_fusion['timing'],flush=True)
            # Four-stage cascade: full fusion exceeds the supported feedback
            # order. Adjacent reductions can yield a two-step architecture.
            from skellforge.factory_transformation_sequences import discover as discover_sequence,qualify_sequence
            ds=[Recurrence((.25,),(.125,)).descriptor() for _ in range(4)]
            seq=discover_sequence(ds,measure)
            self.assertTrue(any(len(t['node']['steps'])>=2 for t in seq['plan']['trials']))
            seq_result=qualify_sequence(render,measure,seq,[probe(44100,6530),probe(96000,6531)],ledger=ledger)
            self.assertTrue(seq_result['selected_equivalent'],seq_result)
            self.assertTrue(seq_result['one_step_equivalent'])
            self.assertEqual(seq_result['semantic_cases'],16)
            self.assertLessEqual(max(seq_result['native_differences'].values()),1e-10)
            kk=reopened.append({'release_qualified':False,'plan':seq,'result':seq_result})
            self.assertIn(kk,reopened.read())
            print('PASS recursive transformation sequence','candidates',seq['plan']['candidate_count'],
                  'attempts',seq['plan']['attempts'],'selected steps',len(seq['plan']['selected']['steps']),
                  'one step stages',seq['plan']['one_step']['row']['stage_count'],
                  'accepted stages',seq_result['accepted']['row']['stage_count'],
                  'multi step win',seq_result['multi_step_win'],'semantic cases',seq_result['semantic_cases'],
                  'native errors',seq_result['native_differences'],
                  'timing',seq_result['timing'],'vs one step',seq_result['selected_vs_one_step'],flush=True)
            # Learn costs from separate exact rational graph families.
            # Freeze both limited-budget policies before exhaustive audit.
            from skellforge.factory_execution_intelligence import train as train_cost,plan_budgeted,evaluate_ranking
            import platform
            identity='ci-prepared-native-v1:'+platform.platform()+':'+platform.processor()
            def family(gain,feedback):
                return [Recurrence((gain,), (feedback,)).descriptor() for _ in range(4)]
            development=[family(.125,.125),family(.25,.25),family(.375,.125),
                         family(.125,-.25)]
            model=train_cost(development,measure,hardware_id=identity)
            mk=reopened.append({'release_qualified':False,'model':model})
            self.assertIn(mk,reopened.read())
            audits=[]
            for i,(gain,feedback) in enumerate(((.3125,.125),(.1875,-.125))):
                target=family(gain,feedback)
                learned=plan_budgeted(target,measure,model,hardware_id=identity,budget=2,policy='learned')
                static=plan_budgeted(target,measure,model,hardware_id=identity,budget=2,policy='static')
                self.assertEqual(learned['plan']['measured_candidates'],2)
                self.assertEqual(static['plan']['measured_candidates'],2)
                self.assertGreater(learned['plan']['unmeasured_candidates'],0)
                exhaustive=discover_sequence(target,measure)
                audit=evaluate_ranking(learned,static,exhaustive)
                qualified=qualify_sequence(render,measure,learned,
                    [probe(44100,6550+2*i),probe(96000,6551+2*i)],ledger=ledger)
                self.assertTrue(qualified['selected_equivalent'],qualified)
                self.assertTrue(qualified['one_step_equivalent'])
                audits.append(audit)
                k=reopened.append({'release_qualified':False,'plan':learned,'result':qualified,'audit':audit},(mk,))
                self.assertIn(mk,reopened.read()[k]['parents'])
                print('PASS learned execution budget',i,'observations',len(model['model']['observations']),
                    'audit',audit,'promoted',qualified['promoted'],'multi-step',qualified['multi_step_win'],
                    'native differences',qualified['native_differences'],flush=True)
            with self.assertRaisesRegex(ValueError,'context mismatch'):
                plan_budgeted(family(.3125,.125),measure,model,hardware_id=identity+'-different',budget=2)
            with self.assertRaisesRegex(ValueError,'family reused'):
                plan_budgeted(development[0],measure,model,hardware_id=identity,budget=2)
            # Hold out mixed FIR/IIR and cancellation topologies, rather
            # than merely new coefficients in the four-identical-stage bank.
            from skellforge.factory_active_execution import active_plan,update_model,audit_active
            targets=[
                [Recurrence((.125,),(.25,)),Recurrence((.5,-.125),()),
                 Recurrence((.25,.125),()),Recurrence((.25,),(-.125,))],
                [Recurrence((.125,.0625),(.125,)),Recurrence((.25,),(-.25,)),
                 Recurrence((.375,),(.125,)),Recurrence((.25,-.125),())]]
            current=model;parent=mk;active_history=[]
            for i,chain in enumerate(targets):
                ds=[c.descriptor() for c in chain]
                active=active_plan(ds,measure,current,hardware_id=identity,min_budget=2,max_budget=4)
                count=active['plan']['measured_candidates']
                self.assertGreaterEqual(count,1)
                self.assertLessEqual(count,4)
                static=plan_budgeted(ds,measure,current,hardware_id=identity,budget=count,policy='static')
                exhaustive=discover_sequence(ds,measure)
                audit=audit_active(active,static,exhaustive)
                result=qualify_sequence(render,measure,active,
                    [probe(44100,6570+2*i),probe(96000,6571+2*i)],ledger=ledger)
                self.assertTrue(result['selected_equivalent'],result)
                self.assertTrue(result['one_step_equivalent'])
                active_history.append(active)
                updated=update_model(current,active,hardware_id=identity)
                self.assertEqual(updated['model']['parent_model'],current['sha256'])
                self.assertEqual(len(updated['model']['observations']),len(current['model']['observations'])+count+1)
                ak=reopened.append({'release_qualified':False,'plan':active,'result':result,'audit':audit},(parent,))
                parent=reopened.append({'release_qualified':False,'model':updated},(ak,))
                current=reopened.read()[parent]['report']['model']
                with self.assertRaisesRegex(ValueError,'Previously measured'):
                    active_plan(ds,measure,current,hardware_id=identity)
                print('PASS adaptive execution search',i,'audit',audit,'model observations',
                    len(current['model']['observations']),'native differences',result['native_differences'],
                    'promoted',result['promoted'],'multi-step',result['multi_step_win'],flush=True)
            # Research portfolio: block unrepresentable exact coefficients
            # before native timing; choose two of three unfamiliar tasks.
            from skellforge.factory_experiment_intelligence import campaign as research_campaign,compare_campaigns
            portfolio=[
                [Recurrence((.15625,),(.0625,)).descriptor() for _ in range(4)],
                [Recurrence((.1,),()).descriptor() for _ in range(2)],
                [Recurrence((.0625,),(.375,)).descriptor(),Recurrence((.5,-.1875),()).descriptor(),
                 Recurrence((.375,),(.0625,)).descriptor(),Recurrence((.25,-.015625),()).descriptor()],
                [Recurrence((.09375,.03125),(.0625,)).descriptor(),Recurrence((.3125,),(-.125,)).descriptor(),
                 Recurrence((.4375,),(.0625,)).descriptor(),Recurrence((.1875,-.03125),()).descriptor()]]
            intelligent=research_campaign(portfolio,measure,current,active_history,hardware_id=identity,policy='learned')
            fifo=research_campaign(portfolio,measure,current,active_history,hardware_id=identity,policy='fifo')
            ic=intelligent['campaign'];fc=fifo['campaign']
            self.assertEqual(len(ic['blocked_groups']),1)
            self.assertEqual(ic['actual_measurements'],4)
            self.assertEqual(fc['actual_measurements'],4)
            oracle=[discover_sequence(v['descriptors'],measure) for v in ic['tasks']
                    if not v['blocked'] and v['profile']['candidates']>=ic['candidate_budget']]
            audit=compare_campaigns(intelligent,fifo,oracle)
            for i,r in enumerate(ic['records']):
                result=qualify_sequence(render,measure,r['plan'],[probe(44100,6590+2*i),probe(96000,6591+2*i)],ledger=ledger)
                self.assertTrue(result['selected_equivalent'],result)
                self.assertTrue(result['one_step_equivalent'])
                reopened.append({'release_qualified':False,'plan':r['plan'],'result':result},(parent,))
            # Store compact decision/evidence record separately from large
            # native plans. No audit labels enter final model.
            pk=reopened.append({'release_qualified':False,'campaign_sha256':intelligent['sha256'],
                'decisions':ic['decisions'],'blocked':[v for v in ic['tasks'] if v['blocked']],
                'records':[r['experience'] for r in ic['records']],'audit':audit,
                'final_model':ic['final_model']},(parent,))
            self.assertIn(pk,reopened.read())
            print('PASS recursive experiment intelligence','blocked',ic['blocked_groups'],
                  'task candidates',[v['profile']['candidates'] for v in ic['tasks']],
                  'audit',audit,'model observations',len(ic['final_model']['model']['observations']),flush=True)
            # Recover the actual blocked V48 exact-coefficient task. Reuse
            # the qualified representational rule on a new feedback cascade.
            from skellforge.factory_capability_evolution import discover as evolve_capability,qualify_extension as qualify_evolution,admitted_rule
            blocked=next(v for v in ic['tasks'] if v['blocked'])
            ev=evolve_capability(blocked['descriptors'],measure)
            self.assertEqual(ev['plan']['failure']['group'],blocked['group'])
            er=qualify_evolution(render,measure,ev,[probe(44100,6610),probe(96000,6611)],ledger=ledger)
            self.assertTrue(er['equivalent'],er)
            self.assertEqual(er['semantic_cases'],16)
            rule=admitted_rule(ev,er)
            ek=reopened.append({'release_qualified':False,'plan':ev,'result':er},(pk,))
            record=reopened.read()[ek]['report']
            rule=admitted_rule(record['plan'],record['result'])
            novel=[Recurrence((.1,),(.2,)).descriptor(),Recurrence((.3,),(-.1,)).descriptor()]
            next_ev=evolve_capability(novel,measure,prior_capability=rule)
            next_er=qualify_evolution(render,measure,next_ev,[probe(44100,6612),probe(96000,6613)],ledger=ledger,
                                     prior_inputs=er['holdout_inputs'])
            self.assertTrue(next_er['equivalent'],next_er)
            self.assertEqual(next_er['semantic_cases'],16)
            nk=reopened.append({'release_qualified':False,'plan':next_ev,'result':next_er},(ek,))
            self.assertIn(ek,reopened.read()[nk]['parents'])
            for i,(ep,rr) in enumerate(((ev,er),(next_ev,next_er))):
                print('PASS failure-driven coefficient evolution',i,'rejection',ep['plan']['failure']['rejection_counts'],
                    'representation',ep['plan']['selected']['representation'],
                    'stages',ep['plan']['baseline']['stage_count'],ep['plan']['selected']['stage_count'],
                    'native error',rr['native_difference'],'reference error',rr['reference_difference'],
                    'semantic cases',rr['semantic_cases'],'promoted',rr['promoted'],'timing',rr['timing'],flush=True)
