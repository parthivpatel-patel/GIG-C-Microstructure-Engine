"""Read-only Historical Replay view of an explicitly pinned completed ITCH source."""
import dataclasses
import os
from pathlib import Path
from gig_microstructure.itch_recovery import ItchAdmission,ItchCompletionAdmission,ItchPartialCapsuleAdmission,ItchRecovery,ItchSourceAdmission
from terminal.itch_product import ItchProduct,ItchProductError,digest,read_private,encoded
from terminal.itch_recovery import publish_new
from terminal.verification.artifacts import decode

DATASET='itch-completed-v1'
PARTIAL_DATASET='itch-partial-v1'


class ItchCompletedProduct(ItchProduct):
    def __init__(self,owner,admission):
        self.owner=owner
        self.complete_admission=admission
        self.description=owner.describe()
        self.minimum=int(owner.status()['source_records'])
        self.records=()
        self.offset=0
        self.selected_book=0
        self.speed=1
        self.playing=False
        self.source_history=[]
        owner.book(self.selected_book,self.depth)

    def _view_status(self):
        checkpoint=self.complete_admission.checkpoint
        return {**self.owner.status(),'capture':checkpoint.capture,'generation':str(checkpoint.generation)}

    def seek(self,position,**_):
        if type(position)is not int or position!=self.minimum:
            raise ItchProductError('itch_completed_source_position_fixed')

    def step(self,**_):
        self.playing=False
        return False

    def capture(self):
        raise ItchProductError('itch_completed_source_checkpoint_unsupported')

    def control(self,action,value=None):
        if action in ('book','seek','restart','pause','step'):
            super().control(action,value)
        else:
            raise ItchProductError('itch_completed_source_read_only')

    def view(self,session):
        result=super().view(session)
        a=self.complete_admission
        result['feed'].update(state='COMPLETE',reason='End of the supplied authored ITCH container.',capture_complete=True)
        result['provenance'].update(dataset=DATASET,session_segment=a.capsule_sha256,
            completed_source={'capsule_sha256':a.capsule_sha256,'source_sha256':a.source.source_sha256,
                'checkpoint_sha256':a.checkpoint.artifact_sha256,'container':a.source.container,
                'source_records':str(self.minimum),'exchange_completeness':False})
        result['capabilities'].update(itch_checkpoint_available=False,itch_completion_available=True,itch_source_finished=True)
        return result


class ItchPartialProduct(ItchCompletedProduct):
    def __init__(self,owner,admission,tail):
        super().__init__(owner,admission)
        self.tail=tail

    def seek(self,position,**_):
        if type(position)is not int or position!=self.minimum:
            raise ItchProductError('itch_partial_source_position_fixed')

    def control(self,action,value=None):
        if action not in ('book','seek','restart','pause','step'):
            raise ItchProductError('itch_partial_source_requires_original_capsule')
        super().control(action,value)

    def view(self,session):
        result=ItchProduct.view(self,session)
        admission=self.complete_admission
        tail=dataclasses.asdict(self.tail)
        result['feed'].update(state='AWAITING_SOURCE_BYTES',
            reason='Whole authored ITCH frames restored. Continuation requires matching original bytes.',
            capture_complete=False)
        result['provenance'].update(dataset=PARTIAL_DATASET,session_segment=admission.capsule_sha256,
            partial_source={
                'capsule_sha256':admission.capsule_sha256,'checkpoint_sha256':admission.checkpoint.artifact_sha256,
                'container':admission.source.container,'source_records':str(self.minimum),
                'first_frame':str(admission.source.first_frame),'first_ordinal':str(admission.source.first_ordinal),
                **{key:str(value) if type(value)is int else value for key,value in tail.items()},
            })
        result['capabilities'].update(itch_checkpoint_available=False,itch_partial_available=True,itch_source_partial=True)
        return result

    def capture(self):
        raise ItchProductError('itch_partial_source_requires_original_capsule')


