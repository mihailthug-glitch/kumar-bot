import unittest
import kumar_world as KW
import kumar_world_services as S

class PublicServicesTests(unittest.TestCase):
    def setUp(self):
        self.root={}
        KW.ensure_char(self.root, 7, {'bank':{},'hospital':{},'police':{}}, 100)
        self.econ={'balance':1000,'authority':0}
    def test_bank_deposit_withdraw_and_idempotency(self):
        a=S.bank(self.root,self.econ,7,'deposit',300,'tx1',101)
        self.assertEqual(self.econ['balance'],700)
        self.assertEqual(a['balance'],300)
        self.assertTrue(S.bank(self.root,self.econ,7,'deposit',300,'tx1',102)['duplicate'])
        S.bank(self.root,self.econ,7,'withdraw',100,'tx2',103)
        self.assertEqual(self.econ['balance'],800)
        self.assertEqual(self.root['kumar_world']['bank_accounts']['7'],200)
    def test_bank_failed_withdraw_does_not_mutate(self):
        with self.assertRaises(S.ServiceError): S.bank(self.root,self.econ,7,'withdraw',10,'tx3',101)
        self.assertEqual(self.econ['balance'],1000)
    def test_hospital_heals_and_charges_once(self):
        ch=self.root['kumar_world']['chars']['7']; ch['health']=60
        r=S.heal(self.root,self.econ,7,'heal1',101)
        self.assertEqual(r['health'],85); self.assertEqual(self.econ['balance'],850)
        self.assertTrue(S.heal(self.root,self.econ,7,'heal1',102)['duplicate'])
    def test_hospital_full_health_rejects_without_charge(self):
        with self.assertRaises(S.ServiceError): S.heal(self.root,self.econ,7,'heal2',101)
        self.assertEqual(self.econ['balance'],1000)
    def test_police_report_validation_and_rate_limit(self):
        r=S.police_report(self.root,7,'Прошу проверить ситуацию',100)
        self.assertEqual(r['status'],'new')
        with self.assertRaises(S.ServiceError): S.police_report(self.root,7,'Ещё одно обращение',120)

if __name__=='__main__': unittest.main()
