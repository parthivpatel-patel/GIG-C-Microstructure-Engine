"""Pure bounded reference reconciliation,not an exchange-complete or executable tape.

Consumes normalized observations in capture order. Cancellation removal requires
an explicit profile tied to the source origin. The Alpaca stock v2 profile covers
action C only and changes the retained derivation. Raw observations stay intact.
"""
import copy,hashlib,json,re
from fractions import Fraction
from .prices import decimal

AUTHORED_CANCEL_PROFILE = 'AUTHORED_CANCEL_C_V1'
ALPACA_CANCEL_PROFILE = 'ALPACA_STOCK_V2_CANCEL_C_V1'
CANCEL_ORIGINS = {
 AUTHORED_CANCEL_PROFILE: 'HISTORICAL_SYNTHETIC',
 ALPACA_CANCEL_PROFILE: 'OBSERVED_OFFICIAL_RESPONSE',
}

class Rejected(ValueError):pass

def _reference(value):
 if type(value)is not str or not 1<=len(value)<=64 or any(not 32<ord(c)<127 for c in value):raise Rejected('REFERENCE')
 return value

def _amount(value):
 try:return Fraction(decimal(value,True))
 except (ValueError,TypeError,OverflowError):raise Rejected('NUMERIC')from None

def _wire(value):return {'numerator':str(value.numerator),'denominator':str(value.denominator)}

