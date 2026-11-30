"""Native replay of an independently authored paired LOBSTER-format example."""
from copy import deepcopy
import hashlib
import json

import gig_microstructure as gig

DATASET='lobster-authored-reference-v1'
MESSAGES=(
    '1.000000001,1,21,7,10000,1',
    '1.000000001,1,22,4,10000,1',
    '1.500000000,2,21,3,10000,1',
    '2.000000000,4,22,4,10000,1',
)
REFERENCES=tuple(
    f'10010,10,10000,{quantity},10020,20,9990,15,10030,30,9980,20,10040,40,9970,25,10050,50,9960,30'
    for quantity in (17,21,18,14)
)


class AuthoredLobsterPlayback:
    def __init__(self):
        pairs=gig.lobster_reference_pairs(MESSAGES,REFERENCES)
        native=gig.AggregateDepth(max_levels=5)
        self.frames=[(native.state(),None)]
        for index,pair in enumerate(pairs,1):
            native.snapshot(pair['bids'],pair['asks'])
            event={'source_row':index,**{key:value for key,value in pair.items()if key not in ('bids','asks')}}
            self.frames.append((native.state(),event))
        self.cache_bytes=len(json.dumps(self.frames,separators=(',',':')).encode())
        self.manifest={'origin':'HISTORICAL_SYNTHETIC'}
        self.hashes={name:hashlib.sha256(('\n'.join(rows)+'\n').encode()).hexdigest()
                     for name,rows in (('messages_sha256',MESSAGES),('reference_sha256',REFERENCES))}
        self.identity=hashlib.sha256(''.join(self.hashes.values()).encode()).hexdigest()

    @property
    def event_count(self):
        return len(self.frames)-1

    def view(self,position,playing,speed):
        native,event=deepcopy(self.frames[position])
        stamp=event['source_timestamp_ns'] if event else None
        return {'mode':'HISTORICAL_REPLAY','origin':'HISTORICAL_SYNTHETIC','instrument':'SYNTH',
                'provider':'authored-lobster','venue':'AUTHORED','feed_type':'L2_AGGREGATE',
                'price_scale':'10000','quantity_scale':'1','position':position,'event_count':self.event_count,
                'playing':playing,'speed':speed,'source_timestamp_ns':stamp,'received_at_ns':None,
                'replay_time_ns':str(int(stamp)-int(self.frames[1][1]['source_timestamp_ns'])) if stamp else '0',
                'book':{side:native[side] for side in ('bids','asks')},'revision':native['revision'],
                'metrics':{output:native['metrics'][field] for output,field in
                           (('spread','spread'),('midprice','midpoint'),('microprice','microprice'),
                            ('imbalance','depth_imbalance'),('bid_depth','bid_depth'),('ask_depth','ask_depth'))},
                'last_event':event,'feed':{'state':'REPLAYING' if playing else 'PAUSED','real_time':False,
                    'reason':'Paired authored aggregate reference rows','stale':False,'capture_complete':True,
                    'sequence_complete':False,'market_session_complete':False},
                'provenance':{'category':'HISTORICAL_SYNTHETIC','dataset':DATASET,'fixture_sha256':self.identity,
                    'clock':'AUTHORED_INTRADAY_NANOSECONDS_NO_UTC_DATE','complete_initialization':False,
                    'initialization_scope':'Aggregate reference rows only','recording_enabled':False,
                    'permission':'independently-authored',**self.hashes}}
