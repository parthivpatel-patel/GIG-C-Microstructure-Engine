"""One bounded background writer; rejected/overflowed capture is never published as complete."""
import asyncio
from copy import deepcopy
from threading import Lock
from .l2_recording import L2Writer,MAX_RECORDS

class Capture:
    def __init__(self,writer,*,publication_scope=None):
        self.writer=writer;self.queue=asyncio.Queue(maxsize=4)
        self._publication_scope=publication_scope
        self._publication_lock=Lock()
        self._publication_started=False
        self._stop_task=None
        self.state='RECORDING';self.reason=None;self.accepted=self.written=0
        self.saw_snapshot=False;self.manifest=None;self.abort_requested=False
        self.task=asyncio.create_task(self._write(),name='gig-one-bounded-recorder')
    @classmethod
    async def create(cls,*args,**kwargs):
        writer_type=kwargs.pop('writer_type',L2Writer)
        publication_scope=kwargs.pop('publication_scope',None)
        if publication_scope is not None and not callable(publication_scope):raise ValueError('recording_publication_scope')
        if writer_type is not L2Writer:
            from .kraken_joint_recording import JointL2Writer
            if writer_type is not JointL2Writer:raise ValueError('recording_writer_profile')
        opening=asyncio.create_task(asyncio.to_thread(writer_type,*args,**kwargs))
        try:writer=await asyncio.shield(opening)
        except asyncio.CancelledError:
            # The filesystem worker can finish opening after the request ends.
            def close_unclaimed(task):
                if not task.cancelled() and task.exception() is None:
                    asyncio.get_running_loop().create_task(asyncio.to_thread(task.result().abort))
            opening.add_done_callback(close_unclaimed)
            raise
        return cls(writer,publication_scope=publication_scope)
    def _abort_before_publication(self,reason):
        with self._publication_lock:
            if self._publication_started:return
            self.abort_requested=True
            self.state,self.reason='ERROR',reason
    def _admit_publication(self):
        with self._publication_lock:
            if self.abort_requested:raise ValueError('recording_publication_cancelled')
            if self._publication_scope is not None:self._publication_scope()
            self._publication_started=True
    def offer(self,raw,now,unix,receipt):
        if self.state=='ERROR':raise ValueError('recording_failed')
        if self.state!='RECORDING':return
        if self.writer.clock()>self.writer.created+self.writer.retention:
            self._abort_before_publication('recording_retention_expired')
            raise ValueError('recording_retention_expired')
        try:value=(raw,now,unix,deepcopy(receipt))
        except MemoryError:
            self._abort_before_publication('recording_allocation_failure')
            raise
        try:self.queue.put_nowait(value)
        except asyncio.QueueFull:
            self._abort_before_publication('recording_queue_overflow')
            raise ValueError('recording_queue_overflow') from None
        self.accepted+=1;self.saw_snapshot|=receipt.get('kind')=='snapshot'
        if self.accepted==MAX_RECORDS:self.state='FINALIZING'
    async def _write(self):
        try:
            while True:
                item=await self.queue.get()
                if self.abort_requested:break
                if item is None:
                    if not self.saw_snapshot:raise ValueError('recording_snapshot_missing')
                    self.manifest=await asyncio.to_thread(self.writer.finish,'operator_stopped',before_publish=self._admit_publication)
                    self.state='COMPLETE';return
                raw,now,unix,receipt=item
                await asyncio.to_thread(self.writer.append,raw,now,receive_unix_ns=unix,normalized=receipt)
                self.written+=1
                if self.written==MAX_RECORDS:
                    if not self.saw_snapshot:raise ValueError('recording_snapshot_missing')
                    self.manifest=await asyncio.to_thread(self.writer.finish,'record_budget',before_publish=self._admit_publication)
                    self.state='COMPLETE';return
        except Exception as error:
            self.state='ERROR';self.reason=self.reason or getattr(error,'code',None) or 'recording_write_or_finalize_failed'
        finally:
            if self.state!='COMPLETE':await asyncio.to_thread(self.writer.abort)
            while not self.queue.empty():self.queue.get_nowait()
    async def stop(self):
        if self._stop_task is None:self._stop_task=asyncio.create_task(self._stop())
        return await asyncio.shield(self._stop_task)
    async def _stop(self):
        if not self.task.done():
            if self.state=='RECORDING':self.state='FINALIZING'
            # Race-safe wait: a failed worker must not leave a full queue put hanging.
            put=asyncio.create_task(self.queue.put(None))
            done,_=await asyncio.wait((put,self.task),return_when=asyncio.FIRST_COMPLETED)
            if self.task in done and not put.done():put.cancel()
            try:await put
            except asyncio.CancelledError:pass
        await self.task
        while not self.queue.empty():self.queue.get_nowait()
        return self.status()
    async def abort(self,reason='source_interrupted'):
        if self.task.done() and self.state=='COMPLETE':return self.status()
        self._abort_before_publication(reason)
        return await self.stop()
    def status(self):
        return {'state':self.state,'reason':self.reason,'identity':self.writer.identity,
                'accepted':self.accepted,'written':self.written,'queue_capacity':4,
                'queue_occupancy':self.queue.qsize(),'maximum_records':MAX_RECORDS,
                'market_session_complete':False,'sha256':self.manifest['sha256'] if self.manifest else None}
