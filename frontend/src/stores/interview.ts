"use client";

import { useLearning } from "./learning";
import { create } from "zustand";

// ── Types (mirrored from backend models) ──────────────────

export type Phase =
  | "introduction"
  | "project_deep_dive"
  | "tech_foundation"
  | "q_and_a";

export type InterviewStatus = "prep" | "live" | "paused" | "post" | "aborted";

export type CompetencyDimension =
  | "tech_depth"
  | "project_experience"
  | "communication"
  | "role_fit";

export interface Turn {
  role: "interviewer" | "candidate" | "system";
  content: string;
  phase: Phase;
  timestamp: string;
}

export interface DimensionScore {
  span?: {start:number; end:number} | null;
  question_id: string;
  quote: string;
  requirement: string;
  dimension: CompetencyDimension;
  score: number;
  comment: string;
}

export interface ScoreCard {
  is_estimate: boolean;
  overall_score: number | null;
  role: string;
  weights: Partial<Record<CompetencyDimension, number>>;
  missing: CompetencyDimension[];
  readiness: string;
  readiness_note: string;
  rules_version: string;
  prompt_version: string;
  fallback_reason: string;
  model: string;
  dimension_scores: DimensionScore[];
  strengths: string[];
  weaknesses: string[];
  improvement_plan: string;
}

export interface SkillEstimate {
  importance?: number;
  coverage?: number;
}

export interface ProgressData {
  current_phase: string;
  current_question_index: number;
  total_questions: number;
  answered_questions: number;
  elapsed_seconds: number;
  status: string;
  phase_order: string[];
  current_phase_label: string;
  coverage_pct: number;
  adaptive_mode: boolean;
  skills: Record<string, SkillEstimate>;
  current_topic: string;
  practice_topic?: string;
  current_difficulty: number;
  main_question_number?: number;
  follow_up_index?: number;
  difficulty: InterviewDifficulty;
  duration_minutes: number;
  remaining_seconds: number;
}

export interface BankQuestion {
  topic?: string;
  id: string;
  role: string;
  text: string;
  skill: string;
  phase: Phase;
  difficulty: number;
  url: string;
}

export interface AnswerRecord {
  root_question_id?: string;
  parent_question_id?: string;
  follow_up_index?: number;
  follow_ups?: AnswerRecord[];
  mastery?: {score:number;confirmed:number;state:"review"|"supplemented"|"unchanged"};
  evidence_spans?: {start:number; end:number}[];
  corrected_by?: string;
  pending_clarification?: boolean;
  practice_id?: string;
  topic?: string;
  previous?: {completed_at: string; answer: string; gap: string; score: number | null; new_evidence: string[]};
  phase?: Phase;
  sub_scores?: Record<string, number>;
  evidence?: string[];
  gap?: string;
  fallback_reason?: string;
  review?: {
    points: string[];
    specific: boolean;
    criteria: Record<string, number>;
    follow_up: string;
    version: string;
  };
  bank_id: string;
  source_url: string;
  is_estimate: boolean;
  question_id: string;
  question_text: string;
  answer_summary: string;
  dimension: CompetencyDimension;
  draft_score: number | null;
  prompt_version?: string;
  notes: string;
  candidate_answer: string;
}

export interface InterviewContext {
  interviewer_style?: InterviewerStyle;
  account_practice?: boolean;
  archive_status?: "saved" | "pending" | "removed";
  session_id: string;
  focus_question_id: string;
  resume_warnings: string[];
  status: InterviewStatus;
  current_question_id: string;
  revision: number;
  delta?: boolean;
  audio_base64?: string;
  progress: ProgressData;
  target_position: string;
  difficulty: InterviewDifficulty;
  duration_minutes: number;
  current_phase: Phase;
  transcript: Turn[];
  scorecard: ScoreCard | null;
  // Progress fields (new)
  total_questions: number;
  answered_questions: number;
  elapsed_seconds: number;
  answer_records: AnswerRecord[];
}

// ── UI-only state ─────────────────────────────────────────

export type Screen = "landing" | "interview" | "report";
export type InterviewDifficulty = "warmup" | "standard" | "challenge";
export type InterviewerStyle = "professional" | "guided" | "challenging";
export type InterviewDuration = 15 | 25 | 40;
export type AnswerMode = "text" | "voice";

interface InterviewStore {
  // Session
  session: InterviewContext | null;
  setSession: (session: InterviewContext | null) => void;

  // UI
  screen: Screen;
  setScreen: (screen: Screen) => void;
  isLoading: boolean;
  setIsLoading: (v: boolean) => void;
  operationError: string | null;
  clearError: () => void;

  // Text input (for mock mode)
  textInput: string;
  setTextInput: (v: string) => void;

  // Voice mode
  voiceMode: boolean;
  toggleVoiceMode: () => void;
  isRecording: boolean;
  setIsRecording: (v: boolean) => void;
  lastAudioBase64: string | null;
  setLastAudioBase64: (v: string | null) => void;

