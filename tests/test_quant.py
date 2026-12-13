"""Synthetic equation/units and range fixtures, without executing a scientific workflow."""
import unittest

from wj_recovery import calculator


class QuantitativeParityTests(unittest.TestCase):
    def assertCalc(self, kind, args, expected):
        got=calculator(kind,args)
        self.assertEqual(list(got),list(expected))
        for k,a in expected.items():self.assertAlmostEqual(got[k],a,places=12)

    def test_dilution_modes_and_edge_ranges(self):
        self.assertCalc('dilution',dict(c1=10,c2=0,v2=30),
                      {'母液体积（与输入同单位）':0,'稀释液体积（与输入同单位）':30})
        self.assertCalc('dilution',dict(c1=10,c2=10,v2=30),
                      {'母液体积（与输入同单位）':30,'稀释液体积（与输入同单位）':0})
        self.assertCalc('dilution',dict(c1='0.7',c2='0.2',v2=7),
                      {'母液体积（与输入同单位）':2,'稀释液体积（与输入同单位）':5})
        self.assertCalc('fixed_mix',dict(initial=1,stock=5,target=2,volume=12),
                      {'应加入母液体积（同输入单位）':4,'混合总体积（同输入单位）':16})
        self.assertCalc('fixed_mix',dict(initial=2,stock=5,target=2,volume=12),
                      {'应加入母液体积（同输入单位）':0,'混合总体积（同输入单位）':12})
        for kind,args in [('dilution',dict(c1=1,c2=2,v2=4)),('dilution',dict(c1=1,c2='1e-400',v2=4)),
                          ('fixed_mix',dict(initial=3,stock=5,target=2,volume=12)),
                          ('fixed_mix',dict(initial=1,stock=2,target=2,volume=12))]:
            with self.subTest(kind=kind,args=args),self.assertRaises(ValueError):calculator(kind,args)

    def test_batch_recipe_writes_no_defaults_and_aggregates_mixed_units(self):
        text='\ufeffname,each,unit\r\n"合成,A",0.5,mL\r\nB,6,uL\r\nC,200,nL\r\nD,0,L'
        self.assertCalc('recipe_batch',dict(text=text,count=4,excess=25),
                        {'组分 合成,A（mL）':2.5,'组分 B（uL）':30,'组分 C（nL）':1000,
                         '组分 D（L）':0,'混合总量（μL）':2531})
        for bad in ['bad,header\nA,1,mL','name,each,unit\nA,0,mL','name,each,unit\na,1,mL\nA,2,mL',
                    'name,each,unit\na,3,mg','name,each,unit\na,nan,mL','name,each,unit\n"broken,1,mL',
                    'name,each,unit\n"bad\nlabel",1,mL']:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                calculator('recipe_batch',dict(text=bad,count=4,excess=25))
        for count,extra in [(2.5,0),(0,0),(1,100.1)]:
            with self.subTest(count=count,extra=extra),self.assertRaises(ValueError):
                calculator('recipe_batch',dict(text=text,count=count,excess=extra))

    def test_mass_units_and_protein_volume_identity(self):
        self.assertCalc('protein_mass',dict(concentration=2.5,volume=12),{'蛋白质量（μg）':30})
        self.assertCalc('protein_load',dict(concentration=2.5,mass=30),{'所需样品体积（μL）':12})
        self.assertCalc('concentration_ratio',dict(amount=2,source_unit='mg/mL',target_unit='ng/μL'),
                        {'质量浓度（ng/μL）':2000})
        self.assertCalc('concentration_ratio',dict(amount=1700,source_unit='ng/mL',target_unit='μg/mL'),
                        {'质量浓度（μg/mL）':1.7})
        with self.assertRaises(ValueError):calculator('protein_load',dict(concentration=0,mass=30))
        with self.assertRaises(ValueError):
            calculator('concentration_ratio',dict(amount=2,source_unit='mol/L',target_unit='mg/mL'))

    def test_curve_fit_inverse_edge_and_no_extrapolation(self):
        txt='x,y\n0,1\n1,3\n2,5\n3,7'
        self.assertCalc('fit_curve',dict(text=txt,response=7),
            {'拟合点数':4,'斜率 a':2,'截距 b':1,'决定系数 R²（描述性）':1,'校准 X 最小值':0,
             '校准 X 最大值':3, '由 y = ax + b 反算的 x':3})
        dec='x,y\n1.1,5.3\n2.2,3.1\n3.3,0.9'
        self.assertAlmostEqual(calculator('fit_curve',dict(text=dec,response='3.1'))['由 y = ax + b 反算的 x'],2.2)
        for k in ['x,y\n1,1\n1,4\n1,5','x,y\n1,2\n2,2\n3,2',
                  'x,y\n0,0\n1,1\n2,0','x,y\n0,0\n1,1','x,y\n0,1\n0,1\n2,Inf']:
            with self.subTest(k=k),self.assertRaises(ValueError):calculator('fit_curve',dict(text=k))
        with self.assertRaises(ValueError):calculator('fit_curve',dict(text=txt,response='7.0000000000000001'))
        self.assertNotIn('由 y = ax + b 反算的 x',calculator('fit_curve',dict(text=txt,response='')))
        self.assertAlmostEqual(calculator('fit_curve',dict(text='x,y\n0,0\n1,1\n2,1'))['决定系数 R²（描述性）'],0.75)

    def test_qpcr_reports_both_deltas_and_rcf_preserves_subnormal_radius(self):
        self.assertCalc('relative_expression',dict(target=21,reference=19,control=24,control_ref=20),
                      {'ΔΔCt':-2,'2^(-ΔΔCt)（等效率假设）':4,'ΔCt（样品）':2,'ΔCt（对照）':4})
        self.assertCalc('rcf',dict(rpm='1e160',radius='1e-320'),{'近似相对离心力（×g）':1.118e-5})
        self.assertCalc('rpm',dict(g=111.8,radius=10),{'估计转速（rpm）':1000})
        with self.assertRaises(ValueError):calculator('rcf',dict(rpm='1e-50',radius='1e-320'))
        with self.assertRaises(ValueError):calculator('rcf',dict(rpm='1e308',radius=100))


if __name__=='__main__':
    unittest.main()
