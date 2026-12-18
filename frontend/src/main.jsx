import React, { createContext, useContext, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Routes, Route, NavLink, Navigate, Outlet, useLocation, Link } from 'react-router-dom';
import { LayoutDashboard, BookOpen, Files, BarChart3, Settings2, LogOut, Check, ArrowUpRight, Menu, ShieldCheck, Sparkles } from 'lucide-react';
import { api, errorMessage } from './api';
import { Dashboard, Exams, ExamEditor, ExamDetail, Submissions, Review, Analytics } from './pages';
import { WrittenExams, AnswerKey, CloudSystem } from './assessment';
import './styles.css';
import './overrides.css';

const AuthContext = createContext(null);
export const useAuth = () => useContext(AuthContext);

export function Notice({ children, kind = 'error' }) { return children ? <div className={`notice ${kind}`} role={kind === 'error' ? 'alert' : 'status'}>{children}</div> : null; }
export function Loading() { return <div className="loading" role="status"><span className="spinner"/> Loading your workspace…</div>; }
export function Badge({ status }) { return <span className={`badge ${status}`}>{({needs_review:'Needs review', awaiting_approval:'Ready for approval', transcribed:'Text confirmed', processing:'Processing', queued:'Queued', approved:'Approved', failed:'Failed', uploaded:'Uploaded'})[status] || status}</span>; }
export function Empty({ icon: Icon = BookOpen, title, children, action }) { return <div className="empty"><div className="empty-icon"><Icon size={27}/></div><h3>{title}</h3><p>{children}</p>{action}</div>; }
export function PageHeader({ eyebrow, title, description, action }) { return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>; }

function Login() {
  const { setUser } = useAuth();
  const [register, setRegister] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault(); setError(''); setBusy(true);
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try { setUser((await api.post(`/auth/${register ? 'register' : 'login'}`, data)).data); }
    catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }
  return <div className="auth-page"><section className="auth-story"><div className="brand"><span className="brand-mark"><Check/></span> answerwise<span className="brand-dot">.</span></div><div><div className="eyebrow">A LITTLE INTELLIGENCE. A HUMAN TOUCH.</div><h1>More time to teach.<br/><em>Room to understand.</em></h1><p>Turn handwritten answers into meaningful feedback, with thoughtful AI assistance and your judgment at every step.</p><div className="paper-art" aria-hidden="true"><span className="paper-label">THE ART OF UNDERSTANDING</span><div className="paper-line long"/><div className="paper-line"/><div className="paper-line medium"/><div className="paper-check"><Check size={32}/></div><div className="paper-line long"/><div className="paper-line medium"/><span className="paper-note">Every answer tells a story.</span></div></div><span className="auth-foot"><ShieldCheck size={16}/> Cloud AI. Teacher-led decisions.</span></section><section className="auth-form"><div className="form-inner"><span className="overline">YOUR ASSESSMENT WORKSPACE</span><h2>{register ? 'A fresh start.' : 'Welcome back.'}</h2><p>{register ? 'Create your teacher account to get started.' : 'Sign in and pick up where you left off.'}</p><form onSubmit={submit}><Notice>{error}</Notice>{register && <label>Full name<input name="name" autoComplete="name" required minLength={2} maxLength={100} placeholder="Your name"/></label>}<label>Email address<input name="email" type="email" autoComplete="email" required placeholder="teacher@school.edu"/></label><label>Password<input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'} minLength={10} maxLength={128} required placeholder="At least 10 characters"/></label><button className="btn primary wide" disabled={busy}>{busy ? 'Please wait…' : register ? 'Create teacher account' : 'Sign in to workspace'}<ArrowUpRight size={18}/></button></form><p className="auth-switch">{register ? 'Already have an account?' : 'New to Answerwise?'} <button className="text-button" onClick={() => {setRegister(!register);setError('');}}>{register ? 'Sign in' : 'Create an account'}</button></p><div className="auth-disclaimer"><Sparkles size={17}/><span>AI assists. You make the final call.</span></div></div></section></div>;
}