  // Resume
  resumeFile: File | null;
  setResumeFile: (f: File | null) => void;
  position: string;
  setPosition: (value: string) => void;
  jobDescription: string;
  setJobDescription: (value: string) => void;
  difficulty: InterviewDifficulty;
  setDifficulty: (value: InterviewDifficulty) => void;
  interviewerStyle: InterviewerStyle;
  setInterviewerStyle: (value: InterviewerStyle) => void;
  durationMinutes: InterviewDuration;
  setDurationMinutes: (value: InterviewDuration) => void;
  answerMode: AnswerMode;
  setAnswerMode: (value: AnswerMode) => void;

  // Server progress received with each transition
  progress: ProgressData | null;

  // Actions
  createSession: (resume?: File, questionId?: string, variantId?: string) => Promise<void>;
  startInterview: () => Promise<void>;
  sendMessage: (content: string) => Promise<void>;
  transition: (action: "pause" | "resume" | "finish") => Promise<void>;
  pauseInterview: () => Promise<void>;
  resumeInterview: () => Promise<void>;
  restoreSession: () => Promise<void>;
  finishInterview: () => Promise<void>;
  resetInterview: () => void;
}

// Always use the same-origin Next.js rewrite so browser requests don't depend on CORS.
const API_BASE = "/api/interview";

// ── API helper ───────────────────────────────────────────

class ApiError extends Error {
  constructor(readonly status: number, description: string) { super(description); }
}

function message(error: unknown) {
  return error instanceof ApiError ? error.message : "请求失败，请检查网络后重试。";
}

const SESSION_KEY = "interview.active";

function remember(id: string | null, voice = false) {
  try {
    if (id) sessionStorage.setItem(SESSION_KEY, JSON.stringify({ id, voice }));
    else sessionStorage.removeItem(SESSION_KEY);
  } catch { /* Storage may be disabled in private browsing. */ }
}

function recall(): { id: string; voice: boolean } | null {
  try {
    const data = JSON.parse(sessionStorage.getItem(SESSION_KEY) || "null");
    return /^[a-f0-9]{32}$/.test(data?.id) ? data : null;
  } catch { return null; }
}

function syncState(updated: InterviewContext) {
  const screen: Screen = updated.scorecard ? "report" : "interview";
  return {
    session: updated, screen, progress: updated.progress,
    lastAudioBase64: updated.audio_base64 || null,
  };
}

async function apiCall<T>(
  url: string,
  options?: RequestInit,
): Promise<T> {
  const res = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(115_000), ...options });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = body.detail ?? body.message;
    throw new ApiError(res.status, typeof detail === "string" ? detail : `请求失败 (${res.status})`);
  }
  return res.json();
}

