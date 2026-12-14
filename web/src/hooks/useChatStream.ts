import { useCallback, useRef, useState } from "react";
import type {
  AvatarState,
  ChatMessageRecord,
  LiveStepItem,
  PendingConfirmation,
  TurnTrace,
  VisualArtifactItem,
} from "../types";
import { ROLE_PROFILES, type SubagentOrbItem } from "../components/IanFace";
import { formatDuration, humanStatusDetail, humanToolLabel } from "../utils/toolLabels";
import { getClientLocation, mentionsLocation } from "../utils/clientLocation";

interface UseChatStreamOptions {
  activeSessionRef: React.MutableRefObject<string>;
  avatarState: AvatarState;
  setAvatarState: React.Dispatch<React.SetStateAction<AvatarState>>;
  setActiveAgents: React.Dispatch<React.SetStateAction<string[]>>;
  setActiveToolLabel: React.Dispatch<React.SetStateAction<string | null>>;
  setProcessSteps: React.Dispatch<React.SetStateAction<LiveStepItem[]>>;
  setSseSubagents: React.Dispatch<React.SetStateAction<SubagentOrbItem[]>>;
  setMessages: React.Dispatch<React.SetStateAction<ChatMessageRecord[]>>;
  setPendingConfs: React.Dispatch<React.SetStateAction<PendingConfirmation[]>>;
  setErrorMsg: React.Dispatch<React.SetStateAction<string | null>>;
  setLastFailedText: React.Dispatch<React.SetStateAction<string | null>>;
  stopAudioPlayback: (resumeCallIfActive?: boolean) => void;
  playReplyVoice: (
    replyText: string,
    audioB64?: string | null,
    audioMime?: string | null,
    replyAgents?: string[],
  ) => void;
  fetchLiveAgents: () => void;
  fetchConversations: () => void;
  refreshOpenDrawer: () => void;
}

