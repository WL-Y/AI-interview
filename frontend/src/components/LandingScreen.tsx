"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight, Bookmark, Braces, BrainCircuit, ChartNoAxesCombined, Check, ChevronDown, ChevronLeft, ChevronRight,
  CircleHelp, CloudCog, CodeXml, Dices, ExternalLink, Layers, LoaderCircle, Search, Server, Shapes, Video, X,
} from "lucide-react";
import { useInterviewStore, type BankQuestion } from "@/stores/interview";
import { Brand, Dialog, phases, Wave } from "./PracticeUI";
import { LearningCenter } from "./LearningCenter";
import { useLearning } from "@/stores/learning";
import { ROLE_TEMPLATES, SetupDialog } from "./SetupDialog";

const roles = [
  { id: "前端工程师", label: "前端开发", icon: CodeXml, template: 1 },
  { id: "后端工程师", label: "后端开发", icon: Server, template: 0 },
  { id: "算法工程师", label: "算法工程", icon: BrainCircuit, template: 2 },
  { id: "产品经理", label: "产品经理", icon: Shapes, template: 3 },
  { id: "数据分析师", label: "数据分析", icon: ChartNoAxesCombined, template: -1 },
  { id: "DevOps/SRE", label: "运维 / SRE", icon: CloudCog, template: -1 },
];
const levels: Record<number, string> = { 2: "基础", 3: "进阶", 4: "挑战" };
const tabs = [["", "全部题型"], ["tech_foundation", "专业基础"], ["project_deep_dive", "项目深挖"], ["introduction", "自我介绍"]];
const SAVE_KEY = "interview.bookmarks.v1";
const pageSize = 10;

function topic(q: BankQuestion) {
  if (q.topic) return q.topic;
  if (q.phase !== "tech_foundation") return phases[q.phase];
  const tags = ["TypeScript","JavaScript","React","CSS","HTTP","HTML","Redis","MySQL","Java","Transformer","RAG",
    "SQL","A/B 测试","K8s","Docker","CI/CD","Linux","微服务","模型评估","算法","数据仓库","需求","指标"];
  return tags.find(t => q.text.toLowerCase().includes(t.toLowerCase())) || phases[q.phase];
}

// Show a mix of roles and question types on the first page. Keep order stable while filtering.
function arrange(bank: BankQuestion[]) {
  const starters = ["JavaScript 闭包", "mysql:406", "transformer:1410", "需求优先级", "A/B 测试", "CI/CD 流程",
    "web:159", "mysql:711", "rag:17", "产品的成功"];
  const first = starters.map(term => bank.find(q => q.id === term || q.text.includes(term))).filter((q): q is BankQuestion => !!q);
  const rest = bank.filter(q => !first.includes(q));
  return [...first, ...rest.sort((a,b) => a.id.localeCompare(b.id, "en"))];
}

function Level({value}: {value: number}) {
  return <span className={"level l" + value}><span className="steps" aria-hidden="true"><i/><i/><i/></span>{levels[value]}</span>;
}

function initialSaved() {
  try {
    const ids = JSON.parse(localStorage.getItem(SAVE_KEY) || "[]");
    return new Set<string>(Array.isArray(ids) ? ids.filter(x => typeof x === "string") : []);
  } catch { return new Set<string>(); }
}