export const useInterviewStore = create<InterviewStore>((set, get) => ({
  session: null,
  setSession: (session) => set({ session }),

  screen: "landing",
  setScreen: (screen) => set({ screen }),

  isLoading: false,
  setIsLoading: (isLoading) => set({ isLoading }),
  operationError: null,
  clearError: () => set({ operationError: null }),

  textInput: "",
  setTextInput: (textInput) => set({ textInput }),

  // Voice mode
  voiceMode: false,
  toggleVoiceMode: () => {
    const { session, voiceMode } = get();
    if (session) remember(session.session_id, !voiceMode);
    set({ voiceMode: !voiceMode, lastAudioBase64: null });
  },
  isRecording: false,
  setIsRecording: (isRecording) => set({ isRecording }),
  lastAudioBase64: null,
  setLastAudioBase64: (lastAudioBase64) => set({ lastAudioBase64 }),

  // Resume
  resumeFile: null,
  setResumeFile: (resumeFile) => set({ resumeFile }),
  position: "",
  setPosition: (position) => set({ position }),
  jobDescription: "",
  setJobDescription: (jobDescription) => set({ jobDescription }),
  difficulty: "standard",
  setDifficulty: (difficulty) => set({ difficulty }),
  interviewerStyle: "professional",
  setInterviewerStyle: (interviewerStyle) => set({ interviewerStyle }),
  durationMinutes: 25,
  setDurationMinutes: (durationMinutes) => set({ durationMinutes }),
  answerMode: "text",
  setAnswerMode: (answerMode) => set({ answerMode }),

  // Progress
  progress: null,

  // ── API calls ──────────────────────────────────────────

  createSession: async (resume, questionId, variantId) => {
    set({ isLoading: true, operationError: null });
    try {
      if (!useLearning.getState().ready) await useLearning.getState().init();
      const formData = new FormData();
      if (questionId) {
        formData.append("focus_question_id", questionId);
      } else {
        if (variantId) formData.append("training_variant_id", variantId);
        if (resume) formData.append("resume", resume);
        const { position, jobDescription, difficulty, durationMinutes } = get();
        if (position.trim()) formData.append("position", position.trim());
        if (jobDescription.trim()) formData.append("job_description", jobDescription.trim());
        formData.append("difficulty", difficulty);
        formData.append("interviewer_style", get().interviewerStyle);
        formData.append("duration_minutes", String(durationMinutes));
      }
      const session = await apiCall<InterviewContext>(`${API_BASE}/create`, {
        method: "POST",
        headers: { "X-Learner-Id": useLearning.getState().profile?.id ?? "" },
        body: formData,
      });
      set({ session, isLoading: false });
    } catch (e) {
      set({ isLoading: false, operationError: message(e) });
      throw e;
    }
  },

  startInterview: async () => {
    const { session, answerMode } = get();
    if (!session) return;
    const voice = answerMode === "voice";
    set({ isLoading: true, operationError: null });
    try {
      const updated = await apiCall<InterviewContext>(
        `${API_BASE}/${session.session_id}/${voice ? "voice/" : ""}start`, { method: "POST" },
      );
      if (get().session?.session_id !== session.session_id) return;
      remember(updated.session_id, voice);
      useLearning.getState().open(null);
      set({ ...syncState(updated), voiceMode: voice, isLoading: false, resumeFile: null, position: "", jobDescription: "" });
    } catch (error) {
      set({ isLoading: false, operationError: message(error) });
      throw error;
    }
  },

  sendMessage: async (content) => {
    const { session, voiceMode, isLoading } = get();
    if (!session || isLoading || session.status !== "live" || !content.trim()) return;
    const turn: Turn = {
      role: "candidate", content, phase: session.current_phase, timestamp: new Date().toISOString(),
    };
    set({
      session: { ...session, transcript: [...session.transcript, turn] },
      textInput: "", isLoading: true, operationError: null, lastAudioBase64: null,
    });
    try {
      // A live question accepts one answer, so its ID survives retries and mode changes.
      const updated = await apiCall<InterviewContext>(
        `${API_BASE}/${session.session_id}/${voiceMode ? "voice/" : ""}send`,
        {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            content, question_id: session.current_question_id, submission_id: session.current_question_id,
            revision: session.revision,
          }),
        },
      );
      if (get().session?.session_id !== session.session_id) return;
      if (updated.delta) {
        updated.transcript = [...session.transcript, ...updated.transcript];
        updated.answer_records = [...session.answer_records, ...updated.answer_records];
      }
      set({ ...syncState(updated), isLoading: false });
    } catch (error) {
      if (get().session?.session_id !== session.session_id) return;
      set({ session, isLoading: false, textInput: content, operationError: message(error) });
      await get().restoreSession();
    }
  },

  pauseInterview: async () => get().transition("pause"),
  resumeInterview: async () => get().transition("resume"),
  finishInterview: async () => get().transition("finish"),
  transition: async (action) => {
    const { session, isLoading } = get();
    if (!session || isLoading) return;
    set({ isLoading: true, operationError: null });
    try {
      const updated = await apiCall<InterviewContext>(
        `${API_BASE}/${session.session_id}/${action}`, { method: "POST" },
      );
      if (get().session?.session_id !== session.session_id) return;
      set({ ...syncState(updated), isLoading: false });
    } catch (error) {
      if (get().session?.session_id !== session.session_id) return;
      set({ operationError: message(error), isLoading: false });
      await get().restoreSession();
    }
  },

  restoreSession: async () => {
    const previous = get().session;
    const saved = recall();
    const sid = previous?.session_id || saved?.id;
    if (!sid || get().isLoading) return;
    try {
      let current = await apiCall<InterviewContext>(`${API_BASE}/${sid}`);
      if (current.account_practice && current.scorecard) {
        // A refresh may have interrupted the archive step after grading completed.
        current = await apiCall<InterviewContext>(`${API_BASE}/${sid}/finish`, {method: "POST"});
      }
      if (get().session !== previous || get().isLoading || (!previous && recall()?.id !== sid)) return;
      const changed = previous?.current_question_id !== current.current_question_id || previous?.status !== current.status && current.status === "post";
      set({
        ...syncState(current),
        ...(previous ? {} : { voiceMode: saved?.voice ?? false }),
        ...(changed ? { textInput: "", operationError: null } : { lastAudioBase64: get().lastAudioBase64 }),
      });
    } catch (error) {
      if (get().session !== previous || get().isLoading) return;
      if (error instanceof ApiError && error.status === 401) {
        get().resetInterview();
        useLearning.getState().open("history");
        set({ operationError: error.message });
      } else if (error instanceof ApiError && error.status === 404) {
        get().resetInterview();
        set({ operationError: "练习已过期或服务已重启，请重新开始。" });
      } else {
        set({ operationError: "暂时无法同步面试，网络恢复后请重试。" });
      }
    }
  },

  resetInterview: () => {
    remember(null);
    set({
      resumeFile: null, position: "", jobDescription: "",
      session: null, screen: "landing", isLoading: false, operationError: null, textInput: "",
      voiceMode: false, isRecording: false, lastAudioBase64: null, progress: null,
    });
  },
}));