function Shell() {
  const { user, setUser } = useAuth();
  const [open, setOpen] = useState(false), [error, setError] = useState('');
  const location = useLocation();
  useEffect(() => setOpen(false), [location.pathname]);
  async function logout() { try { await api.post('/auth/logout'); setUser(null); } catch (e) { setError(errorMessage(e)); } }
  const items = [['/', LayoutDashboard, 'Overview'], ['/exams', BookOpen, 'Examinations'], ['/written-exams', Files, 'Written exams'], ['/submissions', Files, 'Answer sheets'], ['/analytics', BarChart3, 'Insights & reports']];
  return <div className="app-shell">{open && <button className="sidebar-scrim" aria-label="Close menu" onClick={() => setOpen(false)}/>}<aside className={`sidebar ${open ? 'open' : ''}`}><Link className="brand" to="/"><span className="brand-mark"><Check size={23}/></span>answerwise<span className="brand-dot">.</span></Link><div className="workspace-label">TEACHER WORKSPACE</div><nav>{items.map(([path, Icon, label]) => <NavLink key={path} to={path} end={path === '/'}><Icon size={19}/>{label}</NavLink>)}</nav><div className="sidebar-note"><div className="note-orbit"><Sparkles size={21}/></div><h4>Your expertise.<br/>A little extra support.</h4><p>Every AI evaluation stays a draft until you approve it.</p><Link to="/system">View cloud connection <ArrowUpRight size={14}/></Link></div><div className="sidebar-bottom"><NavLink to="/system"><Settings2 size={18}/>Cloud AI</NavLink><div className="user-card"><div className="avatar">{user.name.split(' ').map(n=>n[0]).slice(0,2).join('')}</div><div><strong>{user.name}</strong><span>Teacher</span></div><button onClick={logout} title="Sign out" aria-label="Sign out"><LogOut size={17}/></button></div></div></aside><div className="main-wrap"><header className="topbar"><button className="mobile-menu icon-button" aria-label="Open menu" onClick={() => setOpen(!open)}><Menu/></button><div className="breadcrumb">Workspace <span>/</span> <strong>{location.pathname.startsWith('/exams') ? 'Examinations' : location.pathname.startsWith('/written-exams') ? 'Written exams' : location.pathname.startsWith('/submissions') ? 'Answer sheets' : location.pathname.startsWith('/analytics') ? 'Insights & reports' : location.pathname.startsWith('/system') ? 'Cloud AI' : 'Overview'}</strong></div><div className="topbar-right"><span className="local-pill"><span/> Cloud assessment</span><span className="top-date">{new Intl.DateTimeFormat('en-IN', {day:'numeric',month:'short',year:'numeric'}).format(new Date())}</span></div></header><main><Notice>{error}</Notice><Outlet/></main><footer className="workspace-footer"><span>Built for thoughtful assessment.</span><span><ShieldCheck size={13}/> Teacher judgment comes first</span></footer></div></div>;
}

function App() {
  const [user, setUser] = useState(null), [loading, setLoading] = useState(true), [error, setError] = useState('');
  async function loadUser() { setLoading(true);setError('');try { setUser((await api.get('/auth/me')).data); } catch(e) { if(e.response?.status !== 401) setError('The API is unavailable. Start the backend and try again.'); } finally { setLoading(false); } }
  useEffect(() => { loadUser(); }, []);
  return <AuthContext.Provider value={{user, setUser}}>{loading ? <Loading/> : error ? <div className="connection-error"><Notice>{error}</Notice><button className="btn" onClick={loadUser}>Try again</button></div> : !user ? <Login/> : <BrowserRouter><Routes><Route element={<Shell/>}><Route index element={<Dashboard/>}/><Route path="exams" element={<Exams/>}/><Route path="exams/new" element={<ExamEditor/>}/><Route path="exams/:id/edit" element={<ExamEditor/>}/><Route path="written-exams" element={<WrittenExams/>}/><Route path="exams/:id/answer-key" element={<AnswerKey/>}/><Route path="exams/:id" element={<ExamDetail/>}/><Route path="submissions" element={<Submissions/>}/><Route path="submissions/:id" element={<Review/>}/><Route path="analytics" element={<Analytics/>}/><Route path="system" element={<CloudSystem/>}/><Route path="*" element={<Navigate to="/" replace/>}/></Route></Routes></BrowserRouter>}</AuthContext.Provider>;
}

createRoot(document.getElementById('root')).render(<App/>);