export function LandingScreen() {
  const store = useInterviewStore();
  const {panel, open, profile} = useLearning();
  const [bank, setBank] = useState<BankQuestion[] | null>(null);
  const [retry, setRetry] = useState(0);
  const [query, setQuery] = useState("");
  const [saved, setSaved] = useState<Set<string>>(new Set());
  const [temporary, setTemporary] = useState(false);
  const [bookmarks, setBookmarks] = useState(false);
  const [role, setRole] = useState("");
  const [phase, setPhase] = useState("");
  const [level, setLevel] = useState(0);
  const [page, setPage] = useState(1);
  const [modal, setModal] = useState<"setup"|"help"|BankQuestion|null>(null);
  const search = useRef<HTMLInputElement>(null);
  const directions = useRef<HTMLDivElement>(null);
  const [atEnd, setAtEnd] = useState(false);
  const list = useRef<HTMLElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/interview/questions", {signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)])})
      .then(r => { if (!r.ok) throw Error(); return r.json(); })
      .then(data => { if (!controller.signal.aborted) { setBank(arrange(data)); setSaved(initialSaved()); } })
      .catch(() => { if (!controller.signal.aborted) setBank([]); });
    const shortcut = (e: KeyboardEvent) => {
      if (e.key === "/" && !e.metaKey && !e.ctrlKey && !document.querySelector("dialog[open]") &&
          !["TEXTAREA","INPUT","SELECT"].includes((e.target as Element).tagName)) {
        e.preventDefault(); search.current?.focus();
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => { controller.abort(); window.removeEventListener("keydown", shortcut); };
  }, [retry]);

  function save(id: string) {
    const next = new Set(saved);
    if (next.has(id)) next.delete(id); else next.add(id);
    setSaved(next);
    try { localStorage.setItem(SAVE_KEY, JSON.stringify([...next])); }
    catch { setTemporary(true); }
  }

  function resetFilters() {
    setQuery(""); setRole(""); setLevel(0); setPhase(""); setPage(1);
    directions.current?.scrollTo({left: 0});
  }

  function setup(direction = role) {
    store.clearError();
    if (direction) {
      const template = ROLE_TEMPLATES[roles.find(row => row.id === direction)?.template ?? -1];
      // Retain a custom JD for the current direction, not a template from an unrelated role.
      if (store.position !== direction && store.position !== template?.position) {
        store.setPosition(direction === "产品经理" || direction === "后端工程师" ? direction : template?.position || direction);
        if (template && direction !== "产品经理" && direction !== "后端工程师")
          store.setJobDescription(template.jobDescription);
        else store.setJobDescription("");
      }
    }
    setModal("setup");
  }

  async function practise(q: BankQuestion) {
    try {
      await store.createSession(undefined, q.id);
      await store.startInterview();
    } catch { /* The store exposes a retryable message. */ }
  }

  const scoped = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/);
    return (bank || []).filter(q => (!bookmarks || saved.has(q.id)) && (!phase || q.phase === phase)
      && (!level || q.difficulty === level) && words.every(word =>
        [q.text, q.role, topic(q), phases[q.phase], roles.find(r=>r.id === q.role)?.label || ""]
          .join(" ").toLowerCase().includes(word)));
  }, [bank, bookmarks, saved, phase, level, query]);
  const results = scoped.filter(q => !role || q.role === role);
  const pages = Math.max(1, Math.ceil(results.length / pageSize));
  const current = Math.min(page, pages);
  const start = (current - 1) * pageSize;
  const count = (bank || []).filter(q => saved.has(q.id)).length;
  const available = bank && bank.length > 0;
  const switchPage = (n:number) => {
    setPage(n);
    list.current?.scrollIntoView({block:"start"});
    list.current?.focus({preventScroll:true});
  };

  return <main className="library">
    <header className="site-header"><div className="wrap head-inner">
      <Brand/>
      <nav aria-label="题库视图">
        <button aria-current={!panel && !bookmarks ? "page" : undefined} onClick={()=>{open(null);setBookmarks(false);resetFilters();}}>题库</button>
        <button aria-current={!panel && bookmarks ? "page" : undefined} onClick={()=>{open(null);setBookmarks(true);resetFilters();}}>
          我的收藏{count > 0 && <span className="count">{count}</span>}
        </button>
        <button aria-current={panel ? "page" : undefined} onClick={()=>open("history")}>
          个人中心{profile && <span className="nav-initial" aria-label="已登录">{Array.from(profile.display_name)[0]}</span>}
        </button>
      </nav>
      <div className="head-actions">
        <button className="plain guide-button" aria-label="使用指南" onClick={()=>setModal("help")}><CircleHelp size={17}/><span>使用指南</span></button>
        <button className="primary" onClick={()=>setup(panel ? profile?.target_role || "" : role)}><Video size={18}/>模拟面试</button>
      </div>
    </div></header>

    {panel ? <LearningCenter panel={panel} roles={roles.map(r=>r.id)}
      onBrowse={direction=>{open(null);resetFilters();setBookmarks(false);setRole(direction);}}/> :
    <div className="wrap library-main">
      <section className="hero">
        <Wave/>
        <div className="hero-content">
          <div className="hero-title">
            <h1>{bookmarks ? "我的收藏" : "面试题库"}</h1>
            {available && <span>{bookmarks ? count : bank.length} 道题</span>}
          </div>
          <p>{bookmarks ? "在这台设备上收藏的题目，随时回来练习。" : "选择岗位方向，练一道题，或开始一场完整的模拟面试。"}</p>
          <div className="search">
            <Search size={20}/>
            <input ref={search} aria-label="搜索题目" value={query} onChange={e => {setQuery(e.target.value);setPage(1);}}
              placeholder="搜索题目或关键词，如 React、MySQL"/>
            {query ? <button className="icon" aria-label="清空搜索" onClick={()=>{setQuery("");setPage(1);search.current?.focus();}}><X size={17}/></button>
              : <kbd>/</kbd>}
          </div>
        </div>
      </section>

      {!modal && store.operationError && <p className="error" role="alert">{store.operationError}</p>}
      {temporary && <p className="hint">浏览器限制了存储，收藏只在当前页面生效。</p>}
      <div className="browse">
        <aside className="shelf">
          <h2>岗位方向</h2>
          <div className="role-strip">
          <div className="role-list" ref={directions} onScroll={event=>{
            const bar = event.currentTarget;
            setAtEnd(bar.scrollLeft + bar.clientWidth >= bar.scrollWidth - 3);
          }}>
            {[{id:"",label:"全部方向",icon:Layers}, ...roles].map(({id,label,icon:Icon}) =>
              <button key={id} aria-pressed={role === id} onClick={()=>{setRole(id);setPage(1);}}>
                <Icon size={18}/>{label}
                <span>{available ? id ? scoped.filter(q=>q.role===id).length : scoped.length : "—"}</span>
              </button>)}
          </div>
          <button type="button" className="icon more-roles" aria-label={atEnd ? "回到首个岗位" : "更多岗位方向"}
            onClick={()=>{
              const bar=directions.current!;
              bar.scrollTo({left:atEnd?0:bar.scrollLeft + bar.clientWidth*0.8});
            }}>{atEnd ? <ChevronLeft size={18}/> : <ChevronRight size={18}/>}</button>
          </div>
          <div className="shuffle">
            <button className="secondary" disabled={!results.length}
              onClick={()=>setModal(results[Math.floor(Math.random()*results.length)])}><Dices size={17}/>随机练一题</button>
          </div>
        </aside>
        <section className="index" aria-label="题目列表" tabIndex={-1} ref={list}>
          <div className="filters">
            <div className="tabs">{tabs.map(([key,label]) =>
              <button key={key} aria-pressed={phase===key} onClick={()=>{setPhase(key);setPage(1);}}>{label}</button>)}
            </div>
            <label className="select"><select aria-label="题目难度" value={level} onChange={e=>{setLevel(+e.target.value);setPage(1);}}>
              <option value={0}>全部难度</option>
              {Object.entries(levels).map(([k,l])=><option key={k} value={k}>{l}</option>)}
            </select><ChevronDown size={15}/></label>
            <button className="icon mobile-shuffle" aria-label="随机练一题" disabled={!results.length}
              onClick={()=>setModal(results[Math.floor(Math.random()*results.length)])}><Dices size={19}/></button>
          </div>
          <div className="sr-only" role="status">共 {results.length} 道题</div>
          {!bank ? <div className="empty"><LoaderCircle className="animate-spin"/>正在加载题库…</div> :
           !available ? <div className="empty"><p>题库连接失败，请检查服务后重试。</p>
             <button className="secondary" onClick={()=>{setBank(null);setRetry(r=>r+1);}}>重新加载</button></div> :
           !results.length ? <div className="empty">{bookmarks && !count ? <><Bookmark/><p>点题目旁的书签，就能在这里找到它。</p>
             <button className="secondary" onClick={()=>{resetFilters();setBookmarks(false);}}>浏览题库</button></> :
             <><Search/><p>没有符合条件的题目</p><button className="secondary" onClick={resetFilters}>清空筛选</button></>}</div> :
           <ol className="questions">{results.slice(start,start+pageSize).map(q=>{
             const dir = roles.find(r=>r.id===q.role);
             const Icon = dir?.icon || Braces;
             return <li key={q.id}>
               <button className="question" onClick={()=>{store.clearError(); setModal(q);}}>
                 <span className={"topic-icon r"+roles.findIndex(r=>r.id===q.role)}><Icon size={21}/></span>
                 <span className="question-copy"><strong>{q.text}</strong>
                   <span className="meta">{dir?.label || q.role}<i/>{topic(q)}</span>
                 </span>
                 <Level value={q.difficulty}/>
                 <ChevronRight className="row-next" size={18}/>
               </button>
               <button className="icon bookmark" aria-label={saved.has(q.id)?"取消收藏":"收藏题目"} aria-pressed={saved.has(q.id)} onClick={()=>save(q.id)}>
                 <Bookmark size={18} fill={saved.has(q.id)?"currentColor":"none"}/>
               </button>
             </li>;
           })}</ol>}
          {!!results.length && <div className="pager">
            <span>第 {start+1}–{Math.min(results.length,start+pageSize)} 题，共 {results.length} 题</span>
            <div><button className="icon" disabled={current===1} aria-label="上一页" onClick={()=>switchPage(current-1)}><ChevronLeft size={17}/></button>
              {Array.from({length:Math.min(pages,5)},(_,i)=>Math.max(1, Math.min(current-2,pages-4))+i).map(n=>
                <button key={n} aria-current={current===n?"page":undefined} onClick={()=>switchPage(n)}>{n}</button>)}
              <button className="icon" aria-label="下一页" disabled={current===pages} onClick={()=>switchPage(current+1)}><ChevronRight size={17}/></button>
            </div>
          </div>}
        </section>
      </div>
    </div>}

    {modal==="setup" && <SetupDialog onClose={()=>{store.clearError();setModal(null);}}/>}
    {modal==="help" && <Dialog title="使用指南" onClose={()=>setModal(null)}>
      <div className="help-text">
        <h3>练一道题</h3><p>搜索或筛选题目，点开即可练习。单题限时 10 分钟，无需上传简历。收藏的题号保存在当前浏览器。</p>
        <h3>模拟一场面试</h3><p>点击“模拟面试”，上传简历并选择时长和难度。现场可以切换文字和语音，暂停期间不计时。</p>
        <h3>查看复盘</h3><p>结束后可对照原回答、评分和参考要点，或导出报告。演示估分没有核实技术正确性。临时会话保留两小时。练习前在个人中心登录，生成的报告会自动保存，可随时复习错题或查看成长曲线。</p>
      </div>
    </Dialog>}
    {modal && typeof modal==="object" && <Dialog title="题目详情" busy={store.isLoading} onClose={()=>{store.clearError();setModal(null);}}>
      <div className="question-detail">
        <div className="detail-meta">{modal.role}<span>{phases[modal.phase]}</span><Level value={modal.difficulty}/></div>
        <h3>{modal.text}</h3>
        <div className="detail-meta">
          <button className="plain" onClick={()=>save(modal.id)}>{saved.has(modal.id)?<Check size={16}/>:<Bookmark size={16}/>}{saved.has(modal.id)?"已收藏":"收藏题目"}</button>
          {modal.url && <a href={modal.url} target="_blank" rel="noreferrer">{modal.url.startsWith("https://github.com/") ? "查看题源" : "查看参考资料"}<ExternalLink size={14}/></a>}
        </div>
        <p className="hint">单题限时 10 分钟，无需简历。作答后可查看参考要点。{profile && "报告将保存到个人中心。"}启用云模型时，回答会发给所配置的服务。</p>
        {store.operationError && <p role="alert" className="error">{store.operationError}</p>}
        <div className="dialog-actions">
          <button className="secondary" disabled={store.isLoading} onClick={()=>setup(modal.role)}>模拟该岗位面试</button>
          <button className="primary" disabled={store.isLoading} onClick={()=>void practise(modal)}>
            {store.isLoading ? <LoaderCircle className="animate-spin" size={18}/> : <>练习这道题<ArrowRight size={18}/></>}
          </button>
        </div>
      </div>
    </Dialog>}
  </main>;
}
