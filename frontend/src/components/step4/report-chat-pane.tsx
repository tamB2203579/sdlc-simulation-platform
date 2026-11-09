"use client";

/**
 * Middle pane — the conversation with the report agent.
 *
 * Same card surface as every other workspace panel, without a header: the
 * transcript starts straight away and the agent is signed by the Agora mark on
 * each reply (see `ChatMessage`), which is the only logo in the pane.
 *
 * Conversations are saved in MongoDB by `/api/chat` (one document per
 * UUID generated when a chat starts). The small toolbar in the corner opens the
 * saved chats for this simulation or starts a new one.
 *
 * The transport keeps a ref to the latest context (simulation, project, graph,
 * language) so switching EN/VI mid-conversation changes the agent's answer
 * language without resetting the message history.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useChat } from "@ai-sdk/react";
import { toast } from "sonner";
import { DefaultChatTransport, type UIMessage } from "ai";
import {
  ArrowRight,
  ArrowUp,
  Check,
  Clock3,
  Loader2,
  Pencil,
  Plus,
  RotateCcw,
  Square,
  Trash2,
  X,
} from "lucide-react";

import {
  applyAllProposals,
  asRewriteProposal,
  readyProposalCount,
} from "@/components/step4/agent-tool-results";
import { ChatMessage } from "@/components/step4/chat-message";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import type {
  ChatSessionProps,
  ReportChatPaneProps,
  SuggestionContext,
} from "@/components/step4/types";
import type { AgentSelection } from "@/lib/agent/context";
import { CHAT_TITLE_MAX_LENGTH } from "@/lib/agent/chat-types";
import type {
  ChatThreadDetail,
  ChatThreadListResponse,
  ChatThreadResponse,
  ChatThreadSummary,
  ChatThreadSummaryResponse,
} from "@/lib/agent/chat-types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Suggestion buttons shown when the model cannot write starters (no overview
 * yet, gateway down). The normal path is `/api/chat/suggestions`.
 */
const FALLBACK_SUGGESTIONS = ["topics", "summary", "constraints"] as const;

/** Longest editor SRS sent with a turn; matches AGENT_LIMITS.maxSrsChars on the server. */
const SRS_CONTEXT_MAX_CHARS = 280_000;

/** Same shape as ChatGPT conversation ids: a UUID per chat. */
function newThreadId(): string {
  return crypto.randomUUID();
}

async function fetchThreads(simulationId: string): Promise<ChatThreadSummary[]> {
  const response = await fetch(
    `/api/chat/threads?simulationId=${encodeURIComponent(simulationId)}`,
    { cache: "no-store" },
  );
  if (!response.ok) throw new Error("Could not load chat history");
  const data = (await response.json()) as ChatThreadListResponse;
  return data.threads;
}

async function fetchThread(
  threadId: string,
  simulationId: string,
): Promise<ChatThreadDetail> {
  const response = await fetch(
    `/api/chat/threads/${encodeURIComponent(threadId)}?simulationId=${encodeURIComponent(simulationId)}`,
    { cache: "no-store" },
  );
  if (!response.ok) throw new Error("Could not load the chat");
  const data = (await response.json()) as ChatThreadResponse;
  return data.thread;
}

