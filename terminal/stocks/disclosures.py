"""Bounded offline 13F information-table parser. No holder feed or position inference."""
import hashlib,re,xml.etree.ElementTree as ET
from .sec import acceptance_ns,date,text
from .xbrl_instance import canonical,digest,parse_xml,tag

INFORMATION_TABLE_NAMESPACE='http://www.sec.gov/edgar/document/thirteenf/informationtable'
MANIFEST_SCHEMA='gig.sec.form13f_information_table_manifest.v1'
EXPORT_SCHEMA='gig.sec.form13f_information_table.v1'
MAX_SOURCE_BYTES=1024*1024
MAX_EXPORT_BYTES=256*1024

def holdings(raw,*,report_date,filing_date,accession,value_unit,amendment=False):
    date(report_date);date(filing_date)
    if filing_date<report_date or not re.fullmatch(r'\d{10}-\d{2}-\d{6}',accession):raise ValueError('holdings_provenance')
    if value_unit not in ('USD','USD_THOUSANDS') or type(amendment) is not bool:raise ValueError('holdings_unit_or_amendment')
    if type(raw) is not bytes or len(raw)>1024*1024 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('holdings_xml_budget_or_dtd')
    # Prevent encoding tricks that would bypass the DTD/entity byte guard.
    try:source=raw.decode('utf-8')
    except UnicodeError:raise ValueError('holdings_utf8_required') from None
    if '\x00' in source:raise ValueError('holdings_utf8_required')
    try:root=ET.fromstring(source)
    except ET.ParseError:raise ValueError('holdings_xml') from None
    name=lambda e:e.tag.rsplit('}',1)[-1]
    if name(root)!='informationTable' or len(list(root.iter()))>5000:raise ValueError('holdings_structure')
    rows=[]
    for node in root:
        if name(node)!='infoTable' or len(rows)>=256:raise ValueError('holdings_record_budget')
        fields={}
        for child in node:
            key=name(child)
            if key in fields:raise ValueError('holdings_duplicate_field')
            fields[key]=child
        def leaf(key):
            e=fields.get(key)
            if e is None or len(e):raise ValueError('holdings_field')
            return text(e.text or '',256)
        issuer=leaf('nameOfIssuer');cusip=leaf('cusip');value=leaf('value')
        if not re.fullmatch(r'[0-9A-Z]{9}',cusip) or not re.fullmatch(r'\d{1,18}',value):raise ValueError('holdings_numeric_or_identity')
        shares=fields.get('shrsOrPrnAmt')
        if shares is None:raise ValueError('holdings_shares')
        values={}
        for child in shares:
            key=name(child)
            if key in values:raise ValueError('holdings_duplicate_field')
            values[key]=text(child.text or '',64)
        amount=values.get('sshPrnamt','');unit=values.get('sshPrnamtType')
        if not re.fullmatch(r'\d{1,18}',amount) or unit not in ('SH','PRN'):raise ValueError('holdings_shares')
        put_call=leaf('putCall') if 'putCall' in fields else None
        if put_call not in (None,'Put','Call'):raise ValueError('holdings_put_call')
        rows.append({'issuer':issuer,'cusip':cusip,'reported_value':value,'value_unit':value_unit,'value_usd':str(int(value)*(1000 if value_unit=='USD_THOUSANDS' else 1)),'amount':amount,'amount_unit':unit,'put_call':put_call})
    return {'classification':'OFFLINE_DISCLOSURE_INPUT_NOT_LIVE_POSITIONS','report_date':report_date,'filed':filing_date,'accession':accession,'amendment':amendment,'holdings':rows,'limitations':['Unit is explicitly supplied from the applicable historical filing profile,never inferred','Not a complete company holder registry,beneficial-ownership total or real-time position','Amendments are retained separately,not blindly added or netted','No observed SEC information table fetched in this execution']}


