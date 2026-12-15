"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowUp, AudioLines, ChartNoAxesCombined, Check, Clock3, Keyboard,
  LoaderCircle, LogOut, Mic, Pause, Play, Square, UserRound, Volume2, X } from "lucide-react";
import { Brand, Dialog } from "./PracticeUI";
import { useVoiceAnswer } from "./useVoiceAnswer";
import { useInterviewStore, type Phase } from "@/stores/interview";

const PHASES: Array<{ key: Phase; label: string; note: string }> = [
  { key: "introduction", label: "自我介绍", note: "经历与角色" },
  { key: "project_deep_dive", label: "项目深挖", note: "决策与结果" },
  { key: "tech_foundation", label: "专业基础", note: "原理与判断" },
  { key: "q_and_a", label: "候选人反问", note: "双向选择" },
];

const SKILL_LABELS: Record<string, string> = {
  javascript: "JavaScript",
  python: "Python",
  java: "Java",
  golang: "Go",
  database: "数据库",
  system_design: "系统设计",
  coding: "编码能力",
  networking: "网络",
  os: "操作系统",
  cloud: "云与部署",
  communication: "表达沟通",
  project_experience: "项目经验",
  machine_learning: "机器学习",
  rag: "检索增强生成",
  product: "产品能力",
  ai_product: "AI 产品",
  technical: "专业基础",
  data_analysis: "数据分析",
};

function formatTime(seconds: number) {
  const safe = Math.max(0, seconds);
  return `${Math.floor(safe / 60).toString().padStart(2, "0")}:${(safe % 60).toString().padStart(2, "0")}`;
}

