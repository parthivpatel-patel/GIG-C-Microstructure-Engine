"""Explicit authored full-ITCH product sessions. No feeds or implicit recovery.

An immutable bundle carries the full native/context artifact and a bounded authored
continuation. The owner pins the bundle digest outside it. Unknown schema/code or
binary changes require explicit migration; no fallback to a different dataset.
"""
import base64,dataclasses,hashlib,json,zlib
from fractions import Fraction
from pathlib import Path
import gig_microstructure as gig
from gig_microstructure.itch_recovery import ItchRecovery,ItchAdmission,ItchSourceAdmission,MAX_BYTES,SOURCE_CONTAINERS
from terminal.native_recovery import native_binary_identity
from terminal.verification.artifacts import EvidenceError,read_bytes,decode
from terminal.itch_recovery import publish_new
MAX_BUNDLE=48*1024*1024;MAX_TAIL=2*1024*1024;MAX_RECORDS=256
class ItchProductError(ValueError):pass

def implementation_identity():
    root=Path(__file__).resolve().parent
    data={name:hashlib.sha256(read_bytes(root/name,128*1024)).hexdigest()for name in('itch_product.py','itch_recovery.py','server/engine.py')}
    data['native_binary']=native_binary_identity()
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def encoded(value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    if len(raw)>MAX_BUNDLE:raise ItchProductError('itch_product_byte_budget')
    return raw
def digest(raw):return hashlib.sha256(raw).hexdigest()
def _b64(text,limit):
    if type(text)is not str or len(text)>4*((limit+2)//3):raise ItchProductError('itch_product_field_budget')
    try:raw=base64.b64decode(text,validate=True)
    except (ValueError,UnicodeError):raise ItchProductError('itch_product_base64')from None
    if len(raw)>limit or base64.b64encode(raw).decode()!=text:raise ItchProductError('itch_product_base64')
    return raw
def frames(raw):
    if type(raw)is not bytes or len(raw)>MAX_TAIL:raise ItchProductError('itch_product_tail_budget')
    result=[];at=0
    while at<len(raw):
        if len(raw)-at<2:raise ItchProductError('itch_product_partial_frame')
        size=int.from_bytes(raw[at:at+2],'big');at+=2
        if not size or size>len(raw)-at:raise ItchProductError('itch_product_partial_or_terminal_frame')
        if len(result)>=MAX_RECORDS:raise ItchProductError('itch_product_record_budget')
        result.append(raw[at:at+size]);at+=size
    return tuple(result)
def _packet(records):return b''.join(len(p).to_bytes(2,'big')+p for p in records)
PARTIAL_BINARY_PROFILE='PARTIAL_BINARY_FILE_V1'
PARTIAL_GZIP_PROFILE='PARTIAL_SINGLE_GZIP_V1'
PARTIAL_GZIP_MEMBERS_PROFILE='PARTIAL_GZIP_MEMBERS_V1'
PARTIAL_PROFILES=(PARTIAL_BINARY_PROFILE,PARTIAL_GZIP_PROFILE,PARTIAL_GZIP_MEMBERS_PROFILE)
GZIP_PARTIAL_PROFILES=(PARTIAL_GZIP_PROFILE,PARTIAL_GZIP_MEMBERS_PROFILE)
BOUNDARY_PROFILE='COMPLETE_FRAMES_DECODED_PREFIX_V1'
BOUNDARY_FIELDS={'source_profile','decoded_bytes','decoded_sha256'}
PARTIAL_HISTORY_FIELDS={'source_profile','residual_bytes','residual_sha256','next_frame','next_ordinal'}

def _admit(raw,expected_sha256,*,migration=False):
    if type(raw)is not bytes or not 1<=len(raw)<=MAX_BUNDLE or type(expected_sha256)is not str or digest(raw)!=expected_sha256:raise ItchProductError('itch_product_digest_or_budget')
    v=decode(raw,numeric_policy='exact-integer')
    keys={'schema','version','image','admission','tail','tail_sha256','selected_book','speed','native_binary_sha256','migration_history'}
    version=v.get('version')
    if type(version)is not int or version not in(1,2,3,4):raise ItchProductError('itch_product_schema')
    if version>=2:keys.add('source_history')
    if set(v)!=keys or v['schema']!='gig.itch.product_session':raise ItchProductError('itch_product_schema')
    try:
        if type(v['admission'])is not dict or set(v['admission'])!={f.name for f in dataclasses.fields(ItchAdmission)}:raise ValueError()
        a=ItchAdmission(**v['admission']);a.validate()
    except (ValueError,TypeError):raise ItchProductError('itch_product_admission')from None
    if type(v['selected_book'])is not int or not 0<=v['selected_book']<2 or type(v['speed'])is not int or v['speed']not in(1,2,4,8):raise ItchProductError('itch_product_controls')
    if type(v['native_binary_sha256'])is not str or len(v['native_binary_sha256'])!=64 or any(c not in '0123456789abcdef'for c in v['native_binary_sha256']):raise ItchProductError('itch_product_binary_identity')
    history=v['migration_history']
    if type(history)is not list or len(history)>4:raise ItchProductError('itch_product_migration_budget')
    for row in history:
        if type(row)is not dict or set(row)!={'from_bundle_sha256','from_image_sha256','from_implementation_sha256','from_native_binary_sha256'}or any(type(x)is not str or len(x)!=64 or any(c not in '0123456789abcdef'for c in x)for x in row.values()):raise ItchProductError('itch_product_migration_lineage')
    source_history=v.get('source_history',[])
    if type(source_history)is not list or not (1 if version>=2 else 0)<=len(source_history)<=4:raise ItchProductError('itch_product_source_history_budget')
    previous=0;has_partial=False;has_boundary=False
    for row in source_history:
        hashes={'source_sha256','from_bundle_sha256','from_image_sha256'};numbers={'first_frame','first_ordinal','from_source_records','to_source_records','generation'}
        basic=hashes|numbers|{'container','capture'}
        if type(row)is not dict:raise ItchProductError('itch_product_source_history')
        binary_partial=set(row)==basic|PARTIAL_HISTORY_FIELDS|{'source_offset'}
        gzip_partial=set(row)==basic|PARTIAL_HISTORY_FIELDS|{'decompressed_offset','decompressed_sha256'}
        partial=binary_partial or gzip_partial
        boundary=set(row)==basic|BOUNDARY_FIELDS
        if set(row)!=basic and not (version>=3 and partial or version==4 and boundary):
            raise ItchProductError('itch_product_source_history')
        if any(type(row[k])is not str or len(row[k])!=64 or any(c not in '0123456789abcdef'for c in row[k])for k in hashes)or any(type(row[k])is not int or not 0<=row[k]<=2**64-1 for k in numbers):raise ItchProductError('itch_product_source_history')
        if row['container']not in SOURCE_CONTAINERS or row['capture']!=a.capture or row['generation']!=a.generation or row['first_frame']>2**64-3 or not previous<=row['from_source_records']<=row['to_source_records']:raise ItchProductError('itch_product_source_history_scope')
        if boundary:
            has_boundary=True
            if (row['source_profile']!=BOUNDARY_PROFILE or type(row['decoded_bytes']) is not int
                    or not 0<=row['decoded_bytes']<=MAX_BYTES
                    or type(row['decoded_sha256']) is not str or len(row['decoded_sha256'])!=64
                    or any(c not in '0123456789abcdef' for c in row['decoded_sha256'])
                    or row['container']=='binary_file' and row['source_sha256']!=row['decoded_sha256']):
                raise ItchProductError('itch_product_decoded_source_receipt')
        if partial:
            has_partial=True
            expected_container,expected_profile,offset_key=(
                ('gzip_members',PARTIAL_GZIP_MEMBERS_PROFILE,'decompressed_offset')
                if gzip_partial and row['source_profile']==PARTIAL_GZIP_MEMBERS_PROFILE else
                ('single_gzip',PARTIAL_GZIP_PROFILE,'decompressed_offset') if gzip_partial else
                ('binary_file',PARTIAL_BINARY_PROFILE,'source_offset'))
            if row['container']!=expected_container or row['source_profile']!=expected_profile:
                raise ItchProductError('itch_product_partial_source_profile')
            if any(type(row[key]) is not int or not 0<=row[key]<=2**64-1
                   for key in (offset_key,'residual_bytes','next_frame','next_ordinal')):
                raise ItchProductError('itch_product_partial_source_position')
            offset=row[offset_key]
            hashes=('residual_sha256','decompressed_sha256') if gzip_partial else ('residual_sha256',)
            if (any(type(row[key]) is not str or len(row[key])!=64 or
                    any(c not in '0123456789abcdef' for c in row[key]) for key in hashes)
                    or not 1<=row['residual_bytes']<=65536 or offset+row['residual_bytes']>MAX_BYTES
                    or row['next_frame']!=row['first_frame']+offset
                    or row['next_ordinal']!=row['first_ordinal']+row['to_source_records']):
                raise ItchProductError('itch_product_partial_source_receipt')
        previous=row['to_source_records']
    if version==4 and not has_boundary:raise ItchProductError('itch_product_decoded_source_receipt')
    if version==3 and not has_partial:raise ItchProductError('itch_product_partial_source_profile')
    if not migration and(a.implementation_sha256!=implementation_identity()or v['native_binary_sha256']!=native_binary_identity()):raise ItchProductError('itch_product_explicit_migration_required')
    image=_b64(v['image'],MAX_BYTES);tail=_b64(v['tail'],MAX_TAIL)
    if digest(tail)!=v['tail_sha256']:raise ItchProductError('itch_product_tail_digest')
    return v,a,image,tail

def build_bundle(image,admission,tail=b'',*,selected_book=0,speed=1,history=(),source_history=()):
    if type(image)is not bytes or not 56<=len(image)<=MAX_BYTES or type(tail)is not bytes or len(tail)>MAX_TAIL:raise ItchProductError('itch_product_field_budget')
    if type(admission)is not ItchAdmission:raise ItchProductError('itch_product_admission')
    admission.validate();frames(tail)
    if type(history)not in(list,tuple)or len(history)>4:raise ItchProductError('itch_product_migration_budget')
    value={'schema':'gig.itch.product_session','version':1,'image':base64.b64encode(image).decode(),'admission':dataclasses.asdict(admission),'tail':base64.b64encode(tail).decode(),'tail_sha256':digest(tail),'selected_book':selected_book,'speed':speed,'native_binary_sha256':native_binary_identity(),'migration_history':list(history)}
    if type(source_history)not in(list,tuple)or len(source_history)>4:raise ItchProductError('itch_product_source_history_budget')
    if source_history:
        profiles={row.get('source_profile') for row in source_history if type(row) is dict}
        version=4 if BOUNDARY_PROFILE in profiles else 3 if profiles.intersection(PARTIAL_PROFILES) else 2
        value.update(version=version,source_history=list(source_history))
    raw=encoded(value);ItchProduct.restore(raw,digest(raw));return raw

class ItchProduct:
    @classmethod
    def restore(cls,raw,expected_sha256,*,resource_budget_bytes=128*1024*1024):
        value,a,image,tail=_admit(raw,expected_sha256);records=frames(tail)
        owner=ItchRecovery.restore(image,a,resource_budget_bytes=resource_budget_bytes)
        description=owner.describe()
        status=owner.status()
        minimum=int(status['source_records'])
        history=value.get('source_history',[])
        if history and history[-1]['to_source_records']>minimum:
            raise ItchProductError('itch_product_source_history_cursor')
        if any(row['first_frame']!=int(description['initial_frame'])or row['first_ordinal']!=int(description['initial_ordinal'])for row in history):
            raise ItchProductError('itch_product_source_history_boundary')
        if history and history[-1]['to_source_records']==minimum:
            receipt=history[-1]
            profile=receipt.get('source_profile')
            next_frame=int(status['next_frame'])
            if profile==BOUNDARY_PROFILE and receipt['first_frame']+receipt['decoded_bytes']!=next_frame:
                raise ItchProductError('itch_product_decoded_source_boundary')
            if profile in PARTIAL_PROFILES:
                if (receipt['next_frame'],receipt['next_ordinal'])!=(next_frame,int(status['next_ordinal'])):
                    raise ItchProductError('itch_product_partial_source_boundary')
                if records:
                    first=_packet(records[:1])
                    count=receipt['residual_bytes']
                    if count>=len(first) or digest(first[:count])!=receipt['residual_sha256']:
                        raise ItchProductError('itch_product_partial_source_prefix_changed')
        if value['selected_book']>=len(description['books']):raise ItchProductError('itch_product_book')
        # Verify the entire authored suffix in isolation before selecting it. No
        # committed prefix transitions are applied;owner is not this probe object.
        probe=ItchRecovery.restore(image,a,resource_budget_bytes=resource_budget_bytes)
        for payload in records:
            s=probe.status();step=probe.process(payload,frame_offset=int(s['next_frame']),ordinal=int(s['next_ordinal']))
            if not step['committed']:raise ItchProductError('itch_product_tail_rejected')
        obj=cls.__new__(cls);obj.owner=owner;obj.description=description;obj.selected_book=value['selected_book'];obj.speed=value['speed'];obj.records=records;obj.offset=0;obj.playing=False;obj.base_image=image;obj.base_admission=a;obj.history=value['migration_history'];obj.minimum=minimum
        # Exact source quanta are validated by the native reconstruction binding.
        # Present source Price(4)/shares;retain the underlying native rules/metrics.
        if int(description['source_price_quantum'])<=0 or int(description['source_lot_size'])<=0:raise ItchProductError('itch_product_source_units')
        obj.source_history=history
        obj.owner.book(obj.selected_book,obj.depth);return obj
    @property
    def depth(self):return min(10,int(self.description['books'][self.selected_book]['limits']['max_snapshot_depth']))
    @property
    def position(self):return self.minimum+self.offset
    @property
    def total(self):return self.minimum+len(self.records)
    def seek(self,position,*,resource_budget_bytes=128*1024*1024):
        if type(position)is not int or not self.minimum<=position<=self.total:raise ItchProductError('itch_product_seek_boundary')
        # Explicit historical seek from the selected checkpoint,not restart replay
        # of the checkpoint's committed source/native events.
        candidate=ItchRecovery.restore(self.base_image,self.base_admission,resource_budget_bytes=resource_budget_bytes)
        count=position-self.minimum
        for payload in self.records[:count]:
            s=candidate.status();step=candidate.process(payload,frame_offset=int(s['next_frame']),ordinal=int(s['next_ordinal']))
            if not step['committed']:raise ItchProductError('itch_product_source_rejected')
        candidate.book(self.selected_book,self.depth)
        self.owner,self.offset,self.playing=candidate,count,False
    def step(self,*,resource_budget_bytes=128*1024*1024):
        if self.offset==len(self.records):self.playing=False;return False
        # A step resumes the current hot boundary,not the original selected
        # checkpoint. Already committed suffix records must never be reapplied.
        image=self.owner.checkpoint();admission=dataclasses.replace(self.owner.admission,artifact_sha256=digest(image))
        candidate=ItchRecovery.restore(image,admission,resource_budget_bytes=resource_budget_bytes)
        status=candidate.status();result=candidate.process(self.records[self.offset],frame_offset=int(status['next_frame']),ordinal=int(status['next_ordinal']))
        if not result['committed']:raise ItchProductError('itch_product_source_rejected')
        candidate.book(self.selected_book,self.depth);next_offset=self.offset+1
        self.owner,self.offset=candidate,next_offset
        if self.offset==len(self.records):self.playing=False
        return True
    def capture(self):
        raw=self.owner.checkpoint();a=dataclasses.replace(self.owner.admission,artifact_sha256=digest(raw))
        return build_bundle(raw,a,_packet(self.records[self.offset:]),selected_book=self.selected_book,speed=self.speed,history=self.history,source_history=self.source_history)
    def control(self,action,value=None):
        if action=='book':
            if type(value)is not int or not 0<=value<len(self.description['books']):raise ItchProductError('itch_product_book')
            self.owner.book(value,min(10,int(self.description['books'][value]['limits']['max_snapshot_depth'])));self.selected_book=value
        elif action=='seek':self.seek(value)
        elif action=='restart':self.seek(self.minimum)
        elif action=='step':self.playing=False;self.step()
        elif action=='play':self.playing=self.position<self.total
        elif action=='pause':self.playing=False
        elif action=='speed':
            if type(value)is not int or value not in(1,2,4,8):raise ItchProductError('itch_product_speed')
            self.speed=value
        else:raise ItchProductError('itch_product_control_restricted')
    def _view_status(self):return self.owner.status()
    def view(self,session):
        data=self.owner.book(self.selected_book,self.depth);s=self._view_status();b=self.description['books'][self.selected_book];r=b['rules'];book=data['snapshot']['data']['book'];native=data['metrics']['data']['result']['metrics']
        metrics={k:native[v]['value']for k,v in {'spread':'spread','midprice':'midpoint','microprice':'microprice','imbalance':'depth_imbalance','top_imbalance':'top_imbalance','bid_depth':'bid_depth','ask_depth':'ask_depth'}.items()}
        quantum=int(self.description['source_price_quantum']);lot=int(self.description['source_lot_size'])
        book={**book,**{side:[{**row,'price_ticks':str(int(row['price_ticks'])*quantum),'quantity':str(int(row['quantity'])*lot)}for row in book[side]]for side in('bids','asks')}}
        for name,factor in [('spread',quantum),('midprice',quantum),('microprice',quantum),('bid_depth',lot),('ask_depth',lot)]:
            if metrics[name]is not None:
                f=metrics[name];value=Fraction(int(f['numerator'])*factor,int(f['denominator']));metrics[name]={'numerator':str(value.numerator),'denominator':str(value.denominator)}
        result={'schema_version':'1','mode':'HISTORICAL_REPLAY','origin':'HISTORICAL_SYNTHETIC','instrument':b['stock'].rstrip(),'provider':'authored-itch','venue':'AUTHORED','feed_type':'L3_AUTHORED','price_scale':'10000','quantity_scale':'1','book':{'bids':book['bids'],'asks':book['asks']},'revision':book['revision'],'metrics':metrics,'position':self.position,'event_count':self.total,'replay_min_position':self.minimum,'playing':session.playing,'speed':session.speed,'source_timestamp_ns':None,'replay_time_ns':None,'received_at_ns':None,'feed':{'state':'REPLAYING'if session.playing else'PAUSED','reason':'Restored full authored ITCH context;complete-record continuation only. Not observed exchange data.','real_time':False,'stale':False,'sequence_complete':True,'capture_complete':False},'provenance':{'category':'HISTORICAL_SYNTHETIC','dataset':'itch-checkpoint-v1','source':self.description['source'],'source_session':self.description['session'],'capture':s['capture'],'generation':s['generation'],'fixture_sha256':self.description['fixture_sha256'],'generator_seed':self.description['generator_seed'],'complete_initialization':True,'initialization_scope':'authored complete seed'if self.description['seeded']else'authored empty boundary','unit_projection':'ITCH Price(4)/shares;exact native-unit conversion','native_tick_size':r['tick_size'],'native_lot_size':r['lot_size'],'clock':'ITCH intraday fields;no UTC date inferred','recording_enabled':False,'permission':'independently-authored','source_recovery_history':self.source_history},'capabilities':{'native_replay':True,'simulation':False,'live':False,'observed_itch':False,'recording':False,'itch_book_selection':self.description['books'],'selected_itch_book':self.selected_book,'itch_checkpoint_available':True},'engine':{'native':True,**gig.native_build_info()},'diagnostics':{'connected_clients':session.clients,'queue_capacity':1,'queue_occupancy':0,'stream_timeouts':session.stream_timeouts,'rejected_requests':session.rejected,'native_status':s},'notifications':list(session.notifications),'simulation':None}
        from terminal.server.concentration import calculate
        result['provenance']['source_recovery_history']=[{k:str(v)if type(v)is int else v for k,v in row.items()}for row in self.source_history]
        result['provenance']['source_recovery_history_encoding']='DECIMAL_STRINGS_V1'
        try:
            executions=self.owner.recent_executions(self.selected_book)
        except ValueError:
            executions=None
        if executions is not None:
            result['flow']={'schema':'gig.itch.execution_receipts.v1','origin':'HISTORICAL_SYNTHETIC',
                            'capture':s['capture'],'generation':s['generation'],'complete_tape':False,
                            **executions}
        result['research_metrics']={'concentration':calculate(result)};return result

def migrate(raw,expected_sha256):
    value,a,image,tail=_admit(raw,expected_sha256,migration=True)
    if len(value['migration_history'])>=4:raise ItchProductError('itch_product_migration_budget')
    if a.implementation_sha256==implementation_identity()and value['native_binary_sha256']==native_binary_identity():raise ItchProductError('itch_product_no_migration_needed')
    new,new_a=ItchRecovery.migrate(image,a,implementation_identity())
    history=value['migration_history']+[{'from_bundle_sha256':expected_sha256,'from_image_sha256':a.artifact_sha256,'from_implementation_sha256':a.implementation_sha256,'from_native_binary_sha256':value['native_binary_sha256']}]
    return build_bundle(new,new_a,tail,selected_book=value['selected_book'],speed=value['speed'],history=history,source_history=value.get('source_history',()))

def _decompressed_prefix_digest(source,length,*,members=False):
    # Compare the previous decompressed prefix using capped output. Native
    # admission still verifies the complete new source and its gzip trailer.
    decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
    sha=hashlib.sha256()
    offset=0
    pending=b''
    member_count=1
    try:
        while length:
            if not pending and offset<len(source):
                pending=source[offset:offset+65536]
                offset+=len(pending)
            output=decoder.decompress(pending,min(length,65536))
            pending=decoder.unconsumed_tail
            if output:
                sha.update(output)
                length-=len(output)
            if decoder.eof and length:
                pending=decoder.unused_data
                if not members or member_count>=16 or not pending and offset==len(source):return None
                member_count+=1
                decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
            elif not output and not pending and offset==len(source):
                return None
    except zlib.error:
        return None
    return sha.hexdigest()


def _admit_source_successor(product,source,source_admission):
    if product.position!=product.total:raise ItchProductError('itch_product_pending_continuation')
    if type(source) is not bytes or len(source)>MAX_BYTES or type(source_admission) is not ItchSourceAdmission:
        raise ItchProductError('itch_product_source_admission')
    source_admission.validate()
    if digest(source)!=source_admission.source_sha256:
        raise ItchProductError('itch_product_source_digest')
    if not product.source_history:
        return
    prior=product.source_history[-1]
    profile=prior.get('source_profile')
    if profile==BOUNDARY_PROFILE:
        length,expected=prior['decoded_bytes'],prior['decoded_sha256']
    elif profile in GZIP_PARTIAL_PROFILES:
        length=prior['decompressed_offset']+prior['residual_bytes']
        expected=prior['decompressed_sha256']
    elif profile==PARTIAL_BINARY_PROFILE:
        length=prior['source_offset']+prior['residual_bytes']
        expected=prior['source_sha256']
    else:
        return
    if source_admission.container!='binary_file':
        actual=_decompressed_prefix_digest(source,length,members=source_admission.container=='gzip_members')
    else:
        actual=digest(memoryview(source)[:length]) if len(source)>=length else None
    if actual!=expected:
        reason='itch_product_decoded_source_prefix_changed' if profile==BOUNDARY_PROFILE else 'itch_product_partial_source_prefix_changed'
        raise ItchProductError(reason)


def _product_source_capsule(raw,expected_sha256,source,source_admission,*,partial):
    product=ItchProduct.restore(raw,expected_sha256)
    _admit_source_successor(product,source,source_admission)
    image=product.owner.checkpoint()
    admission=dataclasses.replace(product.owner.admission,artifact_sha256=digest(image))
    seal=ItchRecovery.create_partial_source_capsule if partial else ItchRecovery.create_completion_capsule
    return seal(image,admission,source,source_admission)


def complete_product_source(raw,expected_sha256,source,source_admission):
    return _product_source_capsule(raw,expected_sha256,source,source_admission,partial=False)


def persist_product_partial_source(raw,expected_sha256,source,source_admission):
    return _product_source_capsule(raw,expected_sha256,source,source_admission,partial=True)


def _resume_product_source(raw,expected_sha256,source,source_admission,*,partial=False):
    product=ItchProduct.restore(raw,expected_sha256)
    _admit_source_successor(product,source,source_admission)
    profile=PARTIAL_PROFILES[SOURCE_CONTAINERS.index(source_admission.container)]
    image=product.owner.checkpoint();a=dataclasses.replace(product.owner.admission,artifact_sha256=digest(image))
    if partial:
        resume=ItchRecovery.resume_partial_gzip_source if profile in GZIP_PARTIAL_PROFILES else ItchRecovery.resume_partial_binary_source
        candidate,tail=resume(image,a,source,source_admission)
    else:
        candidate,boundary=ItchRecovery.resume_bound_source(image,a,source,source_admission)
        tail=None
    advanced=candidate.checkpoint()
    admission_fields=dataclasses.asdict(source_admission)
    if advanced==image and product.source_history:
        prior=product.source_history[-1]
        same_profile=prior.get('source_profile')==(profile if partial else BOUNDARY_PROFILE)
        if same_profile and all(prior[key]==value for key,value in admission_fields.items()):
            return raw,tail
    if len(product.source_history)>=4:raise ItchProductError('itch_product_source_history_budget')
    record={**admission_fields,'from_bundle_sha256':expected_sha256,'from_image_sha256':a.artifact_sha256,
            'from_source_records':product.position,'to_source_records':int(candidate.status()['source_records'])}
    if tail is not None:
        receipt=dataclasses.asdict(tail)
        record.update(receipt,source_profile=profile)
    else:
        record.update(dataclasses.asdict(boundary),source_profile=BOUNDARY_PROFILE)
    bundle=build_bundle(advanced,candidate.admission,selected_book=product.selected_book,
                        speed=product.speed,history=product.history,source_history=product.source_history+[record])
    return bundle,tail

def continue_source(raw,expected_sha256,source,source_admission):
    bundle,_=_resume_product_source(raw,expected_sha256,source,source_admission)
    return bundle

def continue_partial_source(raw,expected_sha256,source,source_admission):
    return _resume_product_source(raw,expected_sha256,source,source_admission,partial=True)


def save_new(path,raw,expected_sha256,**hooks):
    ItchProduct.restore(raw,expected_sha256);publish_new(path,raw,**hooks);return expected_sha256
def read_private(path,*,limit=MAX_BUNDLE):
    try:return read_bytes(path,limit,private=True)
    except EvidenceError as exc:
        if exc.code in ('artifact_private_file_required','artifact_private_directory_required','artifact_not_regular'):
            raise ItchProductError('itch_product_private_file') from None
        raise

def load(path,expected_sha256):return ItchProduct.restore(read_private(path),expected_sha256)
def select_product_session(environment):
    from terminal.server.engine import NativeSession
    kind=environment.get('GIG_TERMINAL_SESSION','authored')
    if kind not in('authored','itch','itch-completed','itch-partial'):raise ItchProductError('itch_product_session_kind')
    live_keys=('GIG_ITCH_SESSION_PATH','GIG_ITCH_SESSION_SHA256')
    completed_keys=('GIG_ITCH_COMPLETION_CAPSULE_PATH','GIG_ITCH_COMPLETION_ADMISSION_PATH','GIG_ITCH_COMPLETION_ADMISSION_SHA256')
    partial_keys=('GIG_ITCH_PARTIAL_CAPSULE_PATH','GIG_ITCH_PARTIAL_ADMISSION_PATH',
                  'GIG_ITCH_PARTIAL_ADMISSION_SHA256','GIG_ITCH_PARTIAL_CAPSULE_SHA256')
    if kind!='itch-partial' and any(environment.get(k)for k in partial_keys):raise ItchProductError('itch_product_explicit_selection_required')
    if kind!='itch-completed' and any(environment.get(k)for k in completed_keys):raise ItchProductError('itch_product_explicit_selection_required')
    if kind!='itch' and any(environment.get(k)for k in live_keys):raise ItchProductError('itch_product_explicit_selection_required')
    if kind=='authored':
        return NativeSession()
    if kind=='itch-completed':
        from terminal.itch_completed_product import load_completed
        candidate=load_completed(*(environment.get(k)for k in completed_keys))
        session=NativeSession.__new__(NativeSession);session._initialize();session._itch_completion=candidate
        session.select_itch_completion()
        return session
    if kind=='itch-partial':
        from terminal.itch_completed_product import load_partial_product
        if any(not environment.get(k)for k in partial_keys):raise ItchProductError('itch_partial_source_pinned_configuration_required')
        candidate=load_partial_product(*(environment.get(k)for k in partial_keys))
        session=NativeSession.__new__(NativeSession);session._initialize();session._itch_partial=candidate
        session.select_itch_partial()
        return session
    path=environment.get('GIG_ITCH_SESSION_PATH');expected=environment.get('GIG_ITCH_SESSION_SHA256')
    if type(path)is not str or not path or type(expected)is not str or len(expected)!=64:raise ItchProductError('itch_product_pinned_configuration_required')
    return NativeSession.restore_checkpoint(read_private(path),expected,implementation_identity())
