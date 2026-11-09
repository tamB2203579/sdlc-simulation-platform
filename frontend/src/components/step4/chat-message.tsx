"use client";

/**
 * One message bubble. User text is plain; assistant messages interleave text
 * with a chip per tool call, in the order the agent produced them.
 *
 * Every assistant turn is signed with the Agora mark, so a long transcript
 * still reads as one continuous voice.
 */

import { Fragment } from "react";
import Image from "next/image";
import type { UIMessage } from "ai";

import {
  asRewriteProposal,
  DiagramResultWatcher,
  RewriteProposalCard,
} from "@/components/step4/agent-tool-results";
import { MarkdownText } from "@/components/step4/markdown-text";
import { ToolActivity } from "@/components/step4/tool-activity";
import type { ChatMessageProps, LoosePart, ToolState } from "@/components/step4/types";
import { cn } from "@/lib/utils";

function partsOf(message: UIMessage): LoosePart[] {
  return message.parts as unknown as LoosePart[];
}

export function ChatMessage({ message, avatar, rejectedProposals, onRejectProposal }: ChatMessageProps) {
  const isUser = message.role === "user";
  const parts = partsOf(message);

  return (
    <div
      className={cn(
        "flex w-full items-start gap-2.5",
        isUser ? "justify-end" : "justify-start",
      )}
    >
      {isUser ? null : avatar ? (
        avatar
      ) : (
        <span
          aria-hidden
          className="mt-0.5 inline-flex size-7 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border bg-background p-0.5"
        >
          <Image
            src="/agora-logo.png"
            alt=""
            width={24}
            height={24}
            className="size-full object-contain"
          />
        </span>
      )}

      <div
        className={cn(
          "flex min-w-0 flex-col gap-2 rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed",
          isUser
            ? "max-w-[88%] rounded-tr-md bg-primary text-primary-foreground shadow-sm"
            : "max-w-[calc(100%-2.5rem)] rounded-tl-md border border-border/70 bg-muted/40 text-foreground",
        )}
      >
        {parts.map((part, index) => {
          if (part.type === "text") {
            if (!part.text) return null;
            return isUser ? (
              <p key={index} className="whitespace-pre-wrap break-words">
                {part.text}
              </p>
            ) : (
              <MarkdownText key={index} text={part.text} />
            );
          }

          if (part.type.startsWith("tool-")) {
            const name = part.type.slice("tool-".length);
            const state = (part.state ?? "input-available") as ToolState;
            const done = state === "output-available";

            const proposal = name === "rewrite_srs" && done ? asRewriteProposal(part.output) : null;
            if (proposal) {
              const id = part.toolCallId ?? `${message.id}:${index}`;
              return (
                <RewriteProposalCard
                  key={id}
                  proposal={proposal}
                  rejected={rejectedProposals?.has(id)}
                  onReject={onRejectProposal ? () => onRejectProposal(id) : undefined}
                />
              );
            }

            return (
              <Fragment key={index}>
                <ToolActivity
                  name={name}
                  state={state}
                  output={part.output}
                />
                {name === "generate_diagram" ? (
                  <DiagramResultWatcher state={state} output={part.output} />
                ) : null}
              </Fragment>
            );
          }

          return null;
        })}
      </div>
    </div>
  );
}
