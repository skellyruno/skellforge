import copy, ctypes, math, random, shutil, struct, subprocess, tempfile, unittest
from pathlib import Path
from skellforge import behavioral_ir as bi, computational_ir as ci, shared_contract as sc
P=Path('examples/asset_demo.zip')
def bits(x):return struct.pack('>d',x)
def graph(doc):
    nodes=[]
    def add(i,op,**kw):nodes.append(dict(id=i,op=op,**kw))
    add('x','sample');add('gain','parameter',ref='gain');add('deadParam','parameter',ref='attack');add('a','state',ref='a');add('b','state',ref='b');add('eighth','const',value=.125);add('half','const',value=.5)
    for i,op,aa,bb in [('quarter','add','eighth','eighth'),('v1','mul','x','gain'),('v2','mul','x','gain'),('sum','add','v1','v2'),('avg','mul','sum','half'),('fb','mul','a','quarter'),('nextA','add','avg','fb'),('bfeed','mul','a','half'),('bdecay','mul','b','quarter'),('nextB','add','bfeed','bdecay'),('dead','mul','deadParam','half')]:add(i,op,args=[aa,bb])
    return dict(schema=ci.SCHEMA,core_sha256=doc['core_sha256'],states={'a':0.,'b':0.},nodes=nodes,output='nextA',updates={'a':'nextA','b':'nextB'})
DOMAIN={'sample':[-1.,1.],'states':{'a':[-100.,100.],'b':[-100.,100.]},'output':[-100.,100.]}
class Behavior(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=sc.read('examples/shared/contract.json');cls.g=graph(cls.doc);cls.out,cls.cert=bi.optimize(cls.g,cls.doc,P,DOMAIN)
    def test_independent_certificate(self):
        self.assertEqual((self.cert['arithmetic_before'],self.cert['arithmetic_after']),(11,8));self.assertTrue(bi.verify(self.g,self.out,self.cert,self.doc,P));self.assertEqual(self.cert['parameter_order'],['attack','gain']);self.assertEqual(bi.parameter_order(self.out),['gain'])
        # Independent checker accepts an equivalent alternate node order, not just optimizer replay.
        alt=copy.deepcopy(self.out);alt['nodes'][0],alt['nodes'][1]=alt['nodes'][1],alt['nodes'][0];c=bi._certificate(self.g,alt,self.doc,P,DOMAIN);self.assertTrue(bi.verify(self.g,alt,c,self.doc,P))
    def test_invariants(self):
        c=bi.bounds(self.g,self.doc,P,DOMAIN);self.assertEqual(c['evidence']['next_state'],{'a':[-85.,85.],'b':[-75.,75.]});self.assertTrue(bi.verify_bounds(self.g,self.doc,P,c))
        for domain in ({**DOMAIN,'states':{'a':[-10,10],'b':[-100,100]}},{**DOMAIN,'output':[-10,10]},{**DOMAIN,'sample':[-1e308,1e308]}):
            with self.assertRaises(ValueError):bi.bounds(self.g,self.doc,P,domain)
        c['evidence']['output']=[0,0]
        with self.assertRaises(ValueError):bi.verify_bounds(self.g,self.doc,P,c)
    def test_reject_unstable_or_wrong_initial(self):
        g=copy.deepcopy(self.g);next(n for n in g['nodes'] if n['id']=='eighth')['value']=.75
        with self.assertRaises(ValueError):bi.optimize(g,self.doc,P,DOMAIN)
        g=copy.deepcopy(self.g);g['states']['a']=101
        with self.assertRaises(ValueError):bi.optimize(g,self.doc,P,DOMAIN)
    def test_reject_candidate_and_certificate_tamper(self):
        for change in ('state','output','order','certificate'):
            o,c=copy.deepcopy(self.out),copy.deepcopy(self.cert)
            if change=='state':o['updates']['b']='nextA'
            elif change=='output':o['output']='nextB'
            elif change=='order':n=next(n for n in o['nodes'] if n['id']=='nextA');n['args'].reverse()
            else:c['parameter_order']=['gain']
            with self.assertRaises(ValueError):bi.verify(self.g,o,c,self.doc,P)
    def test_signed_zero_fold(self):
        g=copy.deepcopy(self.g);g.update(states={},updates={},nodes=[{'id':'a','op':'const','value':-0.},{'id':'b','op':'const','value':0.},{'id':'out','op':'mul','args':['a','b']}],output='out')
        o,c=bi.optimize(g,self.doc,P,{'sample':[-1,1],'states':{},'output':[0,0]});self.assertEqual(len(o['nodes']),1);self.assertEqual(bits(o['nodes'][0]['value']),bits(-0.));self.assertTrue(bi.verify(g,o,c,self.doc,P))
        bad=copy.deepcopy(o);bad['nodes'][0]['value']=0.
        with self.assertRaises(ValueError):bi._certificate(g,bad,self.doc,P,c['original_bounds']['domain'])
    def test_native_multistate_block(self):
        rng=random.Random(812);samples=[-0.,0.,5e-324,-5e-324,1.,-1.]+[rng.uniform(-1,1) for _ in range(8192)];gain=[rng.uniform(40,60) for _ in samples];attack=[rng.uniform(0,4) for _ in samples];expected=[];states=[];a=b=0.
        for x,g in zip(samples,gain):
            v=x*g;na=(v+v)*.5+a*.25;nb=a*.5+b*.25;a,b=na,nb;expected.append(bits(a));states.append((bits(a),bits(b)))
        ptr=ctypes.POINTER(ctypes.c_double)
        with tempfile.TemporaryDirectory() as tmp:
            for compiler in ('g++','clang++'):
                self.assertIsNotNone(shutil.which(compiler))
                for variant,out,cert in [('base',self.g,bi._certificate(self.g,self.g,self.doc,P,DOMAIN)),('opt',self.out,self.cert)]:
                    src,meta=bi.native_block(self.g,out,cert,self.doc,P);cpp=Path(tmp)/'kernel.cpp';cpp.write_text(src);lib=Path(tmp)/(compiler+variant+'.so');subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-Wall','-Wextra','-Werror','-shared','-fPIC',str(cpp),'-o',str(lib)],check=True)
                    d=ctypes.CDLL(str(lib));d.skell_reset.argtypes=[ptr];d.skell_reset.restype=None;f=d.skell_block;f.argtypes=[ptr,ptr,ptr,ptr,ctypes.c_size_t];f.restype=None;s=(ctypes.c_double*2)(99,99);d.skell_reset(s);self.assertEqual(list(s),[0,0]);self.assertEqual(meta['parameter_order'],['attack','gain']);f(None,None,s,None,0)
                    i=0
                    while i<len(samples):
                        n=min(rng.choice([1,7,16,64,127,256,511]),len(samples)-i);x=(ctypes.c_double*n)(*samples[i:i+n]);p=(ctypes.c_double*(n*2))(*(v for j in range(i,i+n) for v in (attack[j],gain[j])));f(x,p,s,x,n);self.assertEqual(list(map(bits,x)),expected[i:i+n]);self.assertEqual(tuple(map(bits,s)),states[i+n-1]);i+=n
                    d.skell_reset(s);self.assertEqual(list(s),[0,0])
    def test_domain_extremes(self):
        # Interval proof conservatively includes the entire declared gain range.
        for x in (-1.,1.):
            for gain in (40.,60.):
                r=ci.Reference(self.out,self.doc,P)
                for _ in range(4096):
                    y=r.sample(x,{'gain':gain});self.assertLessEqual(abs(y),100);self.assertTrue(all(abs(v)<=100 for v in r.state.values()))
