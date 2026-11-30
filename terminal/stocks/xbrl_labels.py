"""Bounded original concept-label resources for statement presentation."""
import re
from urllib.parse import urljoin

from .xbrl_dts import XS,uri
from .xbrl_instance import L,XL,tag,parse_xml,XBRLError

XML='http://www.w3.org/XML/1998/namespace'
STANDARD_LABEL='http://www.xbrl.org/2003/role/label'
ARCROLE='http://www.xbrl.org/2003/arcrole/concept-label'
LANGUAGE=re.compile(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}\Z')
XL_TYPE=tag(XL,'type')
XL_LABEL=tag(XL,'label')


def original_labels(graph,documents):
    """Read exact resources and arc locations from the already audited originals."""
    schemas={d['uri']:d for d in graph['documents']}
    locators={}
    links=[]
    for document in documents:
        source=document['uri']
        expected=schemas.get(source)
        if expected is None or expected['sha256']!=document['sha256']:
            raise XBRLError('accounting_label_document_binding')
        root=parse_xml(document['raw'])
        if expected['kind']=='schema':
            target=root.attrs['targetNamespace']
            for node in root.children:
                if node.name==tag(XS,'element') and 'id'in node.attrs:
                    locators[source+'#'+node.attrs['id']]=tag(target,node.attrs['name'])
        elif expected['kind']=='linkbase':
            links.extend((source,document['sha256'],link) for link in root.children
                         if link.name==tag(L,'labelLink'))
        if len(links)>64:raise XBRLError('accounting_label_link_budget')

    labels={}
    unsupported=set()
    total=0
    for source,source_hash,link in links:
        if link.attrs.get(XL_TYPE)!='extended':
            raise XBRLError('accounting_label_link_structure')
        targets={}
        resources={}
        for child in link.children:
            if child.name not in (tag(L,'loc'),tag(L,'label')):continue
            label=child.attrs.get(XL_LABEL)
            if type(label)is not str or not 1<=len(label)<=128:
                raise XBRLError('accounting_label_xlink_identity')
            if child.name==tag(L,'loc'):
                href=child.attrs.get(tag(XL,'href'))
                if child.attrs.get(XL_TYPE)!='locator' or not href:
                    raise XBRLError('accounting_label_locator')
                concept=locators.get(uri(urljoin(source,href),fragment=True))
                targets.setdefault(label,set()).add(concept)
            else:
                resources.setdefault(label,[]).append(child)
        for child in link.children:
            if child.name in (tag(L,'label'),tag(L,'loc')):continue
            attrs=child.attrs
            matched=targets.get(attrs.get(tag(XL,'from')),())
            if not matched:continue
            if None in matched:raise XBRLError('accounting_label_unresolved_locator')
            related=resources.get(attrs.get(tag(XL,'to')),())
            allowed={tag(XL,k)for k in ('type','arcrole','from','to')}|{'priority','use','order'}
            if (child.name!=tag(L,'labelArc') or attrs.get(XL_TYPE)!='arc'
                    or attrs.get(tag(XL,'arcrole'))!=ARCROLE or child.children or child.text().strip()
                    or set(attrs)-allowed or attrs.get('use','optional')!='optional'
                    or attrs.get('priority','0') not in ('0','+0') or not related):
                unsupported.update(matched)
                continue
            for node in related:
                allowed_resource={XL_TYPE,XL_LABEL,tag(XL,'role'),tag(XML,'lang'),'id'}
                role=node.attrs.get(tag(XL,'role'))
                language=node.attrs.get(tag(XML,'lang'))
                label=node.text()
                if (node.attrs.get(XL_TYPE)!='resource' or node.children or set(node.attrs)-allowed_resource
                        or type(role)is not str or not re.fullmatch(r'https?://[^\s]{1,500}',role)
                        or type(language)is not str or not LANGUAGE.fullmatch(language)
                        or not 1<=len(label)<=512 or not label.strip()):
                    unsupported.update(matched)
                    continue
                for concept in sorted(matched):
                    total+=1
                    if total>4096:raise XBRLError('accounting_label_arc_budget')
                    record={'text':label,'language':language,'role':role,'source_uri':source,
                            'source_sha256':source_hash,'arc_node_ordinal':child.source_ordinal,
                            'resource_node_ordinal':node.source_ordinal}
                    labels.setdefault((concept,role,language.lower()),[]).append(record)
    return labels,unsupported


def statement_labels(network,concepts,language,index):
    labels,unsupported=index
    preferred={}
    for arc in network['arcs']:
        preferred.setdefault(arc['to'],set()).add(arc['preferred_label'] or STANDARD_LABEL)
    result={}
    for concept in concepts:
        roles=sorted(preferred.get(concept,{STANDARD_LABEL}))
        role=roles[0] if len(roles)==1 else None
        candidates=[] if role is None else labels.get((concept,role,language.lower()),[])
        if len(candidates)>16:raise XBRLError('accounting_label_candidate_budget')
        values={row['text']for row in candidates}
        status=('AMBIGUOUS_PREFERRED_ROLE' if role is None else 'UNSUPPORTED_LABEL_RELATIONSHIP'
                if concept in unsupported else 'CONFLICTING_LABELS' if len(values)>1 else
                'AVAILABLE' if values else 'LABEL_NOT_REPORTED')
        result[concept]={'status':status,'role':role,'text':next(iter(values)) if status=='AVAILABLE' else None,
                         'sources':candidates}
    return result
