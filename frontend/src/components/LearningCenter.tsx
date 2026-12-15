"use client";

import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowRight, BookCheck, CalendarDays, BookOpen, ChartNoAxesCombined, Check, ChevronRight,
  History, LogOut, Pencil, RotateCcw, Search, Trash2, Video,
} from "lucide-react";
import { useInterviewStore } from "@/stores/interview";
import { learningRequest, useLearning, type Archive, type Mistake, type Panel, type Summary } from "@/stores/learning";
import { Dialog, Wave } from "./PracticeUI";
import { ReportScreen } from "./ReportScreen";
import { TrainingPanel, dueLabel } from "./TrainingPanel";
import { Growth, dateOf } from "./Growth";

const sections = { history:"练习记录", mistakes:"错题本", training:"今日训练", growth:"能力成长" };

function AccountForm({edit, roles, done}: {edit?: boolean; roles: string[]; done: ()=>void}) {
  const {account,profile,error,busy} = useLearning();
  const [register,setRegister] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    if (await account(edit ? "edit" : register ? "register" : "login", values)) done();
  }
  return <form className="account-form" onSubmit={submit}>
    {edit ? <>
      <label>昵称<input name="display_name" defaultValue={profile?.display_name} maxLength={20} required/></label>
      <label>目标岗位<select name="target_role" defaultValue={profile?.target_role}>
        <option value="">暂不设置</option>
        {roles.map(r=><option key={r}>{r}</option>)}
      </select></label>
      <p className="hint">在个人中心开始模拟面试时，会为你预选这个岗位。</p>
    </> : <>
      <div className="segments">{["登录","注册"].map((text,i)=><button type="button" key={text}
        disabled={busy} aria-pressed={register===!!i} onClick={()=>{setRegister(!!i);useLearning.setState({error:""});}}>{text}</button>)}</div>
      <label>用户名<input name="username" autoComplete="username" required minLength={3} maxLength={24}
        placeholder="3 至 24 位字母、数字、_ 或 -"/></label>
      <label>密码<input type="password" name="password" autoComplete={register?"new-password":"current-password"}
        required minLength={10} maxLength={128} placeholder="至少 10 个字符"/></label>
      <p className="hint">登录后开始的练习会在本服务保存题目、回答和评分报告，可逐条删除。{register && "请妥善保管密码，暂不支持自助找回。"}</p>
    </>}
    {error && <p role="alert" className="error">{error}</p>}
    <button className="primary wide" disabled={busy}>{busy ? "请稍候…" : edit ? "保存资料" : register ? "创建账号" : "登录个人中心"}</button>
  </form>;
}

function Score({row}: {row: Summary | Mistake}) {
  return <span className="attempt-score">{row.score?.toFixed(1) ?? "—"}<small>
    {row.score==null ? "未评分" : row.is_estimate ? "演示估分" : "模型评分"}</small></span>;
}

