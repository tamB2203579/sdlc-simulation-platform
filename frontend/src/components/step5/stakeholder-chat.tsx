"use client";

/** "Ask Agents": question the simulated stakeholders; each persona keeps its own mounted conversation. */
// shortcut: conversations live in memory only and reset on reload; persist them via `/api/chat/threads` if reviewers need them.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport, type UIMessage } from "ai";
import { ArrowUp, Loader2, Pin, Square, X } from "lucide-react";

import { getProfilesRealtime, type AgentProfile } from "@/api/simulation";
import { roleStyle } from "@/components/step3/types";
import { ChatMessage } from "@/components/step4/chat-message";
import { useT } from "@/lib/i18n";
import { localizedFetch } from "@/api/client";
import { roleLabel } from "@/lib/role-label";
import { ChatErrorBanner } from "@/components/common/chat-error-banner";
import { cn } from "@/lib/utils";

export interface AskFocus {
  reqId: string;
  statement?: string;
  threadId?: string;
}

interface StakeholderChatProps {
  simulationId: string;
  projectId?: string;
  graphId?: string;
  focus: AskFocus | null;
  onClearFocus: () => void;
  /** Saves an answer as a pinned comment on the focused requirement; null when pinning is unavailable. */
  onPin: ((persona: AgentProfile, text: string) => Promise<boolean>) | null;
  className?: string;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join("");
}

function textOf(message: UIMessage): string {
  return message.parts
    .map((part) => (part.type === "text" ? part.text : ""))
    .join("")
    .trim();
}

export function PersonaAvatar({ profile, size = "sm" }: { profile: AgentProfile; size?: "sm" | "lg" }) {
  const style = roleStyle(profile.role, profile.agent_id);
  return (
    <span
      aria-hidden
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-full font-semibold ring-1",
        style.avatar,
        size === "lg" ? "size-12 text-base" : "mt-0.5 size-7 text-[11px]",
      )}
    >
      {initials(profile.name)}
    </span>
  );
}

export function StakeholderChat({
  simulationId,
  projectId,
  graphId,
  focus,
  onClearFocus,
  onPin,
  className,
}: StakeholderChatProps) {
  const { t } = useT();
  const [profiles, setProfiles] = useState<AgentProfile[] | null>(null);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getProfilesRealtime(simulationId)
      .then((data) => {
        if (cancelled) return;
        setProfiles(data.profiles);
        setActiveId(data.profiles[0]?.agent_id ?? null);
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, [simulationId]);

  if (failed) {
    return <p className="p-6 text-center text-xs text-destructive">{t("step5.ask.loadFailed")}</p>;
  }
  if (!profiles) {
    return (
      <div className="flex flex-1 items-center justify-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="size-4 animate-spin" aria-hidden />
        {t("step5.loading")}
      </div>
    );
  }

  return (
    <div className={cn("flex min-h-0 flex-col", className)}>
      <div role="tablist" aria-label={t("step5.ask.pick")} className="flex gap-1.5 overflow-x-auto px-3 pt-3">
        {profiles.map((profile) => {
          const selected = profile.agent_id === activeId;
          const style = roleStyle(profile.role, profile.agent_id);
          return (
            <button
              key={profile.agent_id}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => setActiveId(profile.agent_id)}
              className={cn(
                "flex min-w-0 flex-1 items-center gap-2 rounded-xl border px-2.5 py-2 text-left transition-colors",
                selected ? "border-primary/50 bg-primary/5 ring-2 ring-primary/15" : "border-border/70 hover:bg-muted/50",
              )}
            >
              <PersonaAvatar profile={profile} />
              <span className="min-w-0">
                <span className="block truncate text-xs font-semibold">{profile.name}</span>
                <span className={cn("block truncate text-[10px] font-medium", style.text)}>{roleLabel(profile.role)}</span>
              </span>
            </button>
          );
        })}
      </div>

      {focus ? (
        <div className="mx-3 mt-2 flex items-center gap-2 rounded-lg border border-border/70 bg-muted/40 px-2.5 py-1.5 text-[11px]">
          <span className="text-muted-foreground">{t("step5.ask.about")}</span>
          <span className="font-mono font-semibold text-primary">{focus.reqId}</span>
          <button
            type="button"
            onClick={onClearFocus}
            aria-label={t("step5.ask.clearFocus")}
            className="ml-auto rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="size-3" aria-hidden />
          </button>
        </div>
      ) : null}

      {profiles.map((profile) => (
        <PersonaSession
          key={profile.agent_id}
          profile={profile}
          hidden={profile.agent_id !== activeId}
          simulationId={simulationId}
          projectId={projectId}
          graphId={graphId}
          focus={focus}
          onPin={onPin}
        />
      ))}
    </div>
  );
}

