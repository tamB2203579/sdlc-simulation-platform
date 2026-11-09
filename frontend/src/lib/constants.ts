/** App-wide constants; do not re-declare these values elsewhere. */

export const APP_NAME = "Agora";
export const APP_DESCRIPTION =
  "Autonomous multi-agent SDLC simulation platform for software requirements specification.";

/** Same-origin prefix for Flask routes. */
export const API_BASE_URL = "/flask";

/** Draw.io in embed mode, talking JSON over postMessage. */
export const DRAWIO_EMBED_URL = "/drawio/?embed=1&proto=json&spin=1&ui=min&noSaveBtn=1&noExitBtn=1&libraries=0";

/** Same-origin prefix for PlantUML SVG requests. */
export const PLANTUML_URL = "/plantuml";

/** Accepted upload formats; keep in sync with ALLOWED_EXTENSION in backend/app/config.py. */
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