async function renameThread(
  threadId: string,
  simulationId: string,
  title: string,
): Promise<ChatThreadSummary> {
  const response = await fetch(
    `/api/chat/threads/${encodeURIComponent(threadId)}?simulationId=${encodeURIComponent(simulationId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    },
  );
  if (!response.ok) throw new Error("Could not rename the chat");
  const data = (await response.json()) as ChatThreadSummaryResponse;
  return data.thread;
}

async function deleteThread(
  threadId: string,
  simulationId: string,
): Promise<void> {
  const response = await fetch(
    `/api/chat/threads/${encodeURIComponent(threadId)}?simulationId=${encodeURIComponent(simulationId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) throw new Error("Could not delete the chat");
}

/** Starter questions written from the run overview; an empty list means "use the fallback". */
async function fetchSuggestions(
  context: SuggestionContext,
  signal: AbortSignal,
): Promise<string[]> {
  const response = await fetch("/api/chat/suggestions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ context }),
    signal,
  });
  if (!response.ok) throw new Error("Could not load suggestions");
  const data = (await response.json()) as { suggestions?: unknown };
  if (!Array.isArray(data.suggestions)) return [];
  return data.suggestions
    .filter((item): item is string => typeof item === "string" && item.trim() !== "")
    .slice(0, 3);
}

function formatWhen(iso: string, lang: "en" | "vi"): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(lang === "vi" ? "vi-VN" : "en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ReportChatPane({
  simulationId,
  projectId,
  graphId,
  className,
  inert,
  suggestions = true,
  minApplyAllProposals = 1,
}: ReportChatPaneProps) {
  const { t, lang } = useT();

  const [threadId, setThreadId] = useState(newThreadId);
  // `null` while the newest saved conversation is still loading.
  const [initialMessages, setInitialMessages] = useState<UIMessage[] | null>(null);
  const [threads, setThreads] = useState<ChatThreadSummary[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [openingThread, setOpeningThread] = useState(false);
  const [busy, setBusy] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [rowBusy, setRowBusy] = useState(false);

  const toolbarRef = useRef<HTMLDivElement | null>(null);

  // History edits wait while an answer streams or another edit is in flight.
  const actionsDisabled = busy || openingThread || rowBusy;

  // Open with the newest conversation for this simulation (ChatGPT-style), or
  // an empty draft when there is nothing saved yet.
  useEffect(() => {
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a new simulation starts from an empty draft while its history loads.
    setThreadId(newThreadId());
    setInitialMessages(null);
    setThreads([]);
    setHistoryOpen(false);
    setRenamingId(null);
    setPendingDeleteId(null);

    void (async () => {
      try {
        const list = await fetchThreads(simulationId);
        if (cancelled) return;
        setThreads(list);
        if (list.length === 0) {
          setInitialMessages([]);
          return;
        }
        const thread = await fetchThread(list[0].id, simulationId);
        if (cancelled) return;
        setThreadId(thread.id);
        setInitialMessages(thread.messages);
      } catch {
        // History is a convenience: a MongoDB outage must not block chat.
        if (!cancelled) {
          setThreads([]);
          setInitialMessages([]);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [simulationId]);

  const refreshHistory = useCallback(async () => {
    try {
      setThreads(await fetchThreads(simulationId));
    } catch {
      /* keep the previous list */
    }
  }, [simulationId]);

  const openThread = useCallback(
    async (id: string) => {
      setHistoryOpen(false);
      if (id === threadId) return;
      setOpeningThread(true);
      try {
        const thread = await fetchThread(id, simulationId);
        setThreadId(thread.id);
        setInitialMessages(thread.messages);
      } catch {
        /* keep the current conversation on screen */
      } finally {
        setOpeningThread(false);
      }
    },
    [simulationId, threadId],
  );

  const startNewChat = useCallback(() => {
    setHistoryOpen(false);
    setThreadId(newThreadId());
    setInitialMessages([]);
    setRenamingId(null);
    setPendingDeleteId(null);
  }, []);

  const startRename = (thread: ChatThreadSummary) => {
    setPendingDeleteId(null);
    setRenamingId(thread.id);
    setRenameDraft(thread.title);
  };

  const cancelRename = () => {
    setRenamingId(null);
    setRenameDraft("");
  };

  const commitRename = useCallback(async () => {
    if (!renamingId) return;
    const title = renameDraft.replace(/\s+/g, " ").trim();
    if (!title) return;

    const id = renamingId;
    setRenamingId(null);
    setRenameDraft("");
    setRowBusy(true);
    // Optimistic: the popover updates immediately, the server is reconciled
    // below (or the list is reloaded if the PATCH fails).
    setThreads((prev) =>
      prev.map((thread) => (thread.id === id ? { ...thread, title } : thread)),
    );
    try {
      const updated = await renameThread(id, simulationId, title);
      setThreads((prev) =>
        prev.map((thread) => (thread.id === id ? updated : thread)),
      );
    } catch {
      await refreshHistory();
    } finally {
      setRowBusy(false);
    }
  }, [refreshHistory, renameDraft, renamingId, simulationId]);

  const removeThread = useCallback(
    async (id: string) => {
      setPendingDeleteId(null);
      setRowBusy(true);
      const snapshot = threads;
      setThreads((prev) => prev.filter((thread) => thread.id !== id));
      try {
        await deleteThread(id, simulationId);
        if (id === threadId) startNewChat();
      } catch {
        setThreads(snapshot);
      } finally {
        setRowBusy(false);
      }
    },
    [simulationId, startNewChat, threadId, threads],
  );

  // Close the history popover on an outside click or Escape.
  useEffect(() => {
    if (!historyOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!toolbarRef.current?.contains(event.target as Node)) {
        setHistoryOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setHistoryOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [historyOpen]);

  return (
    <section
      aria-label={t("step4.chat.title")}
      className={cn(
        "min-h-0 flex-col overflow-hidden rounded-xl bg-card ring-1 ring-foreground/10",
        className,
      )}
      inert={inert}
    >
      <div
        ref={toolbarRef}
        className="relative flex shrink-0 items-center justify-end gap-1 px-3 pt-2"
      >
        <button
          type="button"
          onClick={() => setHistoryOpen((open) => !open)}
          disabled={busy || openingThread}
          aria-label={t("step4.chat.history")}
          title={t("step4.chat.history")}
          aria-expanded={historyOpen}
          className="inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
        >
          {openingThread ? (
            <Loader2 className="size-4 animate-spin" aria-hidden />
          ) : (
            <Clock3 className="size-4" aria-hidden />
          )}
        </button>
        <button
          type="button"
          onClick={startNewChat}
          disabled={busy}
          aria-label={t("step4.chat.newChat")}
          title={t("step4.chat.newChat")}
          className="inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Plus className="size-4" aria-hidden />
        </button>

        {historyOpen ? (
          <div className="absolute right-3 top-full z-20 mt-1 w-72 overflow-hidden rounded-xl bg-card shadow-lg ring-1 ring-foreground/10">
            <p className="px-3 pb-1 pt-2.5 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
              {t("step4.chat.history")}
            </p>
            {threads.length === 0 ? (
              <p className="px-3 pb-3 pt-1 text-xs leading-relaxed text-muted-foreground">
                {t("step4.chat.historyEmpty")}
              </p>
            ) : (
              <div className="max-h-72 overflow-y-auto pb-1">
                {threads.map((thread) => {
                  const isRenaming = renamingId === thread.id;
                  const isConfirmingDelete = pendingDeleteId === thread.id;

                  return (
                    <div
                      key={thread.id}
                      className={cn(
                        "group flex items-center gap-1 pr-1.5 transition-colors hover:bg-muted/60",
                        thread.id === threadId && "bg-muted/50",
                      )}
                    >
                      {isRenaming ? (
                        <form
                          onSubmit={(event) => {
                            event.preventDefault();
                            void commitRename();
                          }}
                          className="flex min-w-0 flex-1 items-center gap-1 px-2 py-1.5"
                        >
                          <input
                            autoFocus
                            value={renameDraft}
                            onChange={(event) => setRenameDraft(event.target.value)}
                            onFocus={(event) => event.currentTarget.select()}
                            onKeyDown={(event) => {
                              if (event.key === "Escape") {
                                event.preventDefault();
                                event.stopPropagation();
                                cancelRename();
                              }
                            }}
                            maxLength={CHAT_TITLE_MAX_LENGTH}
                            aria-label={t("step4.chat.rename")}
                            placeholder={t("step4.chat.untitled")}
                            className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1 text-sm outline-none focus:border-primary/40 focus:ring-2 focus:ring-primary/15"
                          />
                          <button
                            type="submit"
                            disabled={rowBusy || !renameDraft.trim()}
                            aria-label={t("step4.chat.save")}
                            title={t("step4.chat.save")}
                            className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            <Check className="size-3.5" aria-hidden />
                          </button>
                          <button
                            type="button"
                            onClick={cancelRename}
                            aria-label={t("step4.chat.cancel")}
                            title={t("step4.chat.cancel")}
                            className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                          >
                            <X className="size-3.5" aria-hidden />
                          </button>
                        </form>
                      ) : isConfirmingDelete ? (
                        <div className="flex min-w-0 flex-1 items-center gap-1 px-3 py-2">
                          <span className="min-w-0 flex-1 truncate text-xs text-destructive">
                            {t("step4.chat.deleteConfirm")}
                          </span>
                          <button
                            type="button"
                            onClick={() => void removeThread(thread.id)}
                            disabled={rowBusy}
                            aria-label={t("step4.chat.delete")}
                            title={t("step4.chat.delete")}
                            className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-destructive transition-colors hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            <Check className="size-3.5" aria-hidden />
                          </button>
                          <button
                            type="button"
                            onClick={() => setPendingDeleteId(null)}
                            aria-label={t("step4.chat.cancel")}
                            title={t("step4.chat.cancel")}
                            className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                          >
                            <X className="size-3.5" aria-hidden />
                          </button>
                        </div>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => void openThread(thread.id)}
                            className="flex min-w-0 flex-1 flex-col gap-0.5 px-3 py-2 text-left"
                          >
                            <span className="truncate text-sm font-medium">
                              {thread.title || t("step4.chat.untitled")}
                            </span>
                            <span className="text-[11px] text-muted-foreground">
                              {formatWhen(thread.updatedAt, lang)} ·{" "}
                              {t("step4.chat.messageCount", { count: thread.messageCount })}
                            </span>
                          </button>
                          <div className="flex shrink-0 items-center gap-0.5 opacity-60 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100">
                            <button
                              type="button"
                              onClick={() => startRename(thread)}
                              disabled={actionsDisabled}
                              aria-label={t("step4.chat.rename")}
                              title={t("step4.chat.rename")}
                              className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <Pencil className="size-3.5" aria-hidden />
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRenamingId(null);
                                setPendingDeleteId(thread.id);
                              }}
                              disabled={actionsDisabled}
                              aria-label={t("step4.chat.delete")}
                              title={t("step4.chat.delete")}
                              className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <Trash2 className="size-3.5" aria-hidden />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ) : null}
      </div>

      {initialMessages === null ? (
        <div className="flex min-h-0 flex-1 items-center justify-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {t("step4.chat.loading")}
        </div>
      ) : (
        <ChatSession
          key={threadId}
          threadId={threadId}
          simulationId={simulationId}
          projectId={projectId}
          graphId={graphId}
          initialMessages={initialMessages}
          suggestions={suggestions}
          minApplyAllProposals={minApplyAllProposals}
          onBusyChange={setBusy}
          onFinished={refreshHistory}
        />
      )}
    </section>
  );
}

function ChatSession({
  threadId,
  simulationId,
  projectId,
  graphId,
  initialMessages,
  suggestions: showSuggestions,
  minApplyAllProposals,
  onBusyChange,
  onFinished,
}: ChatSessionProps) {
  const { t, lang } = useT();
  const { pendingAgent, consumeAgent, report } = useSrsSync();
  const rejectionStorageKey = `agora:rejected-rewrites:${threadId}`;
  const [rejectedProposals, setRejectedProposals] = useState<Set<string>>(() => {
    try {
      const ids: unknown = JSON.parse(localStorage.getItem(rejectionStorageKey) ?? "[]");
      return new Set(Array.isArray(ids) ? ids.filter((id): id is string => typeof id === "string") : []);
    } catch {
      return new Set();
    }
  });

  const rejectProposal = (id: string) => {
    const next = new Set(rejectedProposals).add(id);
    setRejectedProposals(next);
    try {
      localStorage.setItem(rejectionStorageKey, JSON.stringify([...next]));
    } catch {
      // Rejection still works in this session when browser storage is unavailable.
    }
  };

  const contextRef = useRef({ simulationId, projectId, graphId, lang });

  // Editor changes stay in the browser, so every turn carries the current text
  // for the agent's SRS tools; an oversized document falls back to the compiled copy.
  const srsMarkdownRef = useRef(report.markdown);
  // The agent works on the template open in the editor, not just the latest one.
  const reportIdRef = useRef<string | null>(report.reportId);

  useLayoutEffect(() => {
    contextRef.current = { simulationId, projectId, graphId, lang };
    srsMarkdownRef.current = report.markdown;
    reportIdRef.current = report.reportId;
  });

  // A selection-triggered turn carries its passage once, on the request it
  // starts; the transport reads and clears it so later turns stay plain.
  const selectionRef = useRef<AgentSelection | null>(null);

  const transport = useMemo(
    () =>
      // eslint-disable-next-line react-hooks/refs -- body() reads the refs when a request is sent, not during render.
      new DefaultChatTransport({
        api: "/api/chat",
        body: () => {
          const selection = selectionRef.current;
          selectionRef.current = null;
          const srsMarkdown = srsMarkdownRef.current;
          const reportId = reportIdRef.current;
          return {
            threadId,
            context: {
              ...contextRef.current,
              ...(selection ? { selection } : {}),
              ...(reportId ? { reportId } : {}),
              ...(srsMarkdown && srsMarkdown.length <= SRS_CONTEXT_MAX_CHARS
                ? { srsMarkdown }
                : {}),
            },
          };
        },
      }),
    [threadId],
  );

  const { messages, sendMessage, status, stop, error, regenerate, clearError } = useChat({
    id: threadId,
    messages: initialMessages,
    transport,
    onFinish: () => onFinished(),
  });

  const [input, setInput] = useState("");
  const [suggestions, setSuggestions] = useState<string[] | null>(null);
  const [suggestionsFailed, setSuggestionsFailed] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const isBusy = status === "submitted" || status === "streaming";
  const isEmpty = messages.length === 0;
  // Until the agent's first token arrives, the transcript is still the user's
  // own message: show a quiet "thinking" line where the reply will appear.
  const awaitingReply = isBusy && messages[messages.length - 1]?.role === "user";

  useEffect(() => {
    onBusyChange(isBusy);
  }, [isBusy, onBusyChange]);

  // Selections from the SRS editor arrive as finished prompts. While the agent is
  // answering, they wait here and are sent one at a time, oldest first.
  const [queued, setQueued] = useState<{ prompt: string; selection: AgentSelection }[]>([]);
  // Set between sending a request and the agent turning busy, so the next one waits for it.
  const sendingRef = useRef(false);
  // Requests already taken, so an effect that runs twice (StrictMode) cannot queue one again.
  const takenRef = useRef(new Set<string>());

  useEffect(() => {
    if (!pendingAgent.length) return;
    consumeAgent();
    const fresh = pendingAgent.filter(({ id }) => !takenRef.current.has(id));
    fresh.forEach(({ id }) => takenRef.current.add(id));
    if (!fresh.length) return;
    setQueued((current) => [...current, ...fresh.map(({ prompt, selection }) => ({ prompt, selection }))]);
  }, [consumeAgent, pendingAgent]);

  useEffect(() => {
    if (isBusy) sendingRef.current = false;
  }, [isBusy]);

  useEffect(() => {
    if (!queued.length || isBusy || sendingRef.current) return;
    const [next, ...rest] = queued;
    sendingRef.current = true;
    setQueued(rest);
    selectionRef.current = next.selection;
    void sendMessage({ text: next.prompt });
  }, [isBusy, queued, sendMessage]);

  // Starter questions are generated from the run overview, so they follow the
  // simulation and the interface language, never the conversation.
  useEffect(() => {
    if (!isEmpty || !showSuggestions) return;
    const controller = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- clears the old suggestions while new ones load.
    setSuggestions(null);
    setSuggestionsFailed(false);

    fetchSuggestions(contextRef.current, controller.signal)
      .then((list) => {
        if (controller.signal.aborted) return;
        if (list.length) setSuggestions(list);
        else setSuggestionsFailed(true);
      })
      .catch(() => {
        if (!controller.signal.aborted) setSuggestionsFailed(true);
      });

    return () => controller.abort();
  }, [isEmpty, lang, showSuggestions, simulationId]);

  // Keep the newest message in view.
  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages, status]);

  // Auto-grow the composer up to ~7 lines.
  useEffect(() => {
    const node = textareaRef.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 168)}px`;
  }, [input]);

  // Keep rejected proposals in the transcript and exclude them from "Apply all".
  const proposals = useMemo(
    () =>
      messages.flatMap((message) =>
        message.parts.flatMap((part, index) => {
          const id = "toolCallId" in part ? part.toolCallId : `${message.id}:${index}`;
          if (rejectedProposals.has(id)) return [];
          const done = part.type === "tool-rewrite_srs" && "state" in part && part.state === "output-available";
          const proposal = done && "output" in part ? asRewriteProposal(part.output) : null;
          return proposal ? [proposal] : [];
        }),
      ),
    [messages, rejectedProposals],
  );
  // Not while the agent streams: every token changes `messages`, and the bar is hidden then anyway.
  const readyCount = useMemo(
    () => (isBusy || !proposals.length ? 0 : readyProposalCount(report.markdown, proposals)),
    [isBusy, proposals, report.markdown],
  );

  // Applying edits the working copy only; the user keeps it with Save.
  const applyAll = () => {
    const result = applyAllProposals(report.markdown, proposals);
    if (!result.applied) return;
    report.edit(result.markdown);
    toast.success(t("agent.rewrite.appliedAllToast", { count: result.applied }));
  };

  const submit = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || isBusy) return;
    setInput("");
    void sendMessage({ text: trimmed });
  };

  // `null` while the model writes the starters; the translations are only the
  // safety net for when generation fails.
  const starterSuggestions =
    suggestions ??
    (suggestionsFailed
      ? FALLBACK_SUGGESTIONS.map((key) => t(`step4.chat.suggestions.${key}`))
      : null);

  return (
    <>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {isEmpty ? (
          <div className="mx-auto flex h-full max-w-sm flex-col justify-center gap-5">
            <div className="space-y-1 text-center">
              <h3 className="font-heading text-base font-semibold">
                {t("step4.chat.emptyTitle")}
              </h3>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {t("step4.chat.emptyDescription")}
              </p>
            </div>

            {!showSuggestions ? null : starterSuggestions === null ? (
              <div
                aria-hidden
                className="divide-y divide-border/70 overflow-hidden rounded-xl border border-border/70"
              >
                {[0, 1, 2].map((index) => (
                  <div
                    key={index}
                    className="flex items-center justify-between gap-3 px-3.5 py-3"
                  >
                    <span className="h-3.5 w-2/3 animate-pulse rounded bg-muted" />
                    <span className="size-3.5 animate-pulse rounded bg-muted" />
                  </div>
                ))}
              </div>
            ) : (
              <div className="divide-y divide-border/70 overflow-hidden rounded-xl border border-border/70">
                {starterSuggestions.map((text, index) => (
                  <button
                    key={`${index}-${text}`}
                    type="button"
                    onClick={() => submit(text)}
                    className="group flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-sm transition-colors hover:bg-muted/50"
                  >
                    <span className="min-w-0">{text}</span>
                    <ArrowRight
                      className="size-3.5 shrink-0 text-muted-foreground transition-all duration-200 group-hover:translate-x-0.5 group-hover:text-primary"
                      aria-hidden
                    />
                  </button>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {messages.map((message) => (
              <ChatMessage
                key={message.id}
                message={message}
                rejectedProposals={rejectedProposals}
                onRejectProposal={rejectProposal}
              />
            ))}
            {awaitingReply ? (
              <p className="flex items-center gap-2 pl-9 text-xs text-muted-foreground">
                <Loader2 className="size-3 animate-spin" aria-hidden />
                {t("agent.thinking")}
              </p>
            ) : null}
          </div>
        )}
      </div>

      {error ? (
        <div className="mx-4 mb-2 flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <span className="min-w-0 flex-1">
            {t("agent.error.stream")}
            {error.message ? ` — ${error.message}` : ""}
          </span>
          <button
            type="button"
            onClick={() => {
              clearError();
              void regenerate();
            }}
            className="inline-flex shrink-0 items-center gap-1 font-medium underline-offset-2 hover:underline"
          >
            <RotateCcw className="size-3" aria-hidden />
            {t("agent.retry")}
          </button>
          <button
            type="button"
            onClick={clearError}
            aria-label={t("agent.dismiss")}
            className="shrink-0"
          >
            <X className="size-3.5" aria-hidden />
          </button>
        </div>
      ) : null}

      {readyCount >= minApplyAllProposals && !isBusy ? (
        <div className="mx-3 mt-2 flex shrink-0 items-center justify-between gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 text-xs">
          <span className="text-foreground/80">{t("agent.rewrite.readyCount", { count: readyCount })}</span>
          <button
            type="button"
            onClick={applyAll}
            className="inline-flex shrink-0 items-center gap-1 rounded-md bg-primary px-2.5 py-1 font-medium text-primary-foreground transition-opacity hover:opacity-90"
          >
            <Check className="size-3.5" aria-hidden />
            {t("agent.rewrite.applyAll")}
          </button>
        </div>
      ) : null}

      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit(input);
        }}
        className="shrink-0 p-3"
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
            placeholder={t("agent.placeholder")}
            aria-label={t("agent.placeholder")}
            className="max-h-[168px] min-h-[38px] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none placeholder:text-muted-foreground"
          />
          {isBusy ? (
            <button
              type="button"
              onClick={stop}
              aria-label={t("agent.stop")}
              title={t("agent.stop")}
              className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <Square className="size-3.5" aria-hidden />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              aria-label={t("agent.send")}
              title={t("agent.send")}
              className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-40"
            >
              <ArrowUp className="size-4" aria-hidden />
            </button>
          )}
        </div>
        <p className="mt-1.5 px-1 text-[11px] text-muted-foreground">{t("agent.hint")}</p>
      </form>
    </>
  );
}
