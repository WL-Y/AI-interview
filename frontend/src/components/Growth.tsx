import { useState, useSyncExternalStore } from "react";
import { ChevronRight } from "lucide-react";
import type { CompetencyDimension } from "@/stores/interview";
import type { Summary } from "@/stores/learning";
import { dimensions } from "./ReportScreen";

type Metric = CompetencyDimension | "score";

function subscribe(onChange: () => void) {
  const query = window.matchMedia("(max-width: 600px)");
  query.addEventListener("change",onChange);
  return () => query.removeEventListener("change",onChange);
}

export function dateOf(iso: string, short = false) {
  return new Date(iso).toLocaleString("zh-CN", short ?
    {month:"numeric", day:"numeric"} : {year:"numeric", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit"});
}

export function Growth({history, show}: {
  history: Summary[]; show: (sid: string) => void;
}) {
  const compact = useSyncExternalStore(subscribe,()=>window.matchMedia("(max-width: 600px)").matches,()=>false);
  const [metric,setMetric] = useState<Metric>("score");
  const [group,setGroup] = useState("");
  const [picked,setPicked] = useState("");
  const groups = new Map<string, string>();
  const label = (r: Summary) => [r.role,r.focus_question_id ? "单题" : "模拟面试",r.is_estimate ? "演示估分" : "模型评分"].join(" · ");
  const groupId = (r: Summary) => [label(r),r.rules_version,r.model,r.prompt_version,
    r.difficulty,r.focus_question_id ? "" : r.duration_minutes && r.duration_minutes+" 分钟"].filter(Boolean).join(" · ");
  for (const r of history) groups.set(groupId(r),label(r));
  const groupKey = groups.has(group) ? group : Array.from(groups.keys())[0];
  const groupRows = history.filter(r => groupId(r) === groupKey);
  const valid = groupRows.flatMap(row=>{
    const score = metric === "score" ? row.score : row.dimensions[metric];
    return score == null ? [] : [{row,score}];
  });
  const points = valid.slice(0, compact ? 6 : 12).reverse();
  const sequence = (i: number) => valid.length - points.length + i + 1;
  const sameDay = points.length > 1 && new Set(points.map(p=>new Date(p.row.completed_at).toDateString())).size === 1;
  const selected = points.find(p=>p.row.session_id===picked) || points.at(-1);
  const x = (i: number) => points.length===1 ? 50 : 100*i/(points.length-1);
  const y = (score: number) => (5-score)*25;
  const path = points.map(({score},i)=>x(i)+","+y(score)).join(" ");
  return <div className="growth">
    <div className="growth-picker">
      <label>练习范围<select value={groupKey} onChange={e=>{setGroup(e.target.value);setPicked("");}}>
        {Array.from(groups,([id,name])=><option key={id} value={id}>{Array.from(groups.values()).filter(n=>n===name).length>1 ? id : name}</option>)}
      </select></label>
      <label>能力维度<select value={metric} onChange={e=>{setMetric(e.target.value as Metric);setPicked("");}}>
        <option value="score">综合得分</option>
        {Object.entries(dimensions).map(([key,name])=><option key={key} value={key}>{name}</option>)}
      </select></label>
    </div>
    {selected ? <>
      <div className="trend-caption"><h3>{metric === "score"?"综合得分":dimensions[metric]}趋势</h3>
        <span>最近 {points.length} 次有效评分 · 5 分制</span></div>
      <div className="plot" role="group" aria-label="按完成顺序排列的评分，选择数据点可查看当次报告">
        {[1,2,3,4,5].map(n=><div className="gridline" key={n} style={{top:y(n)+"%"}}><span>{n}</span></div>)}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <polyline points={path} fill="none" stroke="currentColor" strokeWidth="2.4" vectorEffect="non-scaling-stroke" strokeLinejoin="round"/>
        </svg>
        {points.map(({row,score},i)=><div className="sample" key={row.session_id} style={{left:x(i)+"%"}}>
          <button aria-label={dateOf(row.completed_at)+"，"+score+" 分，第 "+sequence(i)+" 次"} style={{top:y(score)+"%"}}
            aria-pressed={row===selected.row} onClick={()=>setPicked(row.session_id)}/>
          {(points.length<5 || i===0 || i===points.length-1 || i===Math.floor(points.length/2)) &&
            <span>{sameDay ? "第 "+sequence(i)+" 次" : dateOf(row.completed_at,true)}</span>}
        </div>)}
      </div>
      <button className="selected-practice" onClick={()=>show(selected.row.session_id)}>
        <span><small>{dateOf(selected.row.completed_at)} · {selected.row.is_estimate?"演示估分":"模型评分"}</small>
          <strong>{selected.row.title}</strong></span><b>{selected.score.toFixed(1)} 分</b><ChevronRight size={17}/>
      </button>
      {points.length===1 && <p className="hint">再完成一次同岗位、同练习方式的有效评分，就能看到连线。</p>}
    </> : <p className="no-score">这个范围内还没有该项评分。可以切换能力维度或练习范围。</p>}
    <p className="hint">仅比较同岗位、同练习方式、同评分来源和规则版本的记录。缺少评分的场次会跳过。
      {groupRows[0]?.is_estimate && "演示估分未验证技术正确性，请对照作答内容复盘。"}</p>
  </div>;
}
