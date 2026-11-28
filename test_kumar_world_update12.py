import pytest
import kumar_world as KW
import kumar_world_update12 as U

class Econ(dict): pass

def test_catalog_and_inventory_consumption():
    root={'kumar_world':{'chars':{'1':{'health':90,'place':'park','hunger':40,'energy':20}},'inventory':{'1':{'food_burger':1}}}}
    out=U.consume(root,1,'food_burger',1000)
    assert out['hunger']==70 and out['energy']==25
    assert root['kumar_world']['inventory']['1']=={}
    assert U.player_stats(root,1)['stats']['items_used']==1

def test_consume_requires_owned_item():
    root={'kumar_world':{'chars':{'1':{'health':100}}}}
    with pytest.raises(ValueError): U.consume(root,1,'drink_water',1000)

def test_police_wanted_workflow():
    root={'kumar_world':{'chars':{'2':{'health':100}}}}
    assert U.police_action(root,9,'wanted_add',2,100,reason='Кража')['wanted']['reason']=='Кража'
    U.police_action(root,9,'wanted_remove',2,101)
    assert U.player_stats(root,2)['wanted'] is None

def test_checkout_charges_once_and_records_stats():
    root={'kumar_world':{'chars':{'7':{'health':100,'place':'supermarket'}},'inventory':{'7':{}}}}
    st={'treasury':0,'treasury_log':[]}; econ={'balance':1000}
    cart=[{'item':'food_burger','qty':2},{'item':'drink_water','qty':1}]
    result=U.checkout(root,st,econ,7,cart,'checkout-1',1234)
    assert result['total']==400
    assert econ['balance']==600
    assert root['kumar_world']['inventory']['7']=={'food_burger':2,'drink_water':1}
    duplicate=U.checkout(root,st,econ,7,cart,'checkout-1',1235)
    assert duplicate['duplicate'] and econ['balance']==600
    assert U.player_stats(root,7)['stats']['purchases']==1

def test_checkout_rejects_bad_quantity_without_charge():
    root={'kumar_world':{'chars':{'7':{'health':100}},'inventory':{'7':{}}}}
    econ={'balance':1000}; st={'treasury':0}
    with pytest.raises(ValueError): U.checkout(root,st,econ,7,[{'item':'food_burger','qty':0}],'bad',1234)
    assert econ['balance']==1000
