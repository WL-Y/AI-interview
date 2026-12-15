"use client";

import { create } from "zustand";
import type { InterviewContext, CompetencyDimension } from "./interview";

export type Profile = { id: string; username: string; display_name: string; target_role: string };
export type Archive = Pick<InterviewContext, "session_id" | "target_position" | "elapsed_seconds" |
  "difficulty" | "focus_question_id" | "scorecard" | "answer_records"> & { completed_at: string };
export type Summary = Omit<Archive, "scorecard" | "answer_records"> & {
  role: string; title: string; score: number | null; is_estimate: boolean;
  model?: string; prompt_version?: string; duration_minutes?: number;
  answers: number; dimensions: Partial<Record<CompetencyDimension, number>>; rules_version: string;
};
export type Mistake = Pick<Summary, "session_id" | "role" | "score" | "is_estimate" | "title" | "completed_at"> & {
  state: "pending" | "mastered"; reason: "manual" | "low_score";
  question_id: string; practice_id: string;
};
export type Panel = "history" | "mistakes" | "training" | "growth";
type Practice = {practice_id: string; topic: string; title: string; role: string};
export type TrainingTask = Practice & {kind: "review" | "new" | "variant" | "related"; reason:string};
export type Scheduled = Practice & {due:string; days_left:number; weak:boolean; variant_id:string};
export type Training = {
  skills?: {id:string;topic:string;mean:number;count:number;level:string}[];
  day:string; goal:number; completed:number; role:string; tasks:TrainingTask[]; reviews:Scheduled[];
  areas: {topic:string; role:string; count:number; low:number; manual:number; variant_id:string; variant_title:string;
    sid:string; question_id:string}[];
};
type Overview = { history: Summary[]; mistakes: Mistake[]; plan: Training | null };
type State = {
  profile: Profile | null;
  ready: boolean;
  overview: Overview | null;
  panel: Panel | null;
  error: string;
  busy: boolean;
  open: (panel: Panel | null) => void;
  init: () => Promise<void>;
  reload: () => Promise<void>;
  account: (action: "login" | "register" | "edit" | "logout", body?: object) => Promise<boolean>;
  mark: (sid: string, qid: string, state: Mistake["state"] | "remove") => Promise<void>;
  remove: (sid: string) => Promise<boolean>;
};

export async function learningRequest<T>(path: string, method = "GET", body?: object): Promise<T> {
  const uid = useLearning.getState().profile?.id;
  const res = await fetch("/api/learning" + path, {
    method, cache: "no-store", signal: AbortSignal.timeout(15000),
    headers: { "Content-Type": "application/json", "X-Interview-Client": "web",
      ...(uid && { "X-Learner-Id": uid }) },
    body: body ? JSON.stringify(body) : undefined,
  }).catch(() => { throw Error("暂时无法连接个人中心，请检查网络后重试。"); });
  if (!res.ok) {
    if (res.status === 401 && uid && useLearning.getState().profile?.id === uid) {
      useLearning.setState({ profile: null, overview: null });
    }
    const detail = (await res.json().catch(()=>({}))).detail;
    throw Error(typeof detail === "string" ? detail : "操作未完成，请稍后重试。");
  }
  return res.json();
}

const PANEL_KEY = "interview.learning.panel";
function savedPanel(): Panel | null {
  try {
    const s = sessionStorage.getItem(PANEL_KEY);
    if (s==="training" || s==="history" || s==="mistakes" || s==="growth") return s;
  } catch { /* Browser storage may be disabled. */ }
  return null;
}

let revision = 0;
const failure = (e: unknown) => e instanceof Error ? e.message : "操作失败，请重试。";

export const useLearning = create<State>((set, get) => ({
  profile: null, ready: false, panel: null, overview: null, error: "", busy: false,
  open: (panel) => {
    try {
      if (panel) sessionStorage.setItem(PANEL_KEY,panel);
      else sessionStorage.removeItem(PANEL_KEY);
    } catch { /* Navigation still works in memory. */ }
    set({panel,error:""});
  },
  init: async () => {
    const turn = ++revision;
    try {
      const profile = await learningRequest<Profile | null>("/me");
      if (turn === revision) set({ profile, ready: true, overview: null, panel: savedPanel(), error: "" });
    } catch (e) {
      if (turn === revision) set({error: failure(e), ready: true});
    }
  },
  reload: async () => {
    if (!get().profile) return;
    const turn = ++revision;
    try {
      const [data,plan] = await Promise.all([
        learningRequest<Omit<Overview,"plan">>("/overview"),
        learningRequest<Training>("/training").catch(()=>null),
      ]);
      if (turn === revision && get().profile) set({ overview:{...data,plan}, error: "" });
    } catch (e) {
      if (turn === revision) set({ error: failure(e) });
    }
  },
  account: async (action, body) => {
    if (get().busy) return false;
    ++revision;
    set({ busy: true, error: "" });
    try {
      const edit = action === "edit";
      const result = await learningRequest<Profile>(edit ? "/me" : "/"+action, edit ? "PATCH" : "POST", body);
      const profile = action === "logout" ? null : result;
      set({ profile, ready: true, ...(!edit && { overview: null }) });
      if (!edit) {
        get().open("history");
        if (typeof BroadcastChannel !== "undefined") {
          const channel = new BroadcastChannel("practice-account");
          channel.postMessage("changed");
          channel.close();
        }
      }
      return true;
    } catch (e) {
      set({error: failure(e)});
      return false;
    } finally { set({busy:false}); }
  },
  mark: async (sid, qid, state) => {
    if (get().busy) return;
    set({busy: true, error: ""});
    try {
      await learningRequest("/reports/"+sid+"/answers/"+qid, "PUT", {state});
      await get().reload();
    } catch(e) { set({error:failure(e)}); }
    finally { set({busy: false}); }
  },
  remove: async (sid) => {
    if (get().busy) return false;
    set({busy:true, error:""});
    try {
      await learningRequest("/reports/"+sid, "DELETE");
      await get().reload();
      return true;
    } catch (e) {
      set({error:failure(e)});
      return false;
    } finally { set({busy: false}); }
  },
}));