def _read_admission(admission_path,expected_admission_sha256,admission_type):
    if not all(type(v)is str and v for v in (admission_path,expected_admission_sha256)):
        raise ItchProductError('itch_completed_source_pinned_configuration_required')
    raw=read_private(admission_path,limit=8192)
    if digest(raw)!=expected_admission_sha256:
        raise ItchProductError('itch_completed_source_admission_digest')
    packet=decode(raw,numeric_policy='exact-integer')
    if type(packet)is not dict or set(packet)!={'capsule_sha256','checkpoint','source'}:
        raise ItchProductError('itch_completed_source_admission')
    def typed(cls,fields):
        if type(fields)is not dict or set(fields)!={field.name for field in dataclasses.fields(cls)}:
            raise ItchProductError('itch_completed_source_admission')
        return cls(**fields)
    admission=admission_type(packet['capsule_sha256'],typed(ItchAdmission,packet['checkpoint']),
                             typed(ItchSourceAdmission,packet['source']))
    admission.validate()
    return admission


def load_completed(capsule_path,admission_path,expected_admission_sha256):
    if type(capsule_path)is not str or not capsule_path:
        raise ItchProductError('itch_completed_source_pinned_configuration_required')
    admission=_read_admission(admission_path,expected_admission_sha256,ItchCompletionAdmission)
    owner=ItchRecovery.restore_completion_capsule_file(capsule_path,admission)
    return ItchCompletedProduct(owner,admission)


def load_partial(capsule_path,admission_path,expected_admission_sha256,expected_capsule_sha256):
    admission=_read_admission(admission_path,expected_admission_sha256,ItchPartialCapsuleAdmission)
    if admission.capsule_sha256!=expected_capsule_sha256:raise ItchProductError('itch_partial_source_capsule_digest')
    return ItchRecovery.restore_partial_source_capsule_file(capsule_path,admission)


def load_partial_product(capsule_path,admission_path,expected_admission_sha256,expected_capsule_sha256):
    admission=_read_admission(admission_path,expected_admission_sha256,ItchPartialCapsuleAdmission)
    if admission.capsule_sha256!=expected_capsule_sha256:raise ItchProductError('itch_partial_source_capsule_digest')
    owner,tail=ItchRecovery.restore_partial_source_capsule_file(capsule_path,admission)
    return ItchPartialProduct(owner,admission,tail)


def _publish_capsule(capsule_path,capsule,admission,*,admission_path,partial):
    payload=dataclasses.asdict(admission)
    raw=encoded(payload)
    receipt={'capsule_sha256':admission.capsule_sha256,'admission_sha256':digest(raw),'admission':payload}
    target=Path(capsule_path).absolute()
    sidecar=Path(admission_path).absolute() if admission_path is not None else None
    if sidecar is not None and (sidecar==target or sidecar.exists() or sidecar.is_symlink()):
        raise ItchProductError('itch_completed_source_admission_output_exists')
    persist=ItchRecovery.persist_partial_source_capsule_file if partial else ItchRecovery.persist_completion_capsule_file
    capsule_file=persist(os.fspath(target),capsule,admission)
    receipt['capsule_file']=dataclasses.asdict(capsule_file)
    receipt['admission_published']=False
    if sidecar is not None:
        try:publish_new(sidecar,raw)
        except (ValueError,OSError,RuntimeError):
            receipt['status']='CAPSULE_PUBLISHED_ADMISSION_OUTPUT_UNAVAILABLE'
            return receipt
        receipt['admission_published']=True
    receipt['status']='PARTIAL_SOURCE_PUBLISHED' if partial else 'COMPLETED_SOURCE_PUBLISHED'
    return receipt


def publish_completed(capsule_path,capsule,admission,*,admission_path=None):
    return _publish_capsule(capsule_path,capsule,admission,admission_path=admission_path,partial=False)


def publish_partial(capsule_path,capsule,admission,*,admission_path=None):
    return _publish_capsule(capsule_path,capsule,admission,admission_path=admission_path,partial=True)
