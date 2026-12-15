import { useCallback, useEffect, useRef, useState } from "react";
import { useInterviewStore } from "@/stores/interview";

interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onstart?: () => void;
  onresult: (event: { results: ArrayLike<{ 0: { transcript: string } }> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start(): void;
  stop(): void;
  abort(): void;
}

function recognitionConstructor() {
  const browser = window as Window & {
    SpeechRecognition?: new () => Recognition;
    webkitSpeechRecognition?: new () => Recognition;
  };
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
}

export function useVoiceAnswer() {
  const { voiceMode, session, lastAudioBase64, setTextInput, setIsRecording } = useInterviewStore();
  const recognition = useRef<Recognition | null>(null);
  const player = useRef<HTMLAudioElement | null>(null);
  const speaking = useRef<SpeechSynthesisUtterance | null>(null);
  const [playing, setPlaying] = useState(false);
  const [listening, setListening] = useState(false);
  const [notice, setNotice] = useState("");
  const enabled = voiceMode && session?.status === "live";
  const supported = typeof window !== "undefined" && !!recognitionConstructor();

  const stopAudio = useCallback(() => {
    player.current?.pause();
    player.current = null;
    if (speaking.current) window.speechSynthesis?.cancel();
    speaking.current = null;
    setPlaying(false);
  }, []);

  const cancel = useCallback(() => {
    const current = recognition.current;
    recognition.current = null;
    current?.abort();
    setIsRecording(false);
    setListening(false);
    stopAudio();
  }, [setIsRecording, stopAudio]);

  useEffect(() => cancel, [cancel, enabled, session?.current_question_id]);

  const playAudio = useCallback((src: string) => {
    const audio = new Audio(`data:audio/wav;base64,${src}`);
    player.current = audio;
    audio.onplaying = () => { if (player.current === audio) setPlaying(true); };
    audio.onended = () => { if (player.current === audio) stopAudio(); };
    const failed = () => {
      if (player.current !== audio) return;
      stopAudio();
      setNotice("播放未成功，请点击重听或阅读题目。");
    };
    audio.onerror = failed;
    void audio.play().catch(failed);
  }, [stopAudio]);

  useEffect(() => {
    if (enabled && lastAudioBase64) playAudio(lastAudioBase64);
    return stopAudio;
  }, [enabled, lastAudioBase64, playAudio, stopAudio]);

  function replay() {
    stopAudio();
    setNotice("");
    const question = session?.transcript.findLast((t) => t.role === "interviewer");
    if (lastAudioBase64) return playAudio(lastAudioBase64);
    if (!question || !window.speechSynthesis) return setNotice("浏览器暂不支持朗读，请阅读题目。");
    const utterance = new SpeechSynthesisUtterance(question.content);
    utterance.lang = "zh-CN";
    speaking.current = utterance;
    utterance.onstart = () => { if (speaking.current === utterance) setPlaying(true); };
    utterance.onend = utterance.onerror = () => {
      if (speaking.current !== utterance) return;
      speaking.current = null;
      setPlaying(false);
    };
    window.speechSynthesis.speak(utterance);
  }

  function record() {
    const Constructor = recognitionConstructor();
    if (!Constructor || recognition.current) return;
    stopAudio();
    setNotice("");
    const current = new Constructor();
    current.lang = "zh-CN";
    current.interimResults = true;
    current.continuous = true;
    recognition.current = current;
    setIsRecording(true);
    let hadResult = false;
    current.onstart = () => { if (recognition.current === current) setListening(true); };
    current.onresult = (event) => {
      if (recognition.current !== current) return;
      const text = Array.from(event.results, (result) => result[0].transcript).join("").trim();
      if (text) {
        hadResult = true;
        setListening(true);
        setTextInput(text);
      }
    };
    current.onend = () => {
      if (recognition.current !== current) return;
      recognition.current = null;
      setListening(false);
      setIsRecording(false);
      if (!hadResult) setNotice("未识别到语音，请重试或直接输入。");
    };
    current.onerror = (event) => {
      if (recognition.current !== current) return;
      recognition.current = null;
      setListening(false);
      setIsRecording(false);
      setNotice(event.error === "not-allowed"
        ? "未获得麦克风权限，可在浏览器设置里开启或直接输入。"
        : "语音识别中断，请检查转写内容或重新录制。");
    };
    try {
      current.start();
    } catch {
      cancel();
      setNotice("麦克风启动失败，请重新录制或直接输入。");
    }
  }

  return {
    supported, playing, listening, notice, setNotice, cancel, record, replay, stop: () => recognition.current?.stop(),
  };
}
