import asyncio,base64,json,unittest
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from test_kumar_gameplay import B, signed
from kumar_fun import DistrictFun,lucky_find,MAX_IMAGE
from kumar_gameplay import RuleError
from kumar_webapp import KumarWebApi, RateLimiter, dispatch

PNG=base64.b64encode(bytes.fromhex('89504e470d0a1a0a')+b'synthetic').decode()
class DistrictFunTests(unittest.TestCase):
 def setUp(self):
  B.LONG_TERM_MEMORY={}
  for u in (1,2,3,4):B.get_user_economy(u,f'Player {u}')['balance']=10000
  self.clock=datetime(2026,11,18,12,tzinfo=timezone.utc)
  self.clock_patch=patch.object(B,'now_local',side_effect=lambda:self.clock);self.clock_patch.start();self.addCleanup(self.clock_patch.stop)
  self.game=DistrictFun(B)
 def test_house_once_and_shared_wall(self):
  self.game.act(1,'furniture',{'item':'sofa'})
  self.assertEqual(B.get_user_economy(1)['balance'],8800)
  with self.assertRaises(RuleError):self.game.act(2,'furniture',{'item':'sofa'})
  self.assertEqual(B.get_user_economy(2)['balance'],10000)
  self.game.act(2,'wall',{'text':'Здарова <3'})
  with self.assertRaises(RuleError):self.game.act(2,'wall',{'text':'спам'})
  self.assertEqual(self.game.view(1)['wall'][0]['text'],'Здарова <3')
  B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
  self.assertEqual(DistrictFun(B).view(2)['furniture'],['sofa'])
 def test_court_vote_expiry_and_badge(self):
  self.game.act(1,'case_create',{'target':2,'text':'Кто сделал шаурму?'})
  case=self.game.data['cases'][0]
  for user in (1,2):
   with self.assertRaises(RuleError):self.game.act(user,'case_vote',{'id':case['id'],'choice':1})
  self.game.act(3,'case_vote',{'id':case['id'],'choice':1})
  with self.assertRaises(RuleError):self.game.act(3,'case_vote',{'id':case['id'],'choice':2})
  self.clock+=timedelta(days=1,seconds=1);self.game.settle();self.game.settle()
  self.assertEqual((case['status'],case['winner']),('done',1))
  self.assertEqual(B.get_user_economy(1)['court_wins'],1)
  self.assertIn('⚖️ Победитель суда',KumarWebApi(B).snapshot({'id':1})['badges'])
  with self.assertRaises(RuleError):self.game.act(4,'case_vote',{'id':case['id'],'choice':2})
  self.assertTrue(any('Суд' in n['text'] for n in self.game.view(1)['news']))
 def test_meme_images_vote_rollover_and_no_replay(self):
  for bad in ('bad!',base64.b64encode(b'<svg>bad</svg>').decode(),base64.b64encode(b'\xff\xd8\xff'+b'x'*MAX_IMAGE).decode()):
   with self.assertRaises(RuleError):self.game.act(1,'meme_submit',{'text':'тест','image':bad})
  self.game.act(1,'meme_submit',{'text':'Мем один','image':PNG})
  self.game.act(2,'meme_submit',{'text':'Мем два','image':PNG})
  m=self.game.data['memes'][0]
  for user in (1,):
   with self.assertRaises(RuleError):self.game.act(user,'meme_vote',{'id':m['id']})
  self.game.act(3,'meme_vote',{'id':m['id']})
  with self.assertRaises(RuleError):self.game.act(3,'meme_vote',{'id':self.game.data['memes'][1]['id']})
  with self.assertRaises(RuleError):self.game.act(1,'meme_submit',{'text':'ещё','image':PNG})
  self.clock=datetime(2026,11,23,0,tzinfo=timezone.utc)
  self.game.settle();self.game.settle()
  self.assertEqual(self.game.data['meme_winner']['caption'],'Мем один')
  self.assertEqual(self.game.data['memes'],[])
  B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
  self.assertEqual(DistrictFun(B).view(4)['meme_winner']['image'],PNG)
  self.clock+=timedelta(days=7);self.game.settle()
  self.assertIsNone(self.game.data['meme_winner'])
 def test_collection_find_and_profile(self):
  with patch('kumar_fun.random.random',return_value=0),patch('kumar_fun.random.choice',return_value='key'):
   self.assertEqual(lucky_find(B,1),'🗝 Ключ от подвала')
  self.assertEqual(self.game.view(1)['collectibles']['key'],1)
  self.assertIn('🗝 Ключ от подвала',KumarWebApi(B).snapshot({'id':1})['badges'])
  with patch('kumar_fun.random.random',return_value=.99):self.assertIsNone(lucky_find(B,1))
 def test_successful_zamut_drop_chat_api(self):
  async def run():
   api=KumarWebApi(B);e=B.get_user_economy(1)
   cb=SimpleNamespace(from_user=SimpleNamespace(id=1,first_name='Player 1'),data='shop:zamut',answer=AsyncMock(),message=SimpleNamespace(edit_text=AsyncMock()))
   with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock),patch.object(B,'get_zamut_wait_seconds',return_value=0),patch('random.randint',return_value=180),patch('kumar_fun.random.choice',return_value='key'):
    with patch('random.random',side_effect=[.9,.9,0]):
     result=await api.act_zamut({'id':1},{})
    self.assertIn('Ключ от подвала',result['msg']);self.assertEqual(e['collectibles']['key'],1)
    e['zamut_ready_ts']=0
    with patch('random.random',side_effect=[.9,.9,0]):await B.shop_callback_handler(cb)
    self.assertEqual(e['collectibles']['key'],2)
    self.assertIn('Ключ от подвала',cb.message.edit_text.await_args.args[0])
  asyncio.run(run())
 def test_telegram_photo_submission_and_listing(self):
  async def run():
   async def download(photo,destination):destination.write(base64.b64decode(PNG))
   p=SimpleNamespace(file_size=16);u=SimpleNamespace(id=1,first_name='Player 1')
   m=SimpleNamespace(from_user=u,reply_to_message=SimpleNamespace(photo=[p]),answer=AsyncMock(),answer_photo=AsyncMock())
   with patch.object(B.bot,'download',side_effect=download),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
    await B.cmd_meme(m,SimpleNamespace(args='Проверка'))
    await B.cmd_memes(m)
   self.assertEqual(self.game.view(2)['memes'][0]['caption'],'Проверка')
   self.assertEqual(m.answer_photo.await_count,1)
  asyncio.run(run())
 def test_chat_and_signed_api_share_data(self):
  async def run():
   user=SimpleNamespace(id=1,first_name='Player 1');message=SimpleNamespace(from_user=user,answer=AsyncMock())
   with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
    await B.cmd_fun(message,SimpleNamespace(args='buy plant'))
    status,result=await dispatch(KumarWebApi(B),RateLimiter(),'GET','fun',signed(2),{})
    self.assertEqual(status,200);self.assertIn('plant',result['furniture'])
    status,result=await dispatch(KumarWebApi(B),RateLimiter(),'POST','fun',signed(2),{'action':'wall','text':'Привет!'})
    self.assertTrue(result['ok']);self.assertEqual(self.game.view(1)['wall'][0]['text'],'Привет!')
    self.assertEqual((await dispatch(KumarWebApi(B),RateLimiter(),'POST','fun','',{'action':'wall','text':'x'}))[0],401)
  asyncio.run(run())