function HistoryList({rows,show,onRemove}: {
  rows: Summary[]; show:(id:string)=>void; onRemove:(row:Summary)=>void;
}) {
  const [kind,setKind] = useState("all");
  const [query,setQuery] = useState("");
  const [limit,setLimit] = useState(10);
  const matches = rows.filter(r=>(kind==="all" || !!r.focus_question_id===(kind==="single")) &&
    [r.role,r.title,r.target_position].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  return <>
    <div className="study-filters">
      <div className="tabs">
        {[["all","全部"],["single","单题练习"],["full","模拟面试"]].map(([id,name])=>
          <button key={id} aria-pressed={kind===id} onClick={()=>{setKind(id);setLimit(10);}}>{name}</button>)}
      </div>
      <label><Search size={16}/><input type="search" value={query} placeholder="搜索岗位或单题" aria-label="搜索练习记录"
        onChange={e=>{setQuery(e.target.value);setLimit(10);}}/></label>
    </div>
    <ol>{matches.slice(0,limit).map(row=>{
      const Icon = row.focus_question_id ? BookOpen : Video;
      return <li key={row.session_id} className="attempt">
        <button className="open-attempt" onClick={()=>show(row.session_id)}>
          <span className="attempt-icon"><Icon size={20}/></span>
          <span className="attempt-name"><strong>{row.title}</strong>
            <small>{row.focus_question_id ? (row.focus_question_id.startsWith("variant:") ? "变式 · " : "单题 · ")+row.role : "模拟面试 · "+row.answers+" 道题"}
              <time dateTime={row.completed_at}>{dateOf(row.completed_at)}</time></small>
          </span>
          <Score row={row}/><ChevronRight size={17}/>
        </button>
        <button className="icon remove-record" aria-label={"删除记录 "+row.title} onClick={()=>onRemove(row)}><Trash2 size={16}/></button>
      </li>;
    })}</ol>
    {!matches.length && <p className="no-score">没有匹配的记录，请切换练习类型或修改关键词。</p>}
    {matches.length>limit && <button className="plain show-more" onClick={()=>setLimit(limit+10)}>显示更多记录</button>}
  </>;
}

function Notebook({rows, show, retry}: {
  rows: Mistake[]; show: (sid:string,qid:string)=>void; retry:(id:string)=>void;
}) {
  const {mark,busy,overview} = useLearning();
  const schedule = new Map(overview?.plan?.reviews.map(r=>[r.practice_id,r]));
  const loading = useInterviewStore(s=>s.isLoading);
  const [mastered,setMastered] = useState(false);
  const matches = rows.filter(row=>(row.state==="mastered")===mastered);
  return <>
    <div className="study-filters">
      <div className="tabs">{["待复习","已掌握"].map((name,i)=>
        <button key={name} aria-pressed={mastered===!!i} onClick={()=>setMastered(!!i)}>
          {name} {rows.filter(r=>(r.state==="mastered")===!!i).length}</button>)}</div>
    </div>
    <p className="hint notebook-rule">逐题模型评分低于 3 分时自动收录。也可在复盘中手动添加，演示估分只支持手动加入。</p>
    <ol>{matches.map(row=>{
      const review=schedule.get(row.practice_id);
      return <li key={row.practice_id} className="notebook-row">
      <button className="open-attempt" onClick={()=>show(row.session_id,row.question_id)}>
        <span className="attempt-name"><strong>{row.title}</strong><small>
          {row.role} · {row.reason==="manual"?"手动加入":"低分收录"} · {dateOf(row.completed_at,true)}
          {review && <span className={review.days_left<=0?"due-today":""}>{dueLabel(review)}</span>}</small></span>
        <Score row={row}/><ChevronRight size={17}/>
      </button>
      <div className="note-options">
        <button className="secondary" disabled={loading||busy} onClick={()=>retry(row.practice_id)}><RotateCcw size={15}/>重练此题</button>
        {review?.variant_id && <button className="plain topic-retry" disabled={loading||busy}
          onClick={()=>retry(review.variant_id)}>{review.variant_id.startsWith("variant:")?"练变式":"练关联题"}</button>}
        <button className="plain" disabled={busy||loading}
          onClick={()=>void mark(row.session_id,row.question_id,mastered?"pending":"mastered")}>
          <Check size={16}/>{mastered ? "移回待复习" : "标为掌握"}</button>
        <button className="plain" disabled={busy||loading} onClick={()=>void mark(row.session_id,row.question_id,"remove")}>移出</button>
      </div>
    </li>;})}</ol>
    {!matches.length && <p className="no-score">{mastered?"掌握一道题后，点「标为掌握」即可移到这里。":"目前没有待复习的题目。打开练习记录，在逐题复盘里可将题目加入错题本。"}</p>}
  </>;
}

export function LearningCenter({panel,roles,onBrowse}: {
  panel: Panel; roles:string[]; onBrowse:(direction:string)=>void;
}) {
  const {profile,ready,account,overview,open,error,busy,reload,remove} = useLearning();
  const practice = useInterviewStore();
  const [editing,setEditing] = useState(false);
  const [discard,setDiscard] = useState<Summary|null>(null);
  const [reading,setReading] = useState<{report:Archive; focus?:string}|null>(null);
  const [loading,setLoading] = useState(false);
  const [readError,setReadError] = useState("");
  const pending = overview?.mistakes.filter(m=>m.state==="pending") || [];
  useEffect(()=>{
    if (!profile) return;
    void reload();
    const refresh = () => { if (document.visibilityState==="visible") void reload(); };
    document.addEventListener("visibilitychange",refresh);
    return ()=>document.removeEventListener("visibilitychange",refresh);
  },[profile,reload]);
  const plan=overview?.plan;
  useEffect(()=>{
    if (!plan) return;
    const midnight = new Date(plan.day+"T00:00:00+08:00").getTime()+86400000;
    const timer = window.setTimeout(()=>void reload(),Math.max(60000,midnight-Date.now()+1000));
    return ()=>clearTimeout(timer);
  },[plan,reload]);
  async function show(id:string,focus?:string) {
    if (loading) return;
    setLoading(true); setReadError("");
    try {
      const report = await learningRequest<Archive>("/reports/"+id);
      if (profile===useLearning.getState().profile) setReading({report,focus});
    } catch(e) { setReadError(e instanceof Error ? e.message : "无法读取报告。"); }
    finally { setLoading(false); }
  }
  async function retry(id:string) {
    if (practice.isLoading) return;
    try {
      await practice.createSession(undefined,id);
      await practice.startInterview();
    } catch { /* Interview store displays a retryable error. */ }
  }
  if (!ready) return <div className="empty" role="status">正在加载个人中心…</div>;
  if (!profile) return <div className="wrap login-page">
    <section className="login-intro"><Wave/>
      <h1>个人中心</h1>
      <p>回看每次面试的原始回答，挑出薄弱题目重练，追踪同一岗位下的能力变化。</p>
      <button className="plain" onClick={()=>onBrowse("")}>继续以游客身份练习<ArrowRight size={16}/></button>
    </section>
    <AccountForm done={()=>practice.clearError()} roles={roles}/>
    {practice.operationError && <p className="error" role="alert">{practice.operationError}</p>}
  </div>;
  return <>
  {reading && <ReportScreen archive={reading.report} focusId={reading.focus}
    onBack={()=>{setReading(null);practice.clearError();window.scrollTo(0,0);}}/>}
  <div hidden={!!reading} className="wrap study" aria-busy={loading || busy}>
    <div className="learner">
      <span aria-hidden="true" className="initial">{Array.from(profile.display_name)[0]}</span>
      <div><h1>{profile.display_name}</h1>
        <p>{profile.target_role || "@"+profile.username}
          {overview && " · 已完成 "+overview.history.length+" 次练习"}</p></div>
      <button className="plain" onClick={()=>setEditing(true)}><Pencil size={15}/>编辑资料</button>
      <button className="plain" disabled={busy} onClick={()=>{practice.resetInterview();void account("logout");}}><LogOut size={15}/>退出登录</button>
    </div>
    <div className="browse">
      <aside className="shelf study-nav" aria-label="个人中心">
        {([["history",History],["mistakes",BookCheck],["training",CalendarDays],["growth",ChartNoAxesCombined]] as const).map(([key,Icon])=>
          <button key={key} aria-current={panel===key?"page":undefined} onClick={()=>{open(key);setReadError("");practice.clearError();}}>
            <Icon size={18}/>{sections[key]}{key==="mistakes" && pending.length>0 && <span className="count">{pending.length}</span>}
          </button>)}
      </aside>
      <section className="index study-list">
        <div className="study-title"><h2>{sections[panel]}</h2>
          {panel==="history" && plan && <button className="plain daily-link" onClick={()=>open("training")}>
            <CalendarDays size={16}/>今日训练 {Math.min(plan.completed,plan.goal)}/{plan.goal}<ChevronRight size={15}/>
          </button>}
          {loading && <span role="status">正在打开报告…</span>}
        </div>
        {!editing && !discard && (error || readError || practice.operationError) && <p className="error" role="alert">
          {error || readError || practice.operationError}
          <button className="plain" onClick={()=>{setReadError("");practice.clearError();void reload();}}>刷新记录</button></p>}
        {!overview ? !error && <p className="empty" role="status">正在查看练习记录…</p> :
          panel==="training" ? <TrainingPanel plan={plan} show={show} retry={retry} edit={()=>setEditing(true)}
            browse={()=>onBrowse(profile.target_role)}/> :
          !overview.history.length ? <div className="empty">
            <p>完成第一次练习并生成报告后，就能在这里{panel==="growth"?"查看能力变化":panel==="mistakes"?"复习薄弱题目":"回看原回答和评分"}。</p>
            <button className="primary" onClick={()=>onBrowse(profile.target_role)}>去题库练习<ArrowRight size={16}/></button>
          </div> : panel==="history" ? <>
            {pending.length>0 && <button className="continue-note" onClick={()=>open("mistakes")}>
              <BookCheck size={18}/><span>待复习 {pending.length} 题</span>
              <strong>{pending[0].title}</strong><ArrowRight size={17}/></button>}
            <HistoryList rows={overview.history} show={show} onRemove={setDiscard}/>
          </> : panel==="mistakes" ? <Notebook rows={overview.mistakes} show={show} retry={retry}/> :
          <Growth history={overview.history} show={show}/>}
      </section>
    </div>
    {editing && <Dialog title="编辑资料" busy={busy} onClose={()=>setEditing(false)}>
      <AccountForm edit roles={roles} done={()=>setEditing(false)}/>
    </Dialog>}
    {discard && <Dialog title="删除这次练习？" busy={busy} onClose={()=>setDiscard(null)}>
      <p className="discard-name">{discard.title}</p>
      <p className="hint">将永久删除该次归档报告、关联的错题和曲线数据点。其他练习不受影响。</p>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button className="secondary" disabled={busy} onClick={()=>setDiscard(null)}>取消</button>
        <button className="primary danger" disabled={busy} onClick={async()=>{
          if(await remove(discard.session_id)) setDiscard(null);
        }}>确认删除</button>
      </div>
    </Dialog>}
  </div>
  </>;
}
