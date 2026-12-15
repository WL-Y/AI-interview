import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, CloudUpload, FileText, Keyboard, LoaderCircle, Mic, X } from "lucide-react";
import { useInterviewStore, type InterviewDifficulty, type InterviewDuration } from "@/stores/interview";
import { Dialog } from "./PracticeUI";

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const ALLOWED_EXTENSIONS = ["pdf", "docx", "txt"];
const DIFFICULTIES: Array<{ value: InterviewDifficulty; label: string; note: string }> = [
  { value: "warmup", label: "热身", note: "从基础题开始" },
  { value: "standard", label: "标准", note: "从中等难度开始" },
  { value: "challenge", label: "挑战", note: "从较难题开始" },
];
const STYLES = [
  { value: "professional", label: "专业型", note: "简洁、直接地提问" },
  { value: "guided", label: "引导型", note: "从具体细节切入" },
  { value: "challenging", label: "挑战型", note: "用更直接的语气追问" },
] as const;
const DURATIONS: InterviewDuration[] = [15, 25, 40];
export const ROLE_TEMPLATES = [
  {
    label: "Java 后端",
    position: "Java 后端工程师",
    jobDescription:
      "负责核心业务服务的设计、开发与性能优化；熟悉 Java、Spring Boot、MySQL、Redis 及常见消息队列；具备 2 年以上后端开发经验，能够参与系统设计、线上排障与高并发场景优化。",
  },
  {
    label: "前端开发",
    position: "前端开发工程师",
    jobDescription:
      "负责 Web 产品的前端架构与业务功能开发；熟悉 React、TypeScript、现代工程化工具及性能优化；具备复杂交互实现、接口协作和组件设计经验，关注可访问性与用户体验。",
  },
  {
    label: "算法工程",
    position: "算法工程师",
    jobDescription:
      "负责机器学习模型的训练、评估与落地；熟悉 Python、PyTorch、数据处理及常用深度学习算法；具备目标检测或自然语言处理项目经验，能够分析指标、优化效果并完成部署推理。",
  },
  {
    label: "AI 产品",
    position: "AI 产品经理",
    jobDescription:
      "负责 AI 产品需求分析、方案设计与迭代推进；理解大模型能力边界、数据闭环与效果评估方法；具备跨团队协作和项目落地经验，能够将业务目标拆解为清晰的产品指标。",
  },
] as const;

function validateResume(file: File): string | null {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!ALLOWED_EXTENSIONS.includes(extension)) return "仅支持 PDF、DOCX、TXT 格式";
  if (file.size > MAX_FILE_BYTES) return "简历文件不能超过 5 MB";
  if (file.size === 0) return "文件为空，请重新选择";
  return null;
}