def reconcile(history,symbol,generation,*,cancellation_contract=None,include_action_lineage=False,include_valuation=False):
 if type(history)is not list or len(history)>256:raise ValueError('trade_tape_record_budget')
 if type(symbol)is not str or not re.fullmatch(r'[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?',symbol) or type(generation)is not int or not 0<=generation<2**53:raise ValueError('trade_tape_scope')
 if cancellation_contract is not None and (type(cancellation_contract) is not str or cancellation_contract not in CANCEL_ORIGINS):raise ValueError('trade_tape_cancel_contract')
 if type(include_action_lineage)is not bool:raise ValueError('trade_tape_lineage_profile')
 if type(include_valuation)is not bool:raise ValueError('trade_tape_valuation_profile')
 active={};retired=set();seen={};parents=[];actions=[];prior=0;origin=None;session=None;duplicates=corrections=cancels=processed=relevant=0;error=None
 for row in history:
  receipt=None
  try:
   if type(row)is not dict:raise Rejected('SCHEMA')
   if type(row.get('symbol'))is not str or not re.fullmatch(r'[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?',row['symbol']) or type(row.get('generation'))is not int or not 0<=row['generation']<2**53:raise Rejected('SCOPE')
   if row.get('symbol')!=symbol or row.get('generation')!=generation:continue
   relevant+=1;receipt=row.get('receipt_index')
   capture=row.get('source_session_id')
   if type(capture)is not str or not re.fullmatch('[a-f0-9]{32}',capture)or session not in (None,capture):raise Rejected('SOURCE_SESSION')
   session=capture
   if type(receipt)is not int or not prior<receipt<2**53:raise Rejected('CAPTURE_ORDER')
   prior=receipt
   kind=row.get('kind')
   if kind in ('quote','bar'):processed+=1;continue
   if kind not in ('trade','correction','cancel'):raise Rejected('UNSUPPORTED_KIND')
   current_origin=row.get('origin')
   if current_origin not in ('HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE') or origin not in (None,current_origin):raise Rejected('ORIGIN')
   origin=current_origin
   if row.get('provider')!='alpaca' or row.get('feed')!='iex':raise Rejected('SOURCE')
   exchange=_reference(row.get('exchange_codes',{}).get('x'));tape=_reference(row.get('tape_code'))
   stamp=row.get('source_timestamp_ns')
   if type(stamp)is not str or not re.fullmatch(r'0|[1-9][0-9]{0,23}',stamp):raise Rejected('SOURCE_CLOCK')
   identity=row.get('identity_sha256');parent=row.get('source_sha256')
   if any(type(h)is not str or not re.fullmatch('[a-f0-9]{64}',h)for h in (identity,parent)):raise Rejected('PROVENANCE')
   data=row.get('data');conditions=row.get('conditions',{})
   if type(data)is not dict or len(data)>16 or any(type(k)is not str or type(v)is not str or len(k)>64 or len(v)>256 for k,v in data.items()):raise Rejected('DATA')
   if type(conditions)is not dict or len(conditions)>3 or any(k not in ('c','oc','cc') or v is not None and (type(v)is not list or len(v)>32 or any(type(c)is not str or len(c)>16 for c in v))for k,v in conditions.items()):raise Rejected('CONDITIONS')
   if kind=='trade':_reference(row.get('trade_id'))
   elif row.get('trade_id')is not None:raise Rejected('REFERENCE')
   semantic=json.dumps([kind,exchange,tape,stamp,row.get('trade_id'),data,conditions],sort_keys=True,separators=(',',':'))
   if identity in seen:
    if seen[identity]!=semantic:raise Rejected('IDENTITY_CONFLICT')
    duplicates+=1;processed+=1;continue
   seen[identity]=semantic;parents.append(parent)
   scope=(exchange,tape)
   if kind=='trade':
    reference=_reference(row.get('trade_id'));key=(*scope,reference)
    if key in active or key in retired:raise Rejected('REUSED_REFERENCE')
    price,size=_amount(data.get('price')),_amount(data.get('size'))
    active[key]={'trade_id':reference,'exchange':exchange,'tape':tape,'price':data['price'],'size':data['size'],'original_receipt':receipt,'source_timestamp_ns':stamp,'conditions':copy.deepcopy(conditions.get('c')),'lineage_receipts':[receipt]}
   else:
    reference=_reference(data.get('original_id'if kind=='correction'else'trade_id'));key=(*scope,reference)
    if key not in active:raise Rejected('UNKNOWN_REFERENCE')
    original=active[key]
    old_price=_amount(data.get('original_price'if kind=='correction'else'price'));old_size=_amount(data.get('original_size'if kind=='correction'else'size'))
    if old_price!=_amount(original['price'])or old_size!=_amount(original['size']):raise Rejected('ORIGINAL_MISMATCH')
    if kind=='cancel':
     # https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data
     # C is a cancel. E remains unresolved in this restricted profile.
     if CANCEL_ORIGINS.get(cancellation_contract)!=origin or data.get('action')!='C':raise Rejected('UNSUPPORTED_CANCEL_PROFILE')
     del active[key];retired.add(key);cancels+=1
    else:
     replacement=_reference(data.get('corrected_id'));new_key=(*scope,replacement)
     if new_key!=key and(new_key in active or new_key in retired):raise Rejected('REPLACEMENT_COLLISION')
     _amount(data.get('corrected_price'));_amount(data.get('corrected_size'))
     if 'oc'in conditions and conditions['oc']!=original['conditions']:raise Rejected('ORIGINAL_CONDITIONS')
     changed={**original,'trade_id':replacement,'price':data['corrected_price'],'size':data['corrected_size'],'conditions':copy.deepcopy(conditions.get('cc')),'lineage_receipts':original['lineage_receipts']+[receipt]}
     if new_key!=key:del active[key];retired.add(key)
     active[new_key]=changed;corrections+=1
    if include_action_lineage:
     actions.append([receipt,kind,original['original_receipt'],original['lineage_receipts'][-1]])
   processed+=1
  except (Rejected,KeyError,TypeError,AttributeError)as exc:
   error={'code':str(exc)if isinstance(exc,Rejected)else'SCHEMA','receipt_index':receipt if type(receipt)is int and 0<=receipt<2**53 else None};break
 trades=sorted(active.values(),key=lambda r:r['original_receipt'])
 size_sum=gross=None
 if not error and seen:
  size_sum=Fraction()
  if include_valuation:gross=Fraction()
  for trade in trades:
   quantity=_amount(trade['size'])
   size_sum+=quantity
   if gross is not None:gross+=_amount(trade['price'])*quantity
 result={'schema':'gig.bounded.trade_reconciliation.v2','source_session_id':session,'symbol':symbol,'generation':generation,'state':'UNRESOLVED'if error else'CONSISTENT_RETAINED_WINDOW'if seen else'NO_TRADE_INPUT','origin':origin or'UNAVAILABLE','input_records':len(history),'relevant_records':relevant,'accepted_prefix_records':processed,'duplicate_records':duplicates,'applied_corrections':corrections,'applied_cancels':cancels,'active_count':len(trades),'trades':trades,'error':error,'corrected_size_sum':None if size_sum is None else _wire(size_sum),'source_sha256':parents,'complete_tape':False,'order_book_mutations':0,'cancellation_contract':cancellation_contract,'policy':'Exact normalized references in capture order;source time retained,not reordered. No complete initial tape,exchange sequence,aggressor,lot conversion or L3 state inferred. Observed cancellation codes unqualified.'}
 if cancellation_contract==ALPACA_CANCEL_PROFILE:
  result['policy']='Alpaca stock v2 action C on the exact matching retained IEX trade. Action E stays unresolved. Derivation covers one bounded capture generation;original observations and book state are preserved.'
 if include_action_lineage:
  result['action_lineage']=actions
 if include_valuation:
  result['valuation']={'scope':'RECONCILED_RETAINED_TRADES',
                       'gross_price_times_size':None if gross is None else _wire(gross),
                       'volume_weighted_price':_wire(gross/size_sum) if gross is not None and size_sum else None}
 result['canonical_sha256']=hashlib.sha256(json.dumps(result,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 return result
