"use client";

import { useEffect, useRef } from "react";
import { ArrowLeft, ArrowRight, BookPlus, BookOpenCheck, ChevronDown, Download, ExternalLink, Lightbulb, RotateCcw } from "lucide-react";
import { useInterviewStore, type AnswerRecord, type CompetencyDimension } from "@/stores/interview";
import { useLearning, type Archive } from "@/stores/learning";
import { Brand, phases } from "./PracticeUI";

export const dimensions: Record<CompetencyDimension, string> = {
  tech_depth:"专业基础",project_experience:"项目经验",communication:"表达沟通",role_fit:"岗位匹配",
};
const criteria: Record<string,string> = {
  correctness:"正确性",depth:"深度",reasoning:"推理",communication:"表达",practicality:"实践",
};

function AnswerText({record}: {record: AnswerRecord}) {
  // Backend offsets are Unicode code points. Merge overlapping citations before rendering.
  const chars = Array.from(record.candidate_answer || record.answer_summary || "未记录");
  const spans: {start:number; end:number}[] = [];
  for (const span of [...(record.evidence_spans || [])].sort((a,b)=>a.start-b.start)) {
    if (span.start < 0 || span.end > chars.length || span.end <= span.start) continue;
    const last = spans.at(-1);
    if (last && span.start < last.end) last.end = Math.max(last.end, span.end);
    else spans.push({...span});
  }
  return <>
    <p className="answer-text">{spans.map(({start,end},i)=><span key={start}>
      {chars.slice(spans[i-1]?.end ?? 0,start).join("")}
      <mark tabIndex={-1} data-start={start} data-end={end}>{chars.slice(start,end).join("")}</mark>
    </span>)}{chars.slice(spans.at(-1)?.end ?? 0).join("")}</p>
    {record.corrected_by && <p className="hint">后续回答已更正这里的说法，原话保留供对照。</p>}
    {record.pending_clarification && <p className="hint">统计口径待确认。</p>}
  </>;
}

function AnswerReview({record, index, single, sid, focus, retry}: {
  record: AnswerRecord; index: number; single: boolean; sid?: string; focus: boolean; retry:(id:string)=>Promise<void>;
}) {
  const {mark, overview, busy} = useLearning();
  const note = overview?.mistakes.find(m=>m.practice_id===record.practice_id);
  const loading = useInterviewStore(s=>s.isLoading);
  const guide = record.review;
  const previous = record.previous;
  const followUps = record.follow_ups || [];
  const practiceId = (sid && record.practice_id) || record.bank_id;
  return <details className="review-item" id={"answer-"+record.question_id} open={single || focus}>
    <summary>
      <span className="q-number">{String(index+1).padStart(2,"0")}</span>
      <span className="review-question"><strong>{record.question_text}</strong>
        <small>{record.phase ? phases[record.phase] : dimensions[record.dimension]}
          {record.bank_id?.startsWith("variant:") && " · 场景变式"}{record.topic && " · "+record.topic}{followUps.length > 0 && ` · ${followUps.length} 次追问 · 首答评分`}{record.is_estimate && " · 演示估分"}</small></span>
      <span className="review-score">{record.draft_score ?? "—"}<small>/5</small></span>
      <ChevronDown size={18}/>
    </summary>
    <div className="review-body">
      {previous && <>
        <h4>同题对比</h4>
        <p className="hint">上次作答于 {new Date(previous.completed_at).toLocaleString("zh-CN")}
          {previous.score != null ? " · 逐题评分 "+previous.score+" → "+record.draft_score+" 分" :
            " · 涉及演示估分或评分条件不同，仅对照回答内容。"}</p>
        <blockquote className="answer-text">{previous.answer}</blockquote>
        {previous.gap && <p>上次建议补充的内容为「{previous.gap}」</p>}
      </>}
      <h4>{previous ? "本次回答" : "你的回答"}</h4>
      <AnswerText record={record}/>
      {!!previous?.new_evidence.length && <><h4>上次回答中没有的原话</h4>
        {previous.new_evidence.map(quote=><blockquote key={quote}>“{quote}”</blockquote>)}</>}
      {record.evidence?.length && !record.evidence_spans?.length && !previous?.new_evidence.length ? <>
        <h4>回答中的依据</h4>
        {record.evidence.map(quote=><blockquote key={quote}>“{quote}”</blockquote>)}
      </> : null}
      {record.gap && <><h4>建议补充</h4><p>{record.gap}</p></>}
      {followUps.map(child=><section className="follow-up" key={child.question_id}>
        <h4><span>追问 {child.follow_up_index}</span>{child.question_text}</h4>
        <AnswerText record={child}/>
        {child.gap && <p className="follow-advice">建议补充 · {child.gap}</p>}
        {child.is_estimate && <p className="hint">本轮仅保留作答记录。</p>}
      </section>)}
      {record.mastery && <section className="follow-up">
        <h4>综合掌握度 · {record.mastery.state==="review" ? "待核对" : record.mastery.score+" / 5"}</h4>
        <p>{record.mastery.state==="review" ? "回答存在更正、冲突或待辨析的错误，请对照原话复核。"
          : record.mastery.confirmed ? `追问中有 ${record.mastery.confirmed} 次补充了可核验的新依据。`
          : "暂未确认追问补充了新的独立依据。"}</p>
        <p className="hint">仅供练习参考。正式成绩和错题收录仍以首答为准。</p>
      </section>}
      {guide && <>
        <h4>{guide.specific ? "本题参考要点" : "回答思路"}</h4>
        <ul>{guide.points.map(point=><li key={point}>{point}</li>)}</ul>
        <p className="probe"><Lightbulb size={17}/>{guide.follow_up}</p>
        <h4>{followUps.length ? "首答评分" : "逐题评分"}{record.is_estimate ? "（演示）" : ""}</h4>
        <div className="criteria">
          {Object.entries(guide.criteria).map(([key,w])=><span key={key}>
            {criteria[key] || key} <b>{record.sub_scores?.[key] ?? "—"}/4</b> · {w}%
          </span>)}
        </div>
        <p className="hint">分项加权后加 1，四舍五入到 5 分制。{record.prompt_version==="turn-v3.1" && "临界分数会结合核心要点和错误证据校准。"}{record.is_estimate && "该估分未验证技术正确性。"}</p>
      </>}
      {!guide && <p className="hint">{record.notes}</p>}
      <div className="note-options no-print">
      {!single && practiceId && <button className="secondary review-add" disabled={loading||busy}
        onClick={()=>void retry(practiceId)}><RotateCcw size={15}/>重答本题</button>}
      {sid && overview && <button className="secondary review-add no-print" disabled={busy}
        onClick={()=>void mark(sid,record.question_id,note?.state==="pending"?"mastered":"pending")}>
        {note?.state==="pending" ? <><BookOpenCheck size={16}/>已在错题本 · 标为掌握</> :
          <><BookPlus size={16}/>{note ? "重新加入待复习" : "加入错题本"}</>}
      </button>}
      </div>
      {record.source_url && <a href={record.source_url} target="_blank" rel="noreferrer" className="source-link">
        {record.source_url.startsWith("https://github.com/") ? "查看 GitHub 题源" : "查看参考资料"} <ExternalLink size={14}/></a>}
    </div>
  </details>;
}