export function useChatStream({
  activeSessionRef,
  avatarState,
  setAvatarState,
  setActiveAgents,
  setActiveToolLabel,
  setProcessSteps,
  setSseSubagents,
  setMessages,
  setPendingConfs,
  setErrorMsg,
  setLastFailedText,
  stopAudioPlayback,
  playReplyVoice,
  fetchLiveAgents,
  fetchConversations,
  refreshOpenDrawer,
}: UseChatStreamOptions) {
  const [streamingContent, setStreamingContent] = useState<string>("");
  const [streamingAgent, setStreamingAgent] = useState<string>("orchestrator");
  const [streamingArtifacts, setStreamingArtifacts] = useState<VisualArtifactItem[]>([]);
  const [lastTrace, setLastTrace] = useState<TurnTrace | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const sendStreamingMessage = useCallback(
    async (text: string): Promise<void> => {
      const clean = text.trim();
      if (!clean || avatarState === "thinking" || avatarState === "working") return;

      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      stopAudioPlayback(false);
      setErrorMsg(null);
      setLastFailedText(null);
      setPendingConfs([]);
      setStreamingContent("");
      setStreamingAgent("orchestrator");
      setStreamingArtifacts([]);
      setAvatarState("thinking");
      setActiveAgents(["orchestrator"]);
      setActiveToolLabel("Ian analizando petición…");

      const tempUserId = `tmp-u-${Date.now()}`;
      setMessages((prev) => [
        ...prev,
        {
          id: tempUserId,
          role: "user",
          content: clean,
          created_at: new Date().toISOString(),
          in_active_context: true,
        },
      ]);

      const seenSpecialists: string[] = [];
      const capturedSteps: LiveStepItem[] = [
        { id: "init", label: "Ian decide quién se encarga", agent: "orchestrator", status: "active" },
      ];
      setProcessSteps([...capturedSteps]);

      let accText = "";
      let accTrace: TurnTrace | null = null;
      const accArtifacts: VisualArtifactItem[] = [];
      // Conversation this turn belongs to: if the user switches conversation mid-stream,
      // the reply must not be appended to the newly opened one.
      const sessionAtStart = activeSessionRef.current;
      const stillSameSession = () => activeSessionRef.current === sessionAtStart;
      let gotDone = false;
      let gotAudio = false;
      let ttsPending = false;
      let doneText = "";
      let doneAgents: string[] = [];
      const callStepMap = new Map<string, string>();

      try {
        // Solo si el mensaje habla de ubicación (el navegador pide permiso la primera vez).
        const clientLocation = mentionsLocation(clean) ? await getClientLocation() : null;
        const response = await fetch("/api/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: ctrl.signal,
          body: JSON.stringify({
            message: clean,
            session_id: activeSessionRef.current,
            speak: null,
            client_location: clientLocation,
          }),
        });
        if (!response.ok || !response.body) {
          throw new Error("No se pudo conectar con el servidor de Ian.");
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const events = buffer.split("\n\n");
          buffer = events.pop() || "";

          for (const raw of events) {
            if (!raw.startsWith("data: ")) continue;
            const payload = JSON.parse(raw.slice(6));
            const evType = String(payload.type || "");

            if (evType === "status") {
              const phase = String(payload.phase || "thinking");
              const ag = String(payload.agent || "orchestrator");
              const detail = String(payload.detail || "");
              if (ag && ag !== "orchestrator" && !seenSpecialists.includes(ag)) {
                seenSpecialists.push(ag);
              }
              setActiveAgents(seenSpecialists.length > 0 ? [...seenSpecialists] : ["orchestrator"]);
              if (ag !== "orchestrator") setStreamingAgent(ag);
              if (phase === "tool_call") {
                setAvatarState("working");
              } else {
                setAvatarState("thinking");
              }
              if (detail) setActiveToolLabel(humanStatusDetail(detail));
            } else if (evType === "agent_batch" && Array.isArray(payload.agents)) {
              for (const a of payload.agents) {
                if (!seenSpecialists.includes(a)) seenSpecialists.push(a);
              }
              setActiveAgents([...seenSpecialists]);
              setAvatarState("working");
            } else if (evType === "agent_start" || evType === "agent") {
              const ag = String(payload.agent || "");
              if (ag && ag !== "orchestrator" && !seenSpecialists.includes(ag)) {
                seenSpecialists.push(ag);
              }
              setActiveAgents(seenSpecialists.length > 0 ? [...seenSpecialists] : ["orchestrator"]);
              if (ag) setStreamingAgent(ag);
              const prof = ROLE_PROFILES[ag as keyof typeof ROLE_PROFILES];
              const label = prof ? `${prof.name} (${prof.profession}) trabajando` : ag;
              setActiveToolLabel(label);
              const last = capturedSteps[capturedSteps.length - 1];
              if (!(last && last.agent === ag && last.label === label && last.status === "active")) {
                for (const s of capturedSteps) {
                  if (s.status === "active" && !s.background) s.status = "done";
                }
                capturedSteps.push({
                  id: `${ag}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                  label,
                  agent: ag,
                  status: "active",
                  background: Boolean(payload.background),
                });
                setProcessSteps([...capturedSteps]);
              }
            } else if (evType === "tool_start") {
              const ag = String(payload.agent || "orchestrator");
              const tool = String(payload.tool || "");
              const callId = String(payload.call_id || `${tool}-${Date.now()}`);
              const prof = ROLE_PROFILES[ag as keyof typeof ROLE_PROFILES];
              const toolText = `${prof ? prof.name : ag} · ${humanToolLabel(tool)}`;
              setAvatarState("working");
              setActiveToolLabel(toolText);
              const stepId = `tool-${callId}`;
              callStepMap.set(callId, stepId);
              capturedSteps.push({
                id: stepId,
                label: toolText,
                agent: ag,
                tool,
                status: "active",
                background: Boolean(payload.background),
              });
              setProcessSteps([...capturedSteps]);
            } else if (evType === "tool_end") {
              const callId = String(payload.call_id || "");
              const ok = Boolean(payload.ok);
              const dur = Number(payload.duration_ms || 0);
              const targetId = callStepMap.get(callId);
              for (let i = capturedSteps.length - 1; i >= 0; i--) {
                if ((targetId && capturedSteps[i].id === targetId) || (!targetId && capturedSteps[i].status === "active")) {
                  capturedSteps[i].status = ok ? "done" : "error";
                  if (dur > 0) capturedSteps[i].label = `${capturedSteps[i].label} · ${formatDuration(dur)}`;
                  break;
                }
              }
              setProcessSteps([...capturedSteps]);
            } else if (evType === "subagent_start") {
              const subItem: SubagentOrbItem = {
                job_id: String(payload.job_id || `sub-${Date.now()}`),
                parent_agent: String(payload.parent_agent || "orchestrator"),
                role_name: String(payload.role_name || "Subagente"),
              };
              setSseSubagents((prev) =>
                prev.some((x) => x.job_id === subItem.job_id) ? prev : [...prev, subItem],
              );
              const pProf = ROLE_PROFILES[subItem.parent_agent as keyof typeof ROLE_PROFILES];
              capturedSteps.push({
                id: `sub-${subItem.job_id}`,
                label: `Subagente de ${pProf ? pProf.name : subItem.parent_agent}: ${subItem.role_name}`,
                agent: subItem.parent_agent,
                status: "active",
                background: true,
              });
              setProcessSteps([...capturedSteps]);
            } else if (evType === "subagent_done") {
              const jid = String(payload.job_id || "");
              setSseSubagents((prev) => prev.filter((x) => x.job_id !== jid));
              for (const s of capturedSteps) {
                if (s.id === `sub-${jid}`) s.status = "done";
              }
              setProcessSteps([...capturedSteps]);
            } else if (evType === "background_started") {
              const ag = String(payload.agent || "");
              const prof = ROLE_PROFILES[ag as keyof typeof ROLE_PROFILES];
              const label = `${prof ? prof.name : ag} en segundo plano (${payload.task || "tarea"})`;
              capturedSteps.push({
                id: `bg-${payload.job_id || Date.now()}`,
                label,
                agent: ag,
                status: "active",
                background: true,
              });
              setProcessSteps([...capturedSteps]);
              fetchLiveAgents();
            } else if (evType === "background_done") {
              for (const s of capturedSteps) {
                if (s.background && s.agent === payload.agent) s.status = "done";
              }
              setProcessSteps([...capturedSteps]);
              fetchLiveAgents();
            } else if (evType === "token") {
              const delta = String(payload.delta || "");
              if (delta) {
                accText += delta;
                setStreamingContent(accText);
                if (payload.agent) setStreamingAgent(String(payload.agent));
              }
            } else if (evType === "artifact" && payload.artifact) {
              const art = payload.artifact as VisualArtifactItem;
              if (!accArtifacts.some((x) => x.artifact_id === art.artifact_id)) {
                accArtifacts.push(art);
                setStreamingArtifacts([...accArtifacts]);
              }
            } else if (evType === "trace" && payload.metrics) {
              accTrace = payload.metrics as TurnTrace;
              setLastTrace(accTrace);
            } else if (evType === "tts_start") {
              setActiveToolLabel("Sintetizando audio…");
            } else if (evType === "done") {
              gotDone = true;
              setActiveToolLabel(null);
              setSseSubagents([]);
              setStreamingContent("");
              setStreamingArtifacts([]);
              const finalSteps: LiveStepItem[] = capturedSteps.map((s) =>
                s.status === "active" && !s.background ? { ...s, status: "done" } : { ...s },
              );
              setProcessSteps([]);
              setPendingConfs(payload.pending_confirmations || []);

              const artifacts: VisualArtifactItem[] =
                Array.isArray(payload.visual_artifacts) && payload.visual_artifacts.length > 0
                  ? payload.visual_artifacts
                  : accArtifacts;
              const usedAgents: string[] = Array.isArray(payload.agents_used) ? payload.agents_used : [];
              const primaryAgent = String(payload.primary_agent || "orchestrator");
              const finalText = String(payload.reply || accText || "");
              ttsPending = Boolean(payload.tts_pending);
              doneText = finalText;
              doneAgents = usedAgents;

              if (stillSameSession()) setMessages((prev) => [
                ...prev,
                {
                  id: String(payload.message_id || `tmp-a-${Date.now()}`),
                  role: "assistant",
                  content: finalText,
                  created_at: new Date().toISOString(),
                  in_active_context: true,
                  agent_id: primaryAgent,
                  agents_used: usedAgents,
                  visual_artifacts: artifacts,
                  execution_steps: finalSteps,
                  tools_executed: Array.isArray(payload.tools_executed) ? payload.tools_executed : [],
                  turn_id: payload.turn_id ? String(payload.turn_id) : accTrace?.turn_id,
                  trace: accTrace,
                  audio_b64: null,
                  audio_mime: null,
                },
              ]);

              if (!payload.tts_pending) {
                playReplyVoice(finalText, null, null, usedAgents);
              }
              fetchLiveAgents();
              fetchConversations();
              refreshOpenDrawer();
            } else if (evType === "reply_audio") {
              gotAudio = true;
              setActiveToolLabel(null);
              if (!stillSameSession()) {
                playReplyVoice(doneText, null, null, doneAgents);
                continue;
              }
              const usedAgents: string[] = Array.isArray(payload.agents_used) ? payload.agents_used : [];
              let latestReply = "";
              setMessages((prev) => {
                const copy = [...prev];
                for (let i = copy.length - 1; i >= 0; i--) {
                  if (copy[i].role === "assistant") {
                    latestReply = copy[i].content;
                    copy[i] = { ...copy[i], audio_b64: payload.audio_b64, audio_mime: payload.audio_mime };
                    break;
                  }
                }
                return copy;
              });
              if (payload.audio_b64 && payload.audio_mime) {
                playReplyVoice(latestReply, payload.audio_b64, payload.audio_mime, usedAgents);
              }
            } else if (evType === "error") {
              throw new Error(String(payload.message || "Error interno procesando la petición."));
            }
          }
        }

        if (!gotDone) {
          // The stream closed without a final event (proxy timeout, server restart…).
          throw new Error("La conexión se cortó antes de terminar la respuesta. Reintenta.");
        }
        if (ttsPending && !gotAudio) {
          // Voice synthesis failed or returned nothing: don't leave the chat locked in "thinking".
          setActiveToolLabel(null);
          playReplyVoice(doneText, null, null, doneAgents);
        }
      } catch (err) {
        if ((err as Error).name === "AbortError") return;
        setActiveToolLabel(null);
        setActiveAgents([]);
        setSseSubagents([]);
        setStreamingContent("");
        setStreamingArtifacts([]);
        setProcessSteps([]);
        setLastFailedText(clean);
        setErrorMsg(err instanceof Error ? err.message : "Error inesperado de conexión.");
        setAvatarState("error");
      }
    },
    [
      activeSessionRef,
      avatarState,
      fetchConversations,
      fetchLiveAgents,
      playReplyVoice,
      refreshOpenDrawer,
      setActiveAgents,
      setActiveToolLabel,
      setAvatarState,
      setErrorMsg,
      setLastFailedText,
      setMessages,
      setPendingConfs,
      setProcessSteps,
      setSseSubagents,
      stopAudioPlayback,
    ],
  );

  return {
    streamingContent,
    streamingAgent,
    streamingArtifacts,
    lastTrace,
    sendStreamingMessage,
  };
}
