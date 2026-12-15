"use client";

import { useState } from "react";
import { ArrowRight, CalendarDays, Check, ChevronRight, Video } from "lucide-react";
import { useLearning, type Scheduled, type Training, type TrainingTask } from "@/stores/learning";
import { useInterviewStore } from "@/stores/interview";
import { SetupDialog } from "./SetupDialog";

export function dueLabel(row:Scheduled) {
  if (row.days_left < 0) return "已到期 "+(-row.days_left)+" 天";
  if (!row.days_left) return "今天复习";
  if (row.days_left === 1) return "明天复习";
  return row.due.slice(5).replace("-","/")+" 复习";
}

type Actions = {
  show:(sid:string,qid:string)=>void;
  edit:()=>void;
  retry:(id:string)=>void;
  browse:()=>void;
};

const types = {variant:"场景变式",related:"同类题",review:"到期复习",new:"岗位新题"};

export function TrainingPanel({plan,show,edit,retry,browse}:Actions & {plan:Training|null|undefined}) {
  const [simulate,setSimulate] = useState<Pick<TrainingTask,"practice_id"|"role"|"topic">|null>(null);
  const practice=useInterviewStore();
  const {reload,open}=useLearning();
  if (!plan) return <div className="empty"><p>暂时无法获取训练计划，已有报告仍可查看。</p>
    <button className="secondary" onClick={()=>void reload()}>重新加载</button></div>;
  const {tasks,completed,goal,reviews,areas} = plan;
  const achieved = completed >= goal;
  const due = reviews.filter(r=>r.days_left<=0).length;
  const [year,month,day]=plan.day.split("-").map(Number);

  function setup(task:Pick<TrainingTask,"practice_id"|"role"|"topic">) {
    practice.clearError();
    if (practice.position!==task.role) {
      practice.setPosition(task.role);
      practice.setJobDescription("");
    }
    setSimulate(task);
  }

  return <div className="training">
    <div className="training-day">
      <span><CalendarDays size={17}/><time dateTime={plan.day}>{year} 年 {month} 月 {day} 日</time></span>
      <strong>{achieved && <Check size={16}/>}已练 {completed} 题 · 目标 {goal} 题</strong>
    </div>
    <div className="day-track" role="progressbar" aria-label="今日训练进度" aria-valuenow={Math.min(completed,goal)}
      aria-valuemin={0} aria-valuemax={goal}>
      {Array.from({length:goal},(_,i)=><span key={i} className={i<completed?"filled":""}/>)}
    </div>
    <p className="hint">生成报告后计入进度，同一道题每天只计一次。每天北京时间零点更新。</p>

    {!!tasks.length && <ol className="daily-tasks">{tasks.map((task,index)=>
      <li key={task.practice_id}>
        <div className="daily-copy">
          <p><b>{types[task.kind]}</b><span>{task.topic}</span><span>{task.reason}</span></p>
          <h3>{task.title}</h3>
        </div>
        <div className="task-buttons">
          <button className={index===0?"primary":"secondary"} disabled={practice.isLoading}
            onClick={()=>retry(task.practice_id)}>开始练习<ArrowRight size={15}/></button>
          {task.kind==="variant" && <button className="plain" disabled={practice.isLoading}
            onClick={()=>setup(task)}><Video size={16}/>带入模拟</button>}
        </div>
      </li>)}</ol>}
    {achieved ? <div className="daily-empty"><h3>今天的训练目标已完成</h3>
        <p className="hint">已练习 {completed} 道不同的题。可以回看原答，或从错题本继续练习。</p>
        <button className="secondary" onClick={()=>open("history")}>回看练习记录</button>
      </div> : !tasks.length && <div className="daily-empty">
        <h3>{plan.role?"暂时没有匹配的新题":"选择一个目标岗位"}</h3>
        <p className="hint">{plan.role?"可以更换方向，或从题库中挑选感兴趣的题。":"设置目标岗位后，系统会优先推荐该方向的练习。"}</p>
        <button className="primary" onClick={edit}>{plan.role?"更换岗位":"设置目标岗位"}</button>
        <button className="plain" onClick={browse}>浏览题库</button>
      </div>}

    <section className="study-areas">
      <h3>重点复习</h3>
      {areas.length ? <>
        <p className="hint">按待复习题的最近一次模型评分识别薄弱点。演示估分不参与判断。</p>
        {areas.map(area=><div key={area.role+area.topic}>
          <button onClick={()=>show(area.sid,area.question_id)}>
          <span><strong>{area.topic}</strong><small>{area.role} · {area.count} 题待复习</small></span>
          <span className={area.low?"due-today":""}>{area.low ? area.low+" 题低于 3 分" : area.manual ? "手动加入" : "待巩固"}</span>
          <ChevronRight size={16}/>
          </button>
          {area.variant_id.startsWith("variant:") && !tasks.some(t=>t.practice_id===area.variant_id) &&
            <div className="extra-variant">
              <button className="plain" disabled={practice.isLoading} onClick={()=>retry(area.variant_id)}>练变式<ArrowRight size={15}/></button>
              <button className="plain" disabled={practice.isLoading}
                onClick={()=>setup({practice_id:area.variant_id,role:area.role,topic:area.topic})}><Video size={16}/>带入模拟</button>
            </div>}
        </div>)}
      </> : <p className="hint">模型逐题评分低于 3 分的题目会自动加入错题本。你也可以在复盘中手动添加。没有匹配知识点的追问仅安排原题复习。</p>}
    </section>
    {!!plan.skills?.length && <section className="topic-progress">
      <h3>主题掌握情况</h3>
      <p className="hint">每个主题取最近 5 道不同题目的最新正式首答分，优先展示需要巩固的主题。演示估分不计入。</p>
      <ul>{plan.skills.slice(0,6).map(skill=><li key={skill.id}>
        <div><strong>{skill.topic}</strong><small>{skill.count} 道题 · {skill.level}</small></div>
        <meter min="0" max="5" value={skill.mean} aria-label={skill.topic+"平均分"}/>
        <b>{skill.mean.toFixed(1)} / 5</b>
      </li>)}</ul>
    </section>}
    <section className="upcoming">
      <div><h3>复习日程{due>0?" · "+due+" 题到期":""}</h3>
        <button className="plain" onClick={()=>open("mistakes")}>查看错题本<ChevronRight size={15}/></button></div>
      {!!reviews.length && <ol>{reviews.slice(0,4).map(r=>
        <li key={r.practice_id}><span className={r.days_left<=0?"due-today":""}>{dueLabel(r)}</span>
          <button disabled={practice.isLoading} onClick={()=>retry(r.practice_id)} aria-label={"重练 "+r.title}>
            <span>{r.title}</span><ChevronRight size={15}/></button></li>)}</ol>}
      <p className="hint">待复习题按 1、3、7、14、30 天的间隔安排。再次出现低分会重新计时，标为掌握后停止提醒。</p>
    </section>
    {simulate && <SetupDialog variant={simulate} onClose={()=>{practice.clearError();setSimulate(null);}}/>}
  </div>;
}
