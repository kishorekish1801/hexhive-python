import React, { useState } from 'react';
import { Link, NavLink, useNavigate, useLocation } from 'react-router-dom';
import { LayoutDashboard, Boxes, FileText, Award, Menu, X, LogOut, Home } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import ThemeToggle from './ThemeToggle';

const links=[['/workspace','Business inventory',LayoutDashboard],['/inventory','Lab inventory',Boxes],['/invoice','Existing invoices',FileText],['/certificate','Certificates',Award]];
export default function WorkspaceLayout({children}){
  const [open,setOpen]=useState(false);
  const {user,logout}=useAuth(),navigate=useNavigate(),location=useLocation();
  const selected=new URLSearchParams(location.search).get("section")||"dashboard";
  const businessSections=[["dashboard","Overview"],["items","Products & services"],["billing","Create invoice"],["invoices","Invoice history"],["customers","Customers"],["suppliers","Suppliers"],["purchases","Purchases"],["payments","Payments"],["movements","Stock history"],["backup","Google Drive"],["settings","Settings"]];
  return <div className="min-h-screen flex bg-cream dark:bg-slate-900">
    {open&&<button aria-label="Close workspace menu" className="fixed inset-0 bg-black/40 z-40 lg:hidden" onClick={()=>setOpen(false)}/>}
    <aside className={`fixed lg:sticky top-0 h-screen w-64 flex-none bg-white dark:bg-slate-950 border-r border-gray-200 dark:border-slate-700 z-50 transition-transform lg:translate-x-0 ${open?'translate-x-0':'-translate-x-full'}`}>
      <div className="h-full flex flex-col p-4"><div className="flex items-center gap-2 mb-5"><Link to="/"><img src="/logo_full.png" alt="HexHive" className="w-32 h-12 object-contain"/></Link><button type="button" className="ml-auto lg:hidden" aria-label="Close menu" onClick={()=>setOpen(false)}><X size={22}/></button></div>
        <nav aria-label="Workspace navigation" className="space-y-1 overflow-y-auto flex-1">{links.map(([to,label,Icon])=><React.Fragment key={to}><NavLink to={to} end onClick={()=>setOpen(false)} className={({isActive})=>`flex items-center gap-3 px-3 py-3 rounded-xl text-sm font-semibold ${isActive?'bg-primary text-white dark:bg-accent':'text-gray-700 dark:text-gray-200 hover:bg-accent/10'}`}><Icon size={19}/>{label}</NavLink>{to==='/workspace'&&location.pathname==='/workspace'&&<div className="ml-3 border-l border-gray-200 dark:border-slate-700 pl-2">{businessSections.map(([id,title])=><Link key={id} to={'/workspace?section='+id} onClick={()=>setOpen(false)} aria-current={selected===id?'page':undefined} className={`block px-3 py-2 rounded-lg text-sm ${selected===id?'bg-accent/15 text-primary dark:text-accent-light font-semibold':'hover:bg-accent/10'}`}>{title}</Link>)}</div>}</React.Fragment>)}</nav>
        <div className="mt-auto space-y-3"><Link to="/" className="flex items-center gap-2 text-sm px-3"><Home size={18}/>Website</Link><button onClick={async()=>{await logout();navigate('/login');}} className="flex items-center gap-2 text-sm px-3" type="button"><LogOut size={18}/>Sign out</button></div>
      </div>
    </aside>
    <main className="min-w-0 flex-1"><header className="sticky top-0 z-30 bg-white/95 dark:bg-slate-900/95 border-b border-gray-200 dark:border-slate-700 flex items-center justify-between p-3 sm:px-5 gap-2"><div className="flex items-center gap-3"><button className="lg:hidden p-2 rounded-lg border border-gray-300 dark:border-slate-600" aria-label="Open workspace menu" aria-expanded={open} onClick={()=>setOpen(true)}><Menu size={22}/></button><span className="font-heading font-bold text-primary dark:text-white">HexHive Workspace</span></div><div className="flex items-center gap-3"><span className="hidden sm:inline text-sm">{user?.username}</span><ThemeToggle/></div></header>{children}</main>
  </div>;
}