export function ReportScreen({archive, onBack, focusId}: {
  archive?: Archive; onBack?: () => void; focusId?: string;
} = {}) {
  const store = useInterviewStore();
  const {resetInterview} = store;
  const session = archive || store.session;
  const learning = useLearning();
  const saved = !!archive || store.session?.archive_status === "saved";
  const sid = saved ? session?.session_id : undefined;
  const {reload,profile} = learning;
  useEffect(()=>{
    if (sid && profile) void reload();
  },[sid,profile,reload]);
  useEffect(()=>{
    const el = focusId ? document.getElementById("answer-"+focusId) : null;
    if (el) el.querySelector("summary")?.focus();
    else window.scrollTo(0,0);
  },[focusId]);
  const Root = archive ? "div" : "main";
  const reviews = useRef<HTMLElement>(null);
  if (!session?.scorecard) return null;
  const card = session.scorecard;
  const single = !!session.focus_question_id;
  const records = session.answer_records;
  const dims = card.dimension_scores;
  const missing = card.missing ?? [];
  const weight = dims.reduce((sum,row)=>sum+(card.weights?.[row.dimension] || 0),0);
  const jump = (id: string, start?: number) => {
    const item = document.getElementById("answer-"+id) as HTMLDetailsElement | null;
    if (item) {
      item.open = true;
      const mark = start == null ? null : Array.from(item.querySelectorAll<HTMLElement>(".review-body > .answer-text mark"))
        .find(el=>Number(el.dataset.start)<=start && Number(el.dataset.end)>start);
      const target = mark || item.querySelector("summary");
      target?.scrollIntoView({block:mark ? "center" : "start"});
      target?.focus({preventScroll:true});
    }
  };
  const print = () => {
    const closed = Array.from(reviews.current?.querySelectorAll<HTMLDetailsElement>("details:not([open])") || []);
    closed.forEach(el=>{el.open=true;});
    window.addEventListener("afterprint",()=>closed.forEach(el=>{el.open=false;}),{once:true});
    window.print();
  };
  async function retry(id = session?.focus_question_id) {
    if (!id || store.isLoading) return;
    const previous = store.session;
    try {
      await store.createSession(undefined,id);
      await store.startInterview();
    } catch {
      store.setSession(previous);
    }
  }
  return <Root className={archive ? "report archived" : "report"}>
    <header className="site-header"><div className="wrap head-inner">
      <Brand/>
      <div className="head-actions no-print">
        <button className="plain" onClick={print}><Download size={17}/>导出报告</button>
        <button className="primary" disabled={store.isLoading} onClick={onBack || resetInterview}><ArrowLeft size={16}/>{archive ? "返回个人中心" : "返回题库"}</button>
      </div>
    </div></header>
    <div className="wrap report-page">
      <div className="archive-info no-print">
        {archive ? <span>{new Date(archive.completed_at).toLocaleString("zh-CN")} · 历史复盘</span> :
        saved ? <><span>报告已保存到个人中心</span>
          <button className="plain" onClick={()=>{ resetInterview(); learning.open("history"); }}>查看练习记录<ArrowRight size={15}/></button>
          <button className="plain" onClick={()=>{resetInterview();learning.open("training");}}>今日训练<ArrowRight size={15}/></button></> :
        store.session?.archive_status === "pending" ? <><span>暂时无法保存，请在会话过期前重试。</span>
          <button className="plain" disabled={store.isLoading} onClick={()=>void store.finishInterview()}>重新保存</button></> :
        <span>{store.session?.archive_status === "removed" ? "这份报告已从历史记录中删除。" : "本次为游客练习，报告仅在临时会话中保留。登录后开始的新练习会自动保存。"}</span>}
      </div>
      {sid && learning.error && <p role="alert" className="error">{learning.error}
        <button className="plain" onClick={()=>void reload()}>重新加载</button></p>}
      <div className="summary">
        <div>
          <h1>{card.readiness || (card.is_estimate?"练习记录":"面试复盘")}</h1>
          <p>{card.readiness_note || "请结合每道题的作答记录复盘。"}</p>
          <div className="session-info">
            <span>{session.target_position || card.role || "模拟面试"}</span>
            <span>{records.length} 道题</span>
            <span>用时 {Math.floor(session.elapsed_seconds/60)} 分 {session.elapsed_seconds%60} 秒</span>
          </div>
        </div>
        <div className="report-score">
          <span>{card.is_estimate?"演示估分":single?"本题得分":"加权得分"}</span>
          <div>{card.overall_score?.toFixed(1) ?? "—"}<small> / 5</small></div>
        </div>
      </div>
      {store.operationError && <p className="error" role="alert">{store.operationError}</p>}
      <div className="report-grid">
        <div>
          {card.improvement_plan && <div className="next-step">
            <h2><Lightbulb size={19}/>下一步练习</h2>
            <p>{card.improvement_plan}</p>
          </div>}
          <section className="reviews" ref={reviews}>
            <h2>逐题复盘</h2>
            {records.some(r=>r.follow_ups?.length) && <p className="hint review-note">
              按首答评分，追问只提供补充反馈。高亮部分是评分引用的原话。
            </p>}
            {records.map((record,i)=><AnswerReview key={record.question_id || i} record={record} index={i} single={single} sid={sid} retry={retry} focus={record.question_id===focusId}/>)}
          </section>
        </div>
        <aside className="breakdown">
          <h2>{single ? "本题评估" : "岗位评分"}</h2>
          {!single && <p className="hint">{card.role} · 已评估 {dims.length} / 4 项</p>}
          {dims.map(row=>{
            const idx = records.findIndex(r=>r.question_id===row.question_id);
            const w = card.weights?.[row.dimension];
            return <article key={row.dimension}>
              <h3>{dimensions[row.dimension]}{!single && !!w && <small>权重 {w}%</small>}<span>{row.score} / 5</span></h3>
              <progress max={5} value={row.score} aria-label={dimensions[row.dimension]}/>
              <p>{row.comment}</p>
              {row.requirement && <p>岗位要求「{row.requirement}」</p>}
              {row.quote && <blockquote>“{row.quote}”</blockquote>}
              {idx>=0 && <button className="plain no-print" onClick={()=>jump(row.question_id,row.span?.start)}>查看第 {idx+1} 题依据<ArrowRight size={14}/></button>}
            </article>;
          })}
          {!single && missing.length>0 && <p className="hint missing">{missing.map(d=>dimensions[d]).join("、")}证据不足，未计入总分。</p>}
          {!single && !!weight && <p className="hint">各维度得分乘以岗位权重后相加，再除以已评估项的总权重 {weight}%。</p>}
          <p className="hint source-note">{card.fallback_reason || card.model}{card.rules_version && " · 规则 "+card.rules_version}</p>
          {single && <button className="primary wide no-print" disabled={store.isLoading} onClick={()=>void retry()}><RotateCcw size={16}/>再练本题</button>}
        </aside>
      </div>
    </div>
  </Root>;
}
