import unittest,copy,random,struct,ctypes,tempfile,subprocess,shutil,math
from pathlib import Path
from skellforge import computational_ir as ci,shared_contract as sc
P=Path('examples/asset_demo.zip')
def bits(x):return struct.pack('d',x)
class Computation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=sc.read('examples/shared/contract.json');cls.g=sc.read('examples/computational/graph.json');cls.out,cls.cert=ci.optimize(cls.g,cls.doc,P)
    def test_certificate(self):
        self.assertEqual((self.cert['arithmetic_before'],self.cert['arithmetic_after']),(7,5));self.assertTrue(ci.verify(self.g,self.out,self.cert,self.doc,P));self.assertEqual(ci.optimize(self.out,self.doc,P)[0],self.out)
        self.assertIn('memory',self.out['updates']);self.assertNotIn('dead',[n['id'] for n in self.out['nodes']])
    def test_tamper(self):
        for target in ('graph','certificate'):
            o,c=copy.deepcopy(self.out),copy.deepcopy(self.cert)
            if target=='graph':o['states']['memory']=1
            else:c['arithmetic_after']=0
            with self.assertRaises(ValueError):ci.verify(self.g,o,c,self.doc,P)
    def test_invalid(self):
        for kind in ('forward','unknown','missing','cycle','core','nonfinite','extra'):
            g=copy.deepcopy(self.g)
            if kind=='forward':g['nodes'][5]['args']=['dead','g']
            elif kind=='unknown':g['nodes'][1]['ref']='fake'
            elif kind=='missing':g['updates']={}
            elif kind=='cycle':g['nodes'][5]['args']=['gainA','g']
            elif kind=='core':g['core_sha256']='0'*64
            elif kind=='nonfinite':g['states']['memory']=float('inf')
            else:g['nodes'][0]['code']='exec'
            with self.assertRaises(ValueError):ci.validate(g,self.doc,P)
    def test_simultaneous_state(self):
        g=copy.deepcopy(self.g);g['states']={'a':1.,'b':2.};g['nodes']=[{'id':'a','op':'state','ref':'a'},{'id':'b','op':'state','ref':'b'}];g['updates']={'a':'b','b':'a'};g['output']='a';r=ci.Reference(g,self.doc,P)
        self.assertEqual([r.sample(0,{}) for _ in range(5)],[1,2,1,2,1]);self.assertEqual(r.state,{'a':2.,'b':1.})
    def test_parameter_range(self):
        r=ci.Reference(self.g,self.doc,P)
        for p in ({},{'gain':61},{'gain':True},{'gain':float('nan')}):
            with self.assertRaises(ValueError):r.sample(1,p)
        self.assertEqual(r.state,{'memory':0.})
    def test_block_and_oracle(self):
        rng=random.Random(704);xs=[-0.,0.,5e-324,-5e-324]+[rng.uniform(-2,2) for _ in range(4096)];ps=[{'gain':rng.uniform(40,60)} for _ in xs];a=ci.Reference(self.g,self.doc,P);b=ci.Reference(self.out,self.doc,P);state=0.;expected=[]
        for x,p in zip(xs,ps):
            v=x*p['gain'];state=(v+v)*.5+state*.25;expected.append(bits(state))
        self.assertEqual([bits(x) for x in a.block(xs,ps)],expected)
        j=0;actual=[]
        while j<len(xs):
            k=rng.randint(1,512);actual.extend(b.block(xs[j:j+k],ps[j:j+k]));j+=k
        self.assertEqual(list(map(bits,actual)),expected);self.assertEqual(bits(a.state['memory']),bits(b.state['memory']));b.reset();self.assertEqual(b.state,{'memory':0.})
    def test_block_rejection_atomic(self):
        r=ci.Reference(self.g,self.doc,P);r.sample(.5,{'gain':45});initial=r.state.copy()
        for samples,params in [([1,2],[{'gain':45}]),([1,2],[{'gain':45},{'gain':99}])]:
            with self.assertRaises(ValueError):r.block(samples,params)
            self.assertEqual(r.state,initial)
    def test_signed_zero_no_reassociation(self):
        g=copy.deepcopy(self.g);g['states']={};g['updates']={};g['nodes']=[{'id':'negative','op':'const','value':-0.0},{'id':'positive','op':'const','value':0.0},{'id':'product','op':'mul','args':['negative','positive']}];g['output']='product'
        out,c=ci.optimize(g,self.doc,P);self.assertEqual(len(out['nodes']),3);self.assertEqual(bits(ci.Reference(out,self.doc,P).sample(0,{})),bits(-0.0))
    def test_native(self):
        rng=random.Random(705);samples=[(-0.,40.),(0.,60.),(5e-324,45.),(-5e-324,45.)]+[(rng.uniform(-2,2),rng.uniform(40,60)) for _ in range(4096)]
        expected=[];s=0.
        for x,p in samples:v=x*p;s=(v+v)*.5+s*.25;expected.append(bits(s))
        with tempfile.TemporaryDirectory() as tmp:
            for compiler in ('g++','clang++'):
                self.assertIsNotNone(shutil.which(compiler))
                for key,g in [('original',self.g),('optimized',self.out)]:
                    src,meta=ci.native_source(g,self.doc,P);cpp=Path(tmp)/(key+'.cpp');cpp.write_text(src);lib=Path(tmp)/(compiler+key+'.so');subprocess.run([compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-Wall','-Wextra','-Werror','-shared','-fPIC',str(cpp),'-o',str(lib)],check=True)
                    dll=ctypes.CDLL(str(lib));fn=dll.skell_process;ptr=ctypes.POINTER(ctypes.c_double);fn.argtypes=[ctypes.c_double,ptr,ptr];fn.restype=ctypes.c_double;dll.skell_reset.argtypes=[ptr];dll.skell_reset.restype=None;state=(ctypes.c_double*1)(99);dll.skell_reset(state);self.assertEqual(state[0],0);self.assertEqual(meta['state_bytes'],8)
                    for (x,p),e in zip(samples,expected):self.assertEqual(bits(fn(x,(ctypes.c_double*1)(p),state)),e);self.assertEqual(bits(state[0]),e)
                    dll.skell_reset(state);self.assertEqual(bits(state[0]),bits(0.))