export function InterviewScreen() {
  const store = useInterviewStore();
  const { session, progress, restoreSession } = store;
  const transcriptRef = useRef<HTMLDivElement>(null);
  const followLatestRef = useRef(true);
  const voice = useVoiceAnswer();
  const [clock, setClock] = useState({ revision: -1, seconds: 0, base: 0 });
  const elapsed = clock.revision === session?.revision && clock.base === session?.elapsed_seconds
    ? clock.seconds : (session?.elapsed_seconds ?? 0);
  const [showEndConfirm, setShowEndConfirm] = useState(false);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);

  const scrollToLatest = useCallback((behavior: ScrollBehavior = "smooth") => {
    const transcript = transcriptRef.current;
    if (!transcript) return;
    followLatestRef.current = true;
    setShowJumpToLatest(false);
    transcript.scrollTo({ top: transcript.scrollHeight, behavior });
  }, []);

  const handleTranscriptScroll = useCallback(() => {
    const transcript = transcriptRef.current;
    if (!transcript) return;
    const isNearBottom = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 96;
    followLatestRef.current = isNearBottom;
    setShowJumpToLatest(!isNearBottom);
  }, []);

  useEffect(() => {
    if (!session || session.status !== "live") return;
    const started = Date.now();
    const total = session.duration_minutes * 60;
    const sync = () => void restoreSession();
    let nextSync = Math.min(session.elapsed_seconds + 30, total);
    const timer = window.setInterval(() => {
      const seconds = session.elapsed_seconds + Math.floor((Date.now() - started) / 1000);
      setClock({ revision: session.revision, base: session.elapsed_seconds, seconds: Math.min(total, seconds) });
      if (seconds >= nextSync) {
        nextSync = seconds >= total ? seconds + 5 : Math.min(seconds + 30, total);
        sync();
      }
    }, 1000);
    window.addEventListener("focus", sync);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", sync);
    };
  }, [session, restoreSession]);

  useEffect(() => {
    if (followLatestRef.current) {
      scrollToLatest("instant");
    }
  }, [session?.transcript, store.isLoading, scrollToLatest]);

  const currentPhase = session?.current_phase || "introduction";
  const phaseInfo = PHASES.find((phase) => phase.key === currentPhase) || PHASES[0];
  const coverage = Math.min(100, Math.max(0, progress?.coverage_pct || 0));
  const durationMinutes = session?.duration_minutes || progress?.duration_minutes || 25;
  const remainingSeconds = Math.max(0, durationMinutes * 60 - elapsed);
  const interviewEnded = session?.status === "post";
  const skills = useMemo(
    () => Object.entries(progress?.skills || {}).sort(([, a], [, b]) => (b.coverage || 0) - (a.coverage || 0)),
    [progress?.skills],
  );

  const send = () => {
    const answer = store.textInput.trim();
    if (!answer || store.isLoading || store.isRecording) return;
    voice.cancel();
    followLatestRef.current = true;
    void store.sendMessage(answer);
  };

  const switchMode = () => {
    voice.cancel();
    voice.setNotice("");
    store.toggleVoiceMode();
  };

  const confirmEnd = () => {
    voice.cancel();
    setShowEndConfirm(true);
  };

  const finish = () => {
    voice.cancel();
    if (!session?.answered_questions) return store.resetInterview();
    setShowEndConfirm(false);
    void store.finishInterview().catch(() => undefined);
  };

  if (!session) return null;
  const single = !!session.focus_question_id;
  const paused = session.status === "paused";
  const active = PHASES.findIndex(p=>p.key===currentPhase);
  const error = store.operationError || voice.notice;
  const currentName = single ? (session.focus_question_id.startsWith("variant:") ? "变式练习" : "单题练习") : phaseInfo.label;
  const status = interviewEnded ? "已结束" : paused ? "已暂停" : store.isLoading ? "思考中" :
    store.isRecording ? (voice.listening ? "正在听" : "准备录音") :
    voice.playing ? "播报中" : store.voiceMode && store.textInput ? "待确认" : "请作答";
  const followUp = progress?.follow_up_index || 0;
  return <main className="studio">
    <header className="site-header"><div className="wrap head-inner">
      <Brand/>
      <div className="room-job">{session.target_position || "模拟面试"}</div>
      <div className="head-actions">
        <div className="clock" role="timer" aria-label="面试剩余时间"><Clock3 size={17}/>{formatTime(remainingSeconds)}</div>
        {!interviewEnded && <button type="button" disabled={store.isLoading} className="plain"
          aria-label={paused?"继续面试":"暂停面试"} onClick={() => {
            voice.cancel();
            if (paused) void store.resumeInterview(); else void store.pauseInterview();
          }}>{paused?<Play size={17}/>:<Pause size={17}/>}<span>{paused?"继续":"暂停"}</span></button>}
        <button className="plain end" aria-label={interviewEnded?"退出面试":"结束面试"} disabled={store.isLoading} onClick={confirmEnd}><LogOut size={17}/><span>{interviewEnded?"退出":"结束"}</span></button>
      </div>
    </div></header>
    <div className="wrap room-grid">
      <section className="conversation">
        <div className="room-title">
          <h1>{currentName}</h1>
          {!single && !interviewEnded && <span className="turn-label">
            第 {progress?.main_question_number || session.answered_questions + 1} 题
            {followUp > 0 && <b> · 追问 {followUp}</b>}
          </span>}
          <span className="live-state" role="status">{status}</span>
        </div>
        {(session.resume_warnings || []).map(note=><p className="warning" key={note}>{note}</p>)}
        {error && <div className="warning" role="alert">{error}<button className="icon" aria-label="关闭提示" onClick={()=>{store.clearError();voice.setNotice("");}}><X size={16}/></button></div>}
        {paused ? <div className="resting">
          <Pause size={30}/><h2>面试已暂停</h2><p>倒计时已停止，你可以整理思路后继续。</p>
          <button className="primary" disabled={store.isLoading} onClick={()=>void store.resumeInterview()}><Play size={17}/>继续面试</button>
        </div> : <>
          <div className="scroll-space">
            <div className="chat" role="log" aria-label="面试对话" ref={transcriptRef} onScroll={handleTranscriptScroll}>
              {session.transcript.map((t,i) => t.role==="system" ?
                <p key={i} className="system-message">{t.content}</p> :
                <article key={i} className={t.role}>
                  <div className="speaker">{t.role==="candidate" ? <>我的回答<UserRound size={16}/></> :
                    <><AudioLines size={18}/>AI 面试官</>}</div>
                  <p>{t.content}</p>
                </article>)}
              {store.isLoading && <p className="processing"><LoaderCircle className="animate-spin" size={17}/>{interviewEnded?"正在整理复盘报告":"正在处理…"}</p>}
            </div>
            {showJumpToLatest && <button className="latest secondary" onClick={()=>scrollToLatest()}><ArrowDown size={16}/>回到最新消息</button>}
          </div>
          <footer className="compose">
            {interviewEnded ? <button className="primary wide" onClick={finish} disabled={store.isLoading}><ChartNoAxesCombined size={18}/>
              {session.answered_questions?"生成复盘报告":"返回题库"}</button> :
              <>
                <div className="toolbar">
                  <button className={store.voiceMode?"plain active":"plain"} disabled={store.isLoading} onClick={switchMode} aria-label={store.voiceMode?"切换文字回答":"切换语音回答"}>
                    {store.voiceMode?<><Keyboard size={17}/>切换文字</>:<><Mic size={17}/>切换语音</>}</button>
                  <button className="plain" disabled={store.isRecording || store.isLoading} onClick={voice.replay}><Volume2 size={17}/>重听题目</button>
                  {store.voiceMode && voice.supported && <button className={"secondary"+(store.isRecording?" end":"")} disabled={store.isLoading}
                    onClick={store.isRecording ? voice.stop : voice.record}>{store.isRecording ? <Square size={14}/> : <Mic size={16}/>}
                    {store.isRecording?"停止录音":store.textInput?"重新录制":"开始录音"}</button>}
                </div>
                {store.voiceMode && <p role="status" className="hint">{!voice.supported?"当前浏览器不支持录音，可直接输入回答。":
                  store.isRecording?(voice.listening?"停止录音后可修改转写内容。":"请允许浏览器使用麦克风。"):store.textInput?"确认内容后发送，重录会替换草稿。":"转写后可编辑，确认后再发送。"}</p>}
                <div className="editor">
                  <textarea aria-label="输入回答" value={store.textInput} disabled={store.isLoading || store.isRecording}
                    maxLength={8000} rows={3} onChange={e=>store.setTextInput(e.target.value)}
                    onKeyDown={e=>{if (e.key==="Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode!==229) {
                      e.preventDefault(); send();
                    }}} placeholder={store.voiceMode?"这里会显示转写内容，也可以直接输入":"输入你的回答…"}/>
                  <div><small>Enter 发送，Shift + Enter 换行</small>
                    <button type="button" disabled={store.isLoading || store.isRecording || !store.textInput.trim()} onClick={send} className="primary" aria-label="发送回答">
                      发送<ArrowUp size={17}/>
                    </button>
                  </div>
                </div>
              </>}
          </footer>
        </>}
      </section>
      <aside className="room-info">
        <h2>{single?"本题信息":"面试进度"}</h2>
        {single?<p className="room-instruction">{phaseInfo.label} · {session.target_position}<br/>请独立回答，提交后可查看题目要点与练习建议。</p>:
          <ol className="sequence">{PHASES.map((p,i)=><li key={p.key} aria-current={i===active?"step":undefined} className={i<active?"done":""}>
            <b>{i<active?<Check size={14}/>:i+1}</b>{p.label}</li>)}</ol>}
        <div className="metrics"><span>已回答<b>{session.answered_questions} 轮</b></span>
          <span>当前难度<b>{({2:"基础",3:"标准",4:"挑战"} as Record<number,string>)[progress?.current_difficulty || 3] || "自适应"}</b></span>
          <span>已用时间<b>{formatTime(elapsed)}</b></span>
        </div>
        {!single && <div className="topics">
          {progress?.practice_topic && <p className="hint">当前主题 · {progress.practice_topic}</p>}
          <h2>技能覆盖 <span>{coverage}%</span></h2>
          <progress value={coverage} max={100} aria-label="技能覆盖进度"/>
          {skills.map(([name,skill])=><div key={name}>{SKILL_LABELS[name] || name}<span>{skill.coverage ? "已练习" : "待考察"}</span></div>)}
        </div>}
      </aside>
    </div>
    {showEndConfirm && <Dialog title={interviewEnded?"返回题库？":"结束本次练习？"} onClose={()=>setShowEndConfirm(false)}>
      <p>{interviewEnded?"退出后将无法从本标签页继续生成报告。":session.answered_questions?"已提交的回答会生成复盘报告，未发送的草稿不会计入。":"尚未提交回答，退出后不会生成报告。"}</p>
      <div className="dialog-actions"><button className="secondary" onClick={()=>setShowEndConfirm(false)}>取消</button>
        <button className="primary" onClick={interviewEnded?store.resetInterview:finish}>{interviewEnded || !session.answered_questions?"退出练习":"结束并生成报告"}</button>
      </div>
    </Dialog>}
  </main>;
}