export function SetupDialog({onClose, variant}: {
  onClose: () => void; variant?: {practice_id:string; topic:string; role:string};
}) {
  const [include,setInclude] = useState(!!variant);
  const [stylesEnabled, setStylesEnabled] = useState(false);
  useEffect(()=>{
    const controller = new AbortController();
    fetch("/api/interview/options", {signal:controller.signal, cache:"no-store"})
      .then(response=>response.ok ? response.json() : null)
      .then(options=>{ if (!controller.signal.aborted) setStylesEnabled(!!options?.styles_enabled); })
      .catch(()=>{}); // The standard interview still works on older servers.
    return ()=>controller.abort();
  },[]);
  const store = useInterviewStore();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const jdSignals = [
    {
      label: "职责边界",
      note: "说明主要负责什么",
      complete: /负责|职责|参与|承担|主导/.test(store.jobDescription),
    },
    {
      label: "技术栈",
      note: "列出工具与技术",
      complete: /Java|Python|Go|React|Vue|TypeScript|Spring|MySQL|Redis|PyTorch|算法|大模型/i.test(store.jobDescription),
    },
    {
      label: "经验门槛",
      note: "补充年限或项目要求",
      complete: /经验|年以|项目|学历|本科|硕士|落地/.test(store.jobDescription),
    },
  ];
  const selectFile = (file: File | null) => {
    if (!file) return;
    store.clearError();
    const validationError = validateResume(file);
    setError(validationError);
    store.setResumeFile(validationError ? null : file);
    if (validationError && fileInputRef.current) fileInputRef.current.value = "";
  };

  const handleStart = async () => {
    if (!store.resumeFile || store.isLoading) return;
    setError(null);
    try {
      await store.createSession(store.resumeFile, undefined, include ? variant?.practice_id : undefined);
      await store.startInterview();
    } catch {
      setError(useInterviewStore.getState().operationError || "创建面试失败，请重试");
    }
  };

  const removeFile = () => {
    store.setResumeFile(null);
    setError(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };


  return <Dialog title="模拟面试设置" onClose={onClose} busy={store.isLoading}>
    <form onSubmit={e => { e.preventDefault(); void handleStart(); }}>
      <fieldset disabled={store.isLoading} className="setup">
        {variant && <label className="include-variant">
          <input type="checkbox" checked={include} onChange={e=>setInclude(e.target.checked)}/>
          在模拟中加入「{variant.topic}」变式题
          <small>进入对应阶段后提问一次</small>
        </label>}
        <div><label htmlFor="position">目标岗位</label>
          <input id="position" readOnly={include} placeholder="未填写时根据简历推断" maxLength={120} value={store.position} onChange={e => store.setPosition(e.target.value)}/>
          <div className="preset-list" hidden={include}>{ROLE_TEMPLATES.map(t => <button type="button" key={t.position} disabled={include} aria-pressed={store.position === t.position} onClick={() => {
            store.setPosition(t.position); store.setJobDescription(t.jobDescription);
          }}>{t.label}</button>)}</div>
        </div>
        <div><label htmlFor="jd">岗位描述 <small>选填</small></label>
          <textarea id="jd" rows={3} value={store.jobDescription} maxLength={3000} onChange={e => store.setJobDescription(e.target.value)} placeholder="粘贴 JD，帮助面试官对照岗位要求提问"/>
          {store.jobDescription && <div className="checks">{jdSignals.map(s => <span key={s.label} title={s.note} className={s.complete ? "met" : ""}>
            {s.complete && <Check size={14}/>}{s.label}{!s.complete && "待补充"}</span>)}</div>}
        </div>
        <div><label htmlFor="cv">个人简历</label>
          <input id="cv" type="file" className="sr-only" ref={fileInputRef} accept=".txt,.pdf,.docx" onChange={e => selectFile(e.target.files?.[0] ?? null)}/>
          {store.resumeFile ? <div className="upload ready"><FileText size={19}/><span>{store.resumeFile.name}</span>
            <button type="button" aria-label="移除简历" className="icon" onClick={removeFile}><X size={17}/></button></div> :
            <button type="button" className={"upload" + (isDragging ? " over" : "")} onClick={() => fileInputRef.current?.click()}
              onDragOver={e => {e.preventDefault(); setIsDragging(true);}} onDragLeave={() => setIsDragging(false)}
              onDrop={e => {e.preventDefault(); setIsDragging(false); selectFile(e.dataTransfer.files[0] ?? null);}}>
              <CloudUpload size={22}/> 上传或拖入简历 <small>PDF / DOCX / TXT，限 5 MB</small>
            </button>}
        </div>
        <div className="setting-grid">
          <div><strong>面试难度</strong><div className="segments">{DIFFICULTIES.map(t =>
            <button type="button" key={t.value} title={t.note} aria-pressed={store.difficulty===t.value} onClick={()=>store.setDifficulty(t.value)}>{t.label}</button>)}</div>
          </div>
          <div><strong>时长</strong><div className="segments">{DURATIONS.map(d =>
            <button type="button" key={d} aria-pressed={store.durationMinutes===d} onClick={()=>store.setDurationMinutes(d)}>{d} 分钟</button>)}</div>
          </div>
          <div><strong>回答方式</strong><div className="segments">{(["text","voice"] as const).map(mode =>
            <button type="button" key={mode} aria-pressed={store.answerMode === mode} onClick={()=>store.setAnswerMode(mode)}>
              {mode==="text" ? <><Keyboard size={17}/>文字</> : <><Mic size={17}/>语音</>}</button>)}</div>
          </div>
        </div>
        {stylesEnabled && <div className="style-picker" role="group" aria-labelledby="style-title">
          <strong id="style-title">面试官风格</strong>
          <div className="segments">{STYLES.map(style =>
            <button type="button" key={style.value} aria-pressed={store.interviewerStyle===style.value}
              onClick={()=>store.setInterviewerStyle(style.value)}>{style.label}</button>)}</div>
          <small aria-live="polite">{STYLES.find(s=>s.value===store.interviewerStyle)?.note}，难度和评分规则保持不变。</small>
        </div>}
        <p className="hint">临时会话保留 2 小时，登录后生成的报告另存至个人中心。启用云模型时，简历、岗位与回答会发送到所配置的服务。语音由浏览器识别，转写后可修改。</p>
        {(error || store.operationError) && <p role="alert" className="error">{error || store.operationError}</p>}
        <button className="primary wide" disabled={!store.resumeFile || store.isLoading}>
          {store.isLoading ? <><LoaderCircle className="animate-spin" size={18}/>正在准备面试</> : <>进入面试现场<ArrowRight size={17}/></>}
        </button>
      </fieldset>
    </form>
  </Dialog>;
}
