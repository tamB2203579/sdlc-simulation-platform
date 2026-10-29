"use client";

/**
 * One message bubble. User text is plain; assistant messages interleave text
 * with a chip per tool call, in the order the agent produced them.
 *
 * Every assistant turn is signed with the Agora mark, so a long transcript
 * still reads as one continuous voice.
 */

import Image from "next/image";
import type { UIMessage } from "ai";

import { MarkdownText } from "@/components/step4/markdown-text";
import { ToolActivity, type ToolState } from "@/components/step4/tool-activity";
import { cn } from "@/lib/utils";

type LoosePart = {
  type: string;
  text?: string;
  state?: string;
  input?: unknown;
  output?: unknown;
  errorText?: string;
};

function partsOf(message: UIMessage): LoosePart[] {
  return message.parts as unknown as LoosePart[];
}

export function ChatMessage({ message }: { message: UIMessage }) {
  const isUser = message.role === "user";
  const parts = partsOf(message);

  return (
    <div
      className={cn(
        "flex w-full items-start gap-2.5",
        isUser ? "justify-end" : "justify-start",
      )}
    >
      {isUser ? null : (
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
            return (
              <ToolActivity
                key={index}
                name={part.type.slice("tool-".length)}
                state={(part.state ?? "input-available") as ToolState}
                input={part.input}
                output={part.output}
                errorText={part.errorText}
              />
            );
          }

          return null;
        })}
      </div>
    </div>
  );
}