def _information_table(raw,value_unit):
    namespace=INFORMATION_TABLE_NAMESPACE
    root=parse_xml(raw)
    if (root.name!=tag(namespace,'informationTable') or root.text().strip() or
        set(root.attrs)-{tag('http://www.w3.org/2001/XMLSchema-instance','schemaLocation')} or
        not 1<=len(root.children)<=256):
        raise ValueError('form13f_information_table_profile')

    def group(node,required,optional=()):
        if node.attrs or node.text().strip():raise ValueError('form13f_information_table_profile')
        fields={}
        for child in node.children:
            key=child.name.removeprefix('{'+namespace+'}')
            if child.name!=tag(namespace,key) or key in fields or key not in (*required,*optional):
                raise ValueError('form13f_information_table_fields')
            fields[key]=child
        if not set(required)<=fields.keys():raise ValueError('form13f_information_table_fields')
        return fields

    def leaf(node):
        if node.attrs or node.children:raise ValueError('form13f_information_table_scalar')
        value=text(node.text().strip(' \t\r\n'),256)
        if not value or any(ord(c)==127 for c in value):raise ValueError('form13f_information_table_scalar')
        return value

    def exact(node):
        value=leaf(node)
        if not re.fullmatch('[0-9]{1,18}',value):raise ValueError('form13f_information_table_amount')
        return value

    rows=[]
    for row in root.children:
        if row.name!=tag(namespace,'infoTable'):raise ValueError('form13f_information_table_profile')
        fields=group(row,('nameOfIssuer','titleOfClass','cusip','value','shrsOrPrnAmt','investmentDiscretion','votingAuthority'),
                     ('figi','putCall','otherManager'))
        amount=group(fields['shrsOrPrnAmt'],('sshPrnamt','sshPrnamtType'))
        votes=group(fields['votingAuthority'],('Sole','Shared','None'))
        number=exact(fields['value']);cusip=leaf(fields['cusip']);unit=leaf(amount['sshPrnamtType'])
        discretion=leaf(fields['investmentDiscretion'])
        option=leaf(fields['putCall']) if 'putCall'in fields else None
        figi=leaf(fields['figi']) if 'figi'in fields else None
        if (not re.fullmatch('[0-9A-Z]{9}',cusip) or figi is not None and not re.fullmatch('[0-9A-Z]{12}',figi) or
            unit not in ('SH','PRN') or option not in (None,'Put','Call') or discretion not in ('SOLE','DFND','OTR')):
            raise ValueError('form13f_information_table_identity')
        rows.append({'row':len(rows)+1,'issuer':leaf(fields['nameOfIssuer']),'security_class':leaf(fields['titleOfClass']),
                     'cusip':cusip,'figi':figi,'reported_value':number,'value_usd':str(int(number)*(1000 if value_unit=='USD_THOUSANDS' else 1)),
                     'amount':exact(amount['sshPrnamt']),'amount_unit':unit,'put_call':option,'investment_discretion':discretion,
                     'other_managers':leaf(fields['otherManager']) if 'otherManager'in fields else None,
                     'voting_authority':{key.lower():exact(votes[key])for key in ('Sole','Shared','None')}})
    return rows


def reconstruct_information_table(raw,manifest_bytes,expected_manifest_sha256):
    """Reconstruct one supplied manager attachment against independent byte identities."""
    from terminal.verification.artifacts import decode
    hash_value=lambda value:type(value)is str and bool(re.fullmatch('[0-9a-f]{64}',value))
    if (type(manifest_bytes)is not bytes or not 1<=len(manifest_bytes)<=4096 or not hash_value(expected_manifest_sha256) or
        hashlib.sha256(manifest_bytes).hexdigest()!=expected_manifest_sha256):
        raise ValueError('form13f_manifest_identity')
    manifest=decode(manifest_bytes,numeric_policy='exact-integer')
    if (set(manifest)!={'schema','manager_cik','report_date','filed','accession','form','value_unit','accepted_at','source_sha256'} or
        manifest['schema']!=MANIFEST_SCHEMA or manifest['form'] not in ('13F-HR','13F-HR/A') or
        manifest['value_unit'] not in ('USD','USD_THOUSANDS') or type(manifest['manager_cik'])is not str or
        not re.fullmatch('[0-9]{10}',manifest['manager_cik']) or manifest['manager_cik']=='0000000000' or
        type(manifest['accession'])is not str or not re.fullmatch('[0-9]{10}-[0-9]{2}-[0-9]{6}',manifest['accession']) or
        not hash_value(manifest['source_sha256'])):
        raise ValueError('form13f_manifest_profile')
    reported=date(manifest['report_date']);filed=date(manifest['filed'])
    if reported[5:] not in ('03-31','06-30','09-30','12-31') or filed<reported:raise ValueError('form13f_filing_period')
    if manifest['accepted_at'] is not None:acceptance_ns(manifest['accepted_at'])
    if (type(raw)is not bytes or not 1<=len(raw)<=MAX_SOURCE_BYTES or
        hashlib.sha256(raw).hexdigest()!=manifest['source_sha256']):
        raise ValueError('form13f_source_identity')
    rows=_information_table(raw,manifest['value_unit'])
    result={'schema':EXPORT_SCHEMA,'source':{**manifest,'manifest_sha256':expected_manifest_sha256},'holdings':rows,
            'complete_holder_registry':False,'independent_source_authentication':False,'provider_requested':False}
    result['sha256']=digest(result)
    if len(canonical(result))>MAX_EXPORT_BYTES:raise ValueError('form13f_export_budget')
    return result
