import {ArrowIcon} from './WorkspaceIcon';
import type {ReactNode,Ref} from 'react';
import type {Workspace} from './Navigation';
import {workspaces} from './workstation';
export function WorkspaceHeading({section,children,onNavigate,headingRef}:{section:Workspace;children:ReactNode;onNavigate:(name:Workspace,focusHeading:boolean)=>void;headingRef?:Ref<HTMLHeadingElement>}) {
 const page=workspaces[section];
 return <header className="workspace-heading" data-layout={page.layout}>
  <div className="workspace-heading-body">
   <div className="workspace-title-cluster">
    <h1 ref={headingRef} tabIndex={-1}>{section}</h1>
    <nav className="workspace-shortcuts" aria-label="Related workspaces">{page.links.map(name=><button key={name} onClick={e=>onNavigate(name,e.detail===0)}>{name}<span aria-hidden="true"><ArrowIcon/></span></button>)}</nav>
   </div>
   <div className="heading-tools">{children}</div>
  </div>
 </header>;
}
