/**
 * App-wide constants. Single source of truth — do not re-declare these values
 * (upload limits, allowed types, API base) anywhere else.
 */

export const APP_NAME = "Agora";
export const APP_DESCRIPTION =
  "Autonomous multi-agent SDLC simulation platform for software requirements specification.";

/** Base URL of the Flask backend. Override via NEXT_PUBLIC_API_BASE_URL. */
export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ??
  "http://localhost:5000";

/**
 * Draw.io server that edits diagrams and converts their PlantUML or Mermaid source to shapes.
 * Defaults to the drawio container on this machine so diagram content stays local;
 * NEXT_PUBLIC_DRAWIO_URL overrides it (https://embed.diagrams.net is the public one).
 */
export const DRAWIO_URL =
  process.env.NEXT_PUBLIC_DRAWIO_URL?.replace(/\/$/, "") ??
  "http://localhost:8081";

/** Draw.io in embed mode, talking JSON over postMessage. */
export const DRAWIO_EMBED_URL = `${DRAWIO_URL}/?embed=1&proto=json&spin=1&ui=min&noSaveBtn=1&noExitBtn=1&libraries=0`;

/** The only origin diagram messages are sent to or accepted from. */
export const DRAWIO_ORIGIN = new URL(DRAWIO_URL).origin;

/**
 * PlantUML rendering server (encodes diagram text into an image URL). Defaults to a plantuml-server
 * container on this machine so diagram text stays local; NEXT_PUBLIC_PLANTUML_URL overrides it.
 */
export const PLANTUML_URL =
  process.env.NEXT_PUBLIC_PLANTUML_URL?.replace(/\/$/, "") ??
  "http://localhost:8080";

/**
 * Accepted upload formats. Mirrors the backend whitelist in
 * backend/app/config.py (ALLOWED_EXTENSION). Keep the two in sync.
 */
export const ALLOWED_EXTENSIONS = ["txt", "md", "pdf", "docx"] as const;
export type AllowedExtension = (typeof ALLOWED_EXTENSIONS)[number];

/** MIME types matching ALLOWED_EXTENSIONS, for the <input accept> attribute. */
export const ALLOWED_MIME_TYPES: Record<AllowedExtension, string> = {
  txt: "text/plain",
  md: "text/markdown",
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
};

const DOTTED_EXTENSIONS = ALLOWED_EXTENSIONS.map((e) => `.${e}`);

/** `accept` attribute value for file inputs, e.g. ".txt,.md,.pdf,.docx". */
export const FILE_ACCEPT_ATTR = DOTTED_EXTENSIONS.join(",");

/** Human-readable list of accepted formats, e.g. ".txt, .md, .pdf, .docx". */
export const ALLOWED_EXTENSIONS_LABEL = DOTTED_EXTENSIONS.join(", ");

/** Max upload size — mirrors backend Config.MAX_CONTENT_LENGTH (50 MB). */
export const MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024;
export const MAX_FILE_SIZE_LABEL = "50 MB";
