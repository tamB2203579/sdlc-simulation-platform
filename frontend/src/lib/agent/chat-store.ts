/**
 * MongoDB persistence for Step 4 report-agent conversations.
 *
 * One document per conversation, keyed by the UUID the browser generates:
 *
 *   report_chat_threads {
 *     _id: <uuid>, simulationId, title, createdAt, updatedAt,
 *     messageCount, messages: UIMessage[]
 *   }
 *
 * The connection is configured by MONGODB_URI and MONGODB_DB in the frontend
 * `.env`; when either is missing the store falls back to a local mongod so
 * chat history keeps working without configuration. The client is cached on
 * globalThis so Next.js dev reloads reuse one connection pool.
 */

import { randomUUID } from "node:crypto";

import { MongoClient, type Collection } from "mongodb";
import type { UIMessage } from "ai";

import type { ChatThreadDetail, ChatThreadSummary } from "./chat-types";

const FALLBACK_URI = "mongodb://127.0.0.1:27017";
const FALLBACK_DB = "agora";
const COLLECTION = "report_chat_threads";

interface ChatThreadDoc {
  _id: string;
  simulationId: string;
  title: string;
  createdAt: Date;
  updatedAt: Date;
  messageCount: number;
  messages: UIMessage[];
}

const globalForMongo = globalThis as unknown as {
  __agoraChatMongo?: Promise<MongoClient>;
  __agoraChatIndexes?: Promise<void>;
};

function mongoUri(): string {
  return process.env.MONGODB_URI?.trim() || FALLBACK_URI;
}

function mongoDbName(): string {
  return process.env.MONGODB_DB?.trim() || FALLBACK_DB;
}

function clientPromise(): Promise<MongoClient> {
  if (!globalForMongo.__agoraChatMongo) {
    const client = new MongoClient(mongoUri(), {
      connectTimeoutMS: 3_000,
      serverSelectionTimeoutMS: 3_000,
    });
    globalForMongo.__agoraChatMongo = client.connect().catch((error) => {
      delete globalForMongo.__agoraChatMongo;
      void client.close().catch(() => {});
      throw error;
    });
  }
  return globalForMongo.__agoraChatMongo;
}

async function threads(): Promise<Collection<ChatThreadDoc>> {
  const client = await clientPromise();
  const collection = client
    .db(mongoDbName())
    .collection<ChatThreadDoc>(COLLECTION);

  if (!globalForMongo.__agoraChatIndexes) {
    globalForMongo.__agoraChatIndexes = collection
      .createIndex({ simulationId: 1, updatedAt: -1 })
      .then(() => undefined)
      .catch((error) => {
        delete globalForMongo.__agoraChatIndexes;
        throw error;
      });
  }
  await globalForMongo.__agoraChatIndexes;

  return collection;
}

/** The first user text in the conversation, trimmed to a row-sized title. */
function deriveTitle(messages: readonly UIMessage[]): string {
  for (const message of messages) {
    if (message.role !== "user") continue;
    const text = message.parts
      .map((part) => (part.type === "text" ? part.text : ""))
      .join(" ")
      .replace(/\s+/g, " ")
      .trim();
    if (!text) continue;
    return text.length > 80 ? `${text.slice(0, 77)}…` : text;
  }
  return "";
}

/**
 * Persist the conversation as it stands before a new answer streams.
 *
 * The browser sends the whole UI history on every turn, so replacing
 * `messages` (rather than appending) is idempotent and makes a regenerate drop
 * the answer it replaced. Ids inside the array keep the client's message keys.
 */
export async function saveUserTurn(
  threadId: string,
  simulationId: string,
  messages: UIMessage[],
): Promise<void> {
  const collection = await threads();
  const now = new Date();
  await collection.updateOne(
    { _id: threadId },
    {
      $set: {
        simulationId,
        messages,
        messageCount: messages.length,
        updatedAt: now,
      },
      $setOnInsert: { createdAt: now, title: deriveTitle(messages) },
    },
    { upsert: true },
  );
}

/** Append the finished assistant reply (text + tool parts) to its thread. */
export async function appendAssistantTurn(
  threadId: string,
  simulationId: string,
  message: UIMessage,
): Promise<void> {
  const collection = await threads();
  const now = new Date();
  // `responseMessage` can arrive without an id; React needs a stable key when
  // the conversation is replayed on the next visit.
  const stored: UIMessage = message.id ? message : { ...message, id: randomUUID() };
  await collection.updateOne(
    { _id: threadId },
    {
      $push: { messages: stored },
      $inc: { messageCount: 1 },
      $set: { updatedAt: now },
      $setOnInsert: {
        simulationId,
        title: "",
        createdAt: now,
      },
    },
    { upsert: true },
  );
}

function toSummary(
  doc: Pick<ChatThreadDoc, "_id" | "title" | "updatedAt" | "messageCount">,
): ChatThreadSummary {
  return {
    id: doc._id,
    title: doc.title,
    updatedAt: doc.updatedAt.toISOString(),
    messageCount: doc.messageCount ?? 0,
  };
}

/** Newest conversations first, without their message bodies. */
export async function listChatThreads(
  simulationId: string,
  limit = 50,
): Promise<ChatThreadSummary[]> {
  const collection = await threads();
  const docs = await collection
    .find(
      { simulationId },
      { projection: { title: 1, updatedAt: 1, messageCount: 1 } },
    )
    .sort({ updatedAt: -1 })
    .limit(limit)
    .toArray();

  return docs.map(toSummary);
}

/**
 * Rename one conversation, scoped to its simulation.
 *
 * `updatedAt` is deliberately left alone: a rename is not activity, so it must
 * not reorder the history list.
 */
export async function renameChatThread(
  threadId: string,
  simulationId: string,
  title: string,
): Promise<ChatThreadSummary | null> {
  const collection = await threads();
  const doc = await collection.findOneAndUpdate(
    { _id: threadId, simulationId },
    { $set: { title } },
    {
      returnDocument: "after",
      projection: { title: 1, updatedAt: 1, messageCount: 1 },
    },
  );
  return doc ? toSummary(doc) : null;
}

/** Delete one conversation, scoped to its simulation. */
export async function deleteChatThread(
  threadId: string,
  simulationId: string,
): Promise<boolean> {
  const collection = await threads();
  const result = await collection.deleteOne({ _id: threadId, simulationId });
  return result.deletedCount === 1;
}

export async function getChatThread(
  threadId: string,
  simulationId: string,
): Promise<ChatThreadDetail | null> {
  const collection = await threads();
  const doc = await collection.findOne({ _id: threadId, simulationId });
  if (!doc) return null;

  return {
    id: doc._id,
    simulationId: doc.simulationId,
    title: doc.title,
    createdAt: doc.createdAt.toISOString(),
    updatedAt: doc.updatedAt.toISOString(),
    messageCount: doc.messageCount,
    messages: doc.messages ?? [],
  };
}