function PersonaSession({
  profile,
  hidden,
  simulationId,
  projectId,
  graphId,
  focus,
  onPin,
}: {
  profile: AgentProfile;
  hidden: boolean;
  simulationId: string;
  projectId?: string;
  graphId?: string;
  focus: AskFocus | null;
  onPin: StakeholderChatProps["onPin"];
}) {
  const { t, lang } = useT();
  const requestRef = useRef({ simulationId, projectId, graphId, lang, focus });
  useLayoutEffect(() => {
    requestRef.current = { simulationId, projectId, graphId, lang, focus };
  });

  const transport = useMemo(
    () =>
      // eslint-disable-next-line react-hooks/refs -- body() reads the ref when a request is sent, not during render.
      new DefaultChatTransport({
        fetch: localizedFetch,
        api: "/api/stakeholder-chat",
        body: () => {
          const { focus: current, ...context } = requestRef.current;
          return {
            agentId: profile.agent_id,
            context,
            ...(current ? { focus: current } : {}),
          };
        },
      }),
    [profile.agent_id],
  );

  const { messages, sendMessage, status, stop, error, regenerate, clearError } = useChat({
    id: `stakeholder-${simulationId}-${profile.agent_id}`,
    transport,
    onError: (failure) => console.error("Chat response failed", failure),
  });

  const [input, setInput] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [pinned, setPinned] = useState<Set<string>>(new Set());
  const scrollRef = useRef<HTMLDivElement>(null);
  const isBusy = status === "submitted" || status === "streaming";
  const awaitingReply = isBusy && messages[messages.length - 1]?.role === "user";

  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages, status]);

  const submit = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || isBusy) return;
    setInput("");
    void sendMessage({ text: trimmed });
  };

  const avatar = <PersonaAvatar profile={profile} />;

  return (
    <div className={cn("flex min-h-0 flex-1 flex-col", hidden && "hidden")}>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {messages.length === 0 ? (
          <div className="mx-auto flex max-w-sm flex-col items-center gap-4 pt-4 text-center">
            <PersonaAvatar profile={profile} size="lg" />
            <div className="space-y-1">
              <p className="font-heading text-sm font-semibold">{profile.name}</p>
              <p className="line-clamp-4 text-xs leading-relaxed text-muted-foreground">{profile.bio}</p>
            </div>
            <p className="text-[11px] text-muted-foreground">{t("step5.ask.memoryNote")}</p>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {messages.map((message, index) => {
              const finished = message.role === "assistant" && !(isBusy && index === messages.length - 1);
              const text = finished ? textOf(message) : "";
              return (
                <div key={message.id} className="flex flex-col gap-1.5">
                  <ChatMessage message={message} avatar={avatar} />
                  {finished && text && onPin ? (
                    <button
                      type="button"
                      disabled={pinned.has(message.id)}
                      onClick={async () => {
                        if (await onPin(profile, text)) setPinned((prev) => new Set(prev).add(message.id));
                      }}
                      className="ml-9 inline-flex items-center gap-1 self-start rounded-md px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-primary disabled:text-chart-3"
                    >
                      <Pin className="size-3" aria-hidden />
                      {pinned.has(message.id)
                        ? t("step5.ask.pinned")
                        : t("step5.ask.pin", { id: focus?.reqId ?? "" })}
                    </button>
                  ) : null}
                </div>
              );
            })}
            {awaitingReply ? (
              <p className="flex items-center gap-2 pl-9 text-xs text-muted-foreground">
                <Loader2 className="size-3 animate-spin" aria-hidden />
                {t("step5.ask.recalling", { name: profile.name })}
              </p>
            ) : null}
          </div>
        )}
      </div>

      {error ? (
        <ChatErrorBanner
          error={error}
          onRetry={() => {
            clearError();
            void regenerate();
          }}
          onDismiss={clearError}
          onEdit={() => {
            const lastQuestion = [...messages].reverse().find((item) => item.role === "user");
            const draft = lastQuestion?.parts.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n") ?? "";
            setInput((current) => current || draft);
            clearError();
            textareaRef.current?.focus();
          }}
        />
      ) : null}

      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit(input);
        }}
        className="shrink-0 p-3 pt-0"
      >
        <div className="flex items-end gap-2 rounded-xl border border-border bg-background p-2 transition-colors focus-within:border-primary/40 focus-within:ring-2 focus-within:ring-primary/15">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit(input);
              }
            }}
            rows={1}
            placeholder={t("step5.ask.placeholder", { name: profile.name })}
            aria-label={t("step5.ask.placeholder", { name: profile.name })}
            className="max-h-32 min-h-[38px] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none placeholder:text-muted-foreground"
          />
          {isBusy ? (
            <button
              type="button"
              onClick={stop}
              aria-label={t("agent.stop")}
              className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:bg-muted"
            >
              <Square className="size-3.5" aria-hidden />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              aria-label={t("agent.send")}
              className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
            >
              <ArrowUp className="size-4" aria-hidden />
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
