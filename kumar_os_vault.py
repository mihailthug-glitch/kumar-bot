"""PIN-protected in-game vault. PINs are salted PBKDF2 hashes."""
import hashlib,hmac,os,time
ITERATIONS=240000
def _hash(pin):
 if not isinstance(pin,str) or len(pin)!=4 or not pin.isdigit():raise ValueError('PIN должен состоять из 4 цифр.')
 salt=os.urandom(16); d=hashlib.pbkdf2_hmac('sha256',pin.encode(),salt,ITERATIONS); return f'pbkdf2_sha256${ITERATIONS}${salt.hex()}${d.hex()}'
def _verify(pin,encoded):
 try:
  scheme,rounds,salt,digest=encoded.split('$'); calc=hashlib.pbkdf2_hmac('sha256',pin.encode(),bytes.fromhex(salt),int(rounds)).hex(); return scheme=='pbkdf2_sha256' and hmac.compare_digest(calc,digest)
 except Exception:return False
def set_pin(econ,pin,decoy=False):
 v=econ['os_vault']; key='decoy_pin_hash' if decoy else 'pin_hash'; other='pin_hash' if decoy else 'decoy_pin_hash'
 if v.get(other) and _verify(pin,v[other]):raise ValueError('Основной и ложный PIN должны отличаться.')
 v[key]=_hash(pin)
def unlock(econ,pin,now=None):
 now=time.time() if now is None else float(now); v=econ['os_vault']
 if now<float(v.get('locked_until',0)):raise ValueError('Сейф заблокирован на 15 минут.')
 if v.get('decoy_pin_hash') and _verify(pin,v['decoy_pin_hash']):v['failed_attempts']=0;return 'decoy'
 if v.get('pin_hash') and _verify(pin,v['pin_hash']):v['failed_attempts']=0;return 'real'
 v['failed_attempts']=int(v.get('failed_attempts',0))+1
 if v['failed_attempts']>=3:
  v['failed_attempts']=0;v['locked_until']=now+900
  from kumar_os_v4_state import push_notification
  push_notification(econ,'security','Сейф заблокирован на 15 минут: три неверных PIN.')
  try:
   from kumar_os_audit import audit
   # audit is app-scoped and is emitted by API layer
  except Exception:pass
 raise ValueError('Неверный PIN-код.')
def add_note(econ,text):
 text=str(text).strip()
 if not text or len(text)>1000:raise ValueError('Заметка должна содержать 1–1000 символов.')
 n=econ['os_vault'].setdefault('notes',[]);n.append({'text':text,'ts':time.time()});del n[:-100]
def transfer_to_vault(econ,amount):
 from kumar_tx import debit
 amount=int(amount)
 if amount<=0:raise ValueError('Сумма должна быть положительной.')
 debit(econ,amount,reason='Перевод в Сейф');econ['os_vault']['balance']+=amount;return econ['os_vault']['balance']
def withdraw(econ,amount):
 from kumar_tx import credit
 amount=int(amount)
 if amount<=0 or amount>int(econ['os_vault'].get('balance',0)):raise ValueError('Недостаточно средств в Сейфе.')
 econ['os_vault']['balance']-=amount;credit(econ,amount,reason='Вывод из Сейфа');return econ['os_vault']['balance']
