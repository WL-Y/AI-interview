"use client";

import { useEffect } from "react";
import { useLearning } from "@/stores/learning";
import { useInterviewStore } from "@/stores/interview";
import { LandingScreen } from "@/components/LandingScreen";
import { InterviewScreen } from "@/components/InterviewScreen";
import { ReportScreen } from "@/components/ReportScreen";

export default function Home() {
  const screen = useInterviewStore((s) => s.screen);

  useEffect(() => {
    void useLearning.getState().init();
    void useInterviewStore.getState().restoreSession();
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel("practice-account");
    channel.onmessage = () => {
      const interview = useInterviewStore.getState();
      if (interview.session?.account_practice) interview.resetInterview();
      useLearning.setState({profile:null,ready:false,overview:null});
      void useLearning.getState().init();
    };
    return () => channel.close();
  }, []);

  switch (screen) {
    case "landing":
      return <LandingScreen />;
    case "interview":
      return <InterviewScreen />;
    case "report":
      return <ReportScreen />;
    default:
      return <LandingScreen />;
  }
}
