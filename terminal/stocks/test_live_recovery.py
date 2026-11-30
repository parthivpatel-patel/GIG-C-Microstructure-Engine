"""Worker recovery only,with deterministic fake transport;no listeners or provider IO."""
import asyncio,unittest
from unittest.mock import patch
from .test_final import client,ready
from .test_reconnect_stability import FakeSocket

class LiveRecovery(unittest.IsolatedAsyncioTestCase):
 def test_minute_bars_retain_documented_vwap_and_trade_count_atomically(self):
  from .test_final import packet,quote

  c=client();c.channels=('bars',);c.phase='SUBSCRIBE_SENT'
  c.process(packet({'T':'subscription','bars':['AAPL']}))
  bar={'T':'b','S':'AAPL','t':quote()['t'],'o':100.,'h':102.,'l':99.,'c':101.,
       'v':125,'vw':100.75,'n':2**64-1}
  event,=c.process(packet(bar))
  self.assertEqual(event['data'],{'open':'100.0','high':'102.0','low':'99.0','close':'101.0',
                                  'volume':'125','vwap':'100.75','trade_count':str(2**64-1)})
  self.assertEqual(event['wire_binary64']['vw'],float(100.75).hex())
  self.assertEqual(c.view()['observations'][0]['data'],event['data'])

  legacy=bar.copy()
  legacy.pop('vw');legacy.pop('n')
  prior,=c.process(packet(legacy))
  self.assertNotIn('vwap',prior['data'])
  self.assertNotIn('trade_count',prior['data'])

  before=(c.receipts,c.history[:],c.latest.copy())
  fresh=dict(bar,t=bar['t'].replace('123456789','123456790'))
  for field,value in [('n',True),('n',-1),('n',float(2**64)),('n',1.5),('vw',0),('vw',float('inf')),('vw',None)]:
   with self.subTest(field=field,value=value),self.assertRaises(ValueError):
    c.process(packet(fresh,{**fresh,field:value}))
   self.assertEqual((c.receipts,c.history,c.latest),before)

 async def test_transient_provider_errors_reconnect_with_a_fresh_generation(self):
  from .test_final import packet
  c=client();attempts=[];fences=[];initial=c.generation
  class Refused:
   async def __aenter__(self):
    attempts.append(c.generation);return self
   async def __aexit__(self,*_):pass
   async def recv(self):
    return packet({'T':'error','code':(407,500,406)[len(attempts)-1]})
  def backoff(*_args,**_kwargs):
   fences.append((c.state,c.phase,c.socket,c.failure_context['provider_code']))
   return .001
  c.connector=lambda *_args,**_kwargs:Refused()
  with patch('terminal.stocks.retry.retry_delay',side_effect=backoff):
   await c.run()
  self.assertEqual(attempts,[initial+1,initial+2,initial+3])
  self.assertEqual(fences,[('BACKOFF','DISCONNECTED',None,'407'),('BACKOFF','DISCONNECTED',None,'500')])
  self.assertEqual((c.state,c.reason,c.failures),('FAILED','provider_error_406',2))
  self.assertEqual(c.view()['recovery']['source_loss'],'UNKNOWN_NO_EXCHANGE_SEQUENCE')
 async def test_reconnect_deduplicates_only_within_the_current_generation(self):
  from .test_final import packet,quote
  c=client();attempts=[]
  trade={'T':'t','S':'AAPL','t':quote()['t'],'i':27,'p':100.,'s':4}
  class Repeating(FakeSocket):
   async def recv(self):
    if self.index<3:return await super().recv()
    self.index+=1
    if self.index in (4,5):return packet(quote(),trade)
    if len(attempts)==1:raise OSError('AUTHORED_RECONNECT')
    return packet({'T':'error','code':406})
  def connect(*args,**kwargs):
   attempts.append(c.generation);return Repeating(self,len(attempts))
  c.connector=connect
  with patch('terminal.stocks.retry.retry_delay',return_value=0):await c.run()
  self.assertEqual((c.receipts,c.duplicates),(4,4))
  self.assertEqual([r['generation'] for r in c.history],[attempts[0]]*2+[attempts[1]]*2)
  self.assertEqual([r['generation'] for r in c.trade_history['AAPL']],[attempts[1]])
 async def test_handover_accepts_same_source_row_after_subscription_ack(self):
  from .test_final import packet,quote
  c=client();ready(c);previous,=c.process(packet(quote()))
  c.pending={'step':'SUBSCRIBE_SENT','symbols':('AAPL',),'channels':('quotes','trades'),'started':100}
  current,=c.process(packet({'T':'subscription','quotes':['AAPL'],'trades':['AAPL']},quote()))
  self.assertEqual(current['generation'],previous['generation']+1)
  self.assertEqual(current['identity_sha256'],previous['identity_sha256'])
  self.assertEqual(c.process(packet(quote())),[])
 async def test_successive_in_place_handovers_use_the_acknowledged_generation(self):
  import msgpack
  from .test_final import packet, quote

  c = client()
  incoming, outgoing = asyncio.Queue(), asyncio.Queue()
  connections = []

  class HandoverSocket:
   async def __aenter__(self):
    connections.append(self)
    return self

   async def __aexit__(self, *_):
    pass

   async def recv(self):
    return await incoming.get()

   async def send(self, raw):
    await outgoing.put(msgpack.unpackb(raw))

  async def sent():
   getter = asyncio.create_task(outgoing.get())
   try:
    done, _ = await asyncio.wait({getter, c.task}, timeout=1,
                                 return_when=asyncio.FIRST_COMPLETED)
    self.assertIn(getter, done, f'expected socket control message: {c.reason}')
    return getter.result()
   finally:
    if not getter.done():
     getter.cancel()
     await asyncio.gather(getter, return_exceptions=True)

  async def observed(symbol, expected_generation):
   for _ in range(1000):
    if c.latest.get(symbol + ':quote'):
     break
    if c.task.done():
     self.fail(f'worker stopped before observing {symbol}: {c.reason}')
    await asyncio.sleep(.001)
   self.assertIn(symbol + ':quote', c.latest, f'quote not published: {c.reason}')
   self.assertEqual(c.latest[symbol + ':quote']['generation'], expected_generation)
   self.assertEqual(c.symbols, (symbol,))
   self.assertEqual(c.state, 'SUBSCRIBED')

  c.connector = lambda *args, **kwargs: HandoverSocket()
  await c.start(['AAPL'])
  try:
   incoming.put_nowait(packet({'T': 'success', 'msg': 'connected'}))
   self.assertEqual((await sent())['action'], 'auth')
   incoming.put_nowait(packet({'T': 'success', 'msg': 'authenticated'}))
   self.assertEqual(await sent(), {'action': 'subscribe', 'quotes': ['AAPL'], 'trades': ['AAPL']})
   generation = c.generation
   incoming.put_nowait(packet({'T': 'subscription', 'quotes': ['AAPL'], 'trades': ['AAPL']}, quote()))
   await observed('AAPL', generation)

   for step, (previous, replacement) in enumerate((('AAPL', 'NVDA'), ('NVDA', 'MSFT')), 1):
    await c.start([replacement])
    self.assertEqual(await sent(), {'action': 'unsubscribe', 'quotes': [previous], 'trades': [previous]})
    incoming.put_nowait(packet({'T': 'subscription', 'quotes': [], 'trades': []}))
    self.assertEqual(await sent(), {'action': 'subscribe', 'quotes': [replacement], 'trades': [replacement]})
    incoming.put_nowait(packet({'T': 'subscription', 'quotes': [replacement], 'trades': [replacement]},
                               dict(quote(), S=replacement)))
    await observed(replacement, generation + step)
   self.assertEqual(len(connections), 1)
   self.assertEqual([row['generation'] for row in c.history], list(range(generation, generation + 3)))
  finally:
   await c.close()
 async def test_handover_deadline_interrupts_idle_read_and_is_shared_by_both_acks(self):
  import msgpack
  from .test_final import packet

  for acknowledge_first in (False, True):
   with self.subTest(acknowledge_first=acknowledge_first):
    worker=client()
    receive_started, reconnected = asyncio.Event(), asyncio.Event()
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    sockets=[]
    second_receive_budget=[]
    clock=[100.]
    worker.clock=lambda:clock[0]

    class Socket:
     async def __aenter__(self):
      sockets.append(self)
      if len(sockets)>1:reconnected.set()
      return self

     async def __aexit__(self, *_):
      pass

     async def recv(self):
      if worker.phase=='SUBSCRIBED' and worker.pending is None:receive_started.set()
      if worker.pending and worker.pending['step']=='SUBSCRIBE_SENT':
       second_receive_budget.append(worker._receive_timeout.when()-asyncio.get_running_loop().time())
      return await incoming.get()

     async def send(self, raw):
      outgoing.put_nowait(msgpack.unpackb(raw))

    async def next_control():
     return (await asyncio.wait_for(outgoing.get(),1))['action']

    worker.connector=lambda *_args,**_kwargs:Socket()
    window=.8 if acknowledge_first else .125
    with patch('terminal.stocks.live.SUBSCRIPTION_ACK_SECONDS',window), \
         patch('terminal.stocks.retry.retry_delay',return_value=0):
     await worker.start(['AAPL'])
     try:
      incoming.put_nowait(packet({'T':'success','msg':'connected'}))
      self.assertEqual(await next_control(),'auth')
      incoming.put_nowait(packet({'T':'success','msg':'authenticated'}))
      self.assertEqual(await next_control(),'subscribe')
      incoming.put_nowait(packet({'T':'subscription','quotes':['AAPL'],'trades':['AAPL']}))
      await asyncio.wait_for(receive_started.wait(),1)
      generation=worker.generation

      await worker.start(['NVDA'])
      self.assertEqual(await next_control(),'unsubscribe')
      if acknowledge_first:
       # Advance the injected monotonic clock before the first ACK.
       # Inspect the next scheduled budget instead of racing a test timeout
       # against the worker's remaining interval under a loaded runner.
       clock[0]+=.4
       incoming.put_nowait(packet({'T':'subscription','quotes':[],'trades':[]}))
       self.assertEqual(await next_control(),'subscribe')
      await asyncio.wait_for(reconnected.wait(),2)
      if acknowledge_first:
       budget,=second_receive_budget
       self.assertLessEqual(budget,.402)
      else:
       self.assertEqual(second_receive_budget,[])
      self.assertEqual(len(sockets),2)
      self.assertEqual(worker.generation,generation+1)
      self.assertEqual(worker.symbols,('NVDA',))
      self.assertEqual(worker.failures,1)
      self.assertEqual(worker.receipts,0)
     finally:
      await worker.close()

 async def test_finished_worker_with_stale_subscription_can_be_explicitly_restarted(self):
  c=client();ready(c)
  async def done():pass
  c.task=asyncio.create_task(done());await c.task;c.phase='DISCONNECTED';c.state='FAILED';c.pending={'step':'SUBSCRIBE_SENT','symbols':('AAPL',),'channels':('quotes','trades'),'started':100}
  with patch.object(c,'run',new=done):await c.start(['AAPL'])
  self.assertIsNone(c.pending);self.assertEqual(c.symbols,('AAPL',));await c.close()
 async def test_external_worker_interruption_cannot_keep_subscribed_status(self):
  c=client();started=asyncio.Event()
  class Hanging:
   async def __aenter__(self):self.index=0;return self
   async def __aexit__(self,*_):pass
   async def recv(self):
    from .test_final import packet
    frames=[{'T':'success','msg':'connected'},{'T':'success','msg':'authenticated'},{'T':'subscription','quotes':['AAPL'],'trades':['AAPL']}]
    if self.index<3:row=frames[self.index];self.index+=1;return packet(row)
    started.set();await asyncio.Event().wait()
   async def send(self,_):pass
  c.connector=lambda *a,**k:Hanging();task=asyncio.create_task(c.run());await started.wait();task.cancel()
  with self.assertRaises(asyncio.CancelledError):await task
  self.assertEqual(c.state,'RECOVERY_REQUIRED');self.assertEqual(c.phase,'DISCONNECTED');self.assertIsNone(c.socket)
 async def test_invalid_restart_does_not_clear_orphan_pending_state(self):
  c=client()
  async def done():pass
  c.task=asyncio.create_task(done());await c.task;c.phase='DISCONNECTED';c.state='FAILED';c.pending={'step':'SUBSCRIBE_SENT','symbols':('AAPL',),'channels':('quotes','trades')}
  before=dict(c.pending)
  with self.assertRaises(ValueError):await c.start(['../invalid'])
  self.assertEqual(c.pending,before);self.assertEqual(c.state,'FAILED');await c.close()
 async def test_active_handover_cannot_be_overwritten_by_a_new_start(self):
  c=client();ready(c);c.task=asyncio.create_task(asyncio.Event().wait());c.pending={'step':'SUBSCRIBE_SENT','symbols':('AAPL',),'channels':('quotes','trades')}
  with self.assertRaisesRegex(ValueError,'subscription_update_pending'):await c.start(['NVDA'])
  self.assertEqual(c.pending['symbols'],('AAPL',));await c.close()
 async def test_explicit_stop_cleans_worker_socket_and_pending_state(self):
  c=client();opened=asyncio.Event()
  class Hanging:
   async def __aenter__(self):opened.set();return self
   async def __aexit__(self,*_):pass
   async def recv(self):await asyncio.Event().wait()
  c.connector=lambda *a,**k:Hanging();c.task=asyncio.create_task(c.run());await opened.wait();await c.close()
  self.assertEqual(c.state,'STOPPED');self.assertEqual(c.phase,'DISCONNECTED');self.assertIsNone(c.socket);self.assertIsNone(c.pending);self.assertTrue(c.view()['recovery']['requires_fresh_observation']);self.assertFalse(c.view()['recovery']['hot_l3_restored'])
 async def test_handover_derivation_uses_the_exact_published_symbol_window(self):
  from .test_final import packet,quote
  c=client();ready(c);c.process(packet(quote()));c.pending={'step':'SUBSCRIBE_SENT','symbols':('NVDA',),'channels':('quotes','trades'),'started':100}
  c.process(packet({'T':'subscription','quotes':['NVDA'],'trades':['NVDA']}));view=c.view()
  self.assertEqual(view['history'],[]);self.assertEqual(len(c.history),1)
  self.assertEqual(view['trade_reconciliation']['NVDA']['input_records'],len(view['history']))
 async def test_concurrent_subscription_commands_cannot_orphan_a_second_worker(self):
  c=client();ready(c);active=set();started=[];peak=[0]
  async def worker():
   task=asyncio.current_task();active.add(task);started.append(task);peak[0]=max(peak[0],len(active))
   try:await asyncio.Event().wait()
   finally:active.discard(task)
  with patch.object(c,'run',new=worker):
   try:
    await c.start(['AAPL']);await asyncio.sleep(0)
    await asyncio.gather(c.start(['NVDA']),c.start(['MSFT']));await asyncio.sleep(0)
    self.assertEqual(peak[0],1);self.assertEqual(len(active),1)
   finally:
    await c.close()
    for task in started:
     if not task.done():task.cancel()
    await asyncio.gather(*started,return_exceptions=True)
 async def test_retired_socket_cannot_publish_a_frame_into_current_generation(self):
  from .test_final import packet,quote
  c=client();ready(c);current=object();c.socket=current;before=c.view()
  with self.assertRaisesRegex(ValueError,'stale_transport_frame'):c.process(packet(quote()),socket_owner=object())
  self.assertEqual(c.view(),before)
  self.assertEqual(len(c.process(packet(quote()),socket_owner=current)),1)
 async def test_message_authentication_has_one_window_after_open(self):
  import msgpack
  from .test_final import packet

  for stalled_phase in ('welcome','send','ack'):
   with self.subTest(stalled_phase=stalled_phase):
    worker=client()
    worker.retry_budget=1
    stalled=asyncio.Event()
    sent=[]
    received=[]

    class Socket:
     async def __aenter__(self):
      return self

     async def __aexit__(self, *_):
      pass

     async def recv(self):
      received.append(worker.phase)
      if len(received)==1 and stalled_phase!='welcome':
       return packet({'T':'success','msg':'connected'})
      stalled.set()
      await asyncio.Event().wait()

     async def send(self, raw):
      sent.append(msgpack.unpackb(raw)['action'])
      if stalled_phase=='send':
       stalled.set()
       await asyncio.Event().wait()

    worker.connector=lambda *_args,**_kwargs:Socket()
    auth_timeout=.5 if stalled_phase=='ack' else .1
    with patch('terminal.stocks.live.AUTHENTICATION_SECONDS',auth_timeout), \
         patch('terminal.stocks.live.SUBSCRIPTION_ACK_SECONDS',.1):
     await worker.start(['AAPL'])
     try:
      await asyncio.wait_for(stalled.wait(),1)
      await asyncio.wait_for(asyncio.shield(worker.task),2)
      self.assertEqual((worker.state,worker.phase,worker.failures),
                       ('FAILED','DISCONNECTED',1))
      self.assertEqual(worker.reason,'retry_budget_exhausted')
      self.assertEqual(worker.receipts,0)
      self.assertIsNone(worker.socket)
      self.assertEqual(sent,[] if stalled_phase=='welcome' else ['auth'])
      self.assertEqual(received,['CONNECTED_PENDING','AUTH_SENT'] if stalled_phase=='ack'
                       else ['CONNECTED_PENDING'])
     finally:
      await worker.close()

  # Alpaca's request deadline does not establish a delivery clock for
  # the authentication acknowledgment. Keep its separate receive budget.
  worker=client()
  sent=[]
  subscribed=asyncio.Event()
  class LateAckSocket:
   async def __aenter__(self):return self
   async def __aexit__(self,*_):pass
   async def recv(self):
    if worker.phase=='CONNECTED_PENDING':
     return packet({'T':'success','msg':'connected'})
    if worker.phase=='AUTH_SENT':
     await asyncio.sleep(.26)
     return packet({'T':'success','msg':'authenticated'})
    await asyncio.Event().wait()
   async def send(self,raw):
    sent.append(msgpack.unpackb(raw)['action'])
    if sent[-1]=='subscribe':subscribed.set()

  worker.connector=lambda *_args,**_kwargs:LateAckSocket()
  with patch('terminal.stocks.live.AUTHENTICATION_SECONDS',.2), \
       patch('terminal.stocks.live.SUBSCRIPTION_ACK_SECONDS',.8):
   await worker.start(['AAPL'])
   try:
    await asyncio.wait_for(subscribed.wait(),1)
    self.assertEqual(sent,['auth','subscribe'])
    self.assertEqual(worker.generation,1)
    self.assertEqual(worker.failures,0)
   finally:
    await worker.close()

 async def test_provider_auth_failure_is_classified_by_phase_without_echoing_message_or_guessing_code(self):
  from .test_final import packet
  c=client()
  class Refused:
   async def __aenter__(self):self.i=0;return self
   async def __aexit__(self,*args):pass
   async def send(self,_):pass
   async def recv(self):
    self.i+=1
    return packet({'T':'success','msg':'connected'})if self.i==1 else packet({'T':'error','code':999999999999,'msg':'AUTHORED_SECRET_MUST_NOT_BE_REFLECTED'})
  c.connector=lambda *a,**k:Refused();await c.run();r=c.view()['last_failure']
  self.assertEqual(r['category'],'PROVIDER_AUTH_REJECTION');self.assertEqual(r['phase'],'AUTH_SENT');self.assertEqual(r['provider_code'],'999999999999');self.assertNotIn('AUTHORED_SECRET',str(c.view()))
 async def test_uncooperative_shutdown_is_bounded_fenced_and_cannot_publish_late_frames(self):
  from .test_final import packet,quote
  c=client();c.shutdown_seconds=.001;release=asyncio.Event();entered=asyncio.Event();starts=[];late=[]
  async def worker():
   c.phase='CONNECTED_PENDING';ready(c);marker=object();c.socket=marker;starts.append(marker);entered.set()
   while not release.is_set():
    try:await release.wait()
    except asyncio.CancelledError:continue
   try:c.process(packet(quote()),socket_owner=marker)
   except ValueError as exc:late.append(str(exc))
  with patch.object(c,'run',new=worker):
   await c.start(['AAPL']);await asyncio.wait_for(entered.wait(),1);before=c.receipts;closing=asyncio.create_task(c.close())
   try:
    done,_=await asyncio.wait({closing},timeout=.05)
    self.assertTrue(done,'close must not wait forever for a worker that suppresses cancellation')
    with self.assertRaisesRegex(ValueError,'worker_shutdown_pending'):await closing
    with self.assertRaisesRegex(ValueError,'worker_shutdown_pending'):await c.start(['NVDA'])
    self.assertEqual(len(starts),1);self.assertIsNone(c.socket);self.assertEqual(c.receipts,before);self.assertNotEqual(c.state,'SUBSCRIBED')
   finally:
    release.set();await asyncio.sleep(0)
    await asyncio.gather(closing,return_exceptions=True);await c.close()
   self.assertEqual(late,['stale_transport_frame']);self.assertEqual(c.receipts,before)
