"use client";

/**
 * CodeMirror 6 wrapper for the SRS markdown.
 *
 * The document is written imperatively: while the compiler streams chapters the
 * value only ever grows, and dispatching just the appended tail keeps the scroll
 * position and caret stable (a controlled `value` prop would replace the whole
 * document on every poll).
 *
 * `[FR-001]`-style requirement tokens are decorated so they look like the preview badges and
 * stay clickable, which is the Edit-side half of the graph sync.
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import { markdown } from "@codemirror/lang-markdown";
import {
  Decoration,
  EditorView,
  ViewPlugin,
  type DecorationSet,
  type ViewUpdate,
} from "@codemirror/view";
import { RangeSetBuilder } from "@codemirror/state";

import type { CodeMirrorEditorProps } from "@/components/step4/types";
import { REQ_ID_PATTERN } from "@/lib/report/review";

const BADGE_SOURCE = REQ_ID_PATTERN.source;

function buildDecorations(view: EditorView): DecorationSet {
  const builder = new RangeSetBuilder<Decoration>();
  for (const range of view.visibleRanges) {
    const text = view.state.doc.sliceString(range.from, range.to);
    const pattern = new RegExp(BADGE_SOURCE, "g");
    let match: RegExpExecArray | null;
    while ((match = pattern.exec(text)) !== null) {
      const from = range.from + match.index;
      const to = from + match[0].length;
      builder.add(
        from,
        to,
        Decoration.mark({
          class: "cm-srs-badge",
          attributes: { "data-req-id": match[0].slice(1, -1) },
        }),
      );
    }
  }
  return builder.finish();
}

const badgeHighlighter = ViewPlugin.fromClass(
  class {
    decorations: DecorationSet;
    constructor(view: EditorView) {
      this.decorations = buildDecorations(view);
    }
    update(update: ViewUpdate) {
      if (update.docChanged || update.viewportChanged) {
        this.decorations = buildDecorations(update.view);
      }
    }
  },
  { decorations: (plugin) => plugin.decorations },
);

const editorTheme = EditorView.theme({
  "&": {
    height: "100%",
    backgroundColor: "transparent",
    fontSize: "13px",
  },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": {
    overflow: "auto",
    fontFamily: "var(--font-jetbrains-mono), ui-monospace, monospace",
    lineHeight: "1.7",
  },
  ".cm-content": { padding: "14px 0", caretColor: "currentColor" },
  ".cm-line": { padding: "0 16px" },
  ".cm-gutters": { display: "none" },
  ".cm-srs-badge": {
    borderRadius: "4px",
    padding: "1px 4px",
    backgroundColor: "color-mix(in srgb, var(--primary) 12%, transparent)",
    color: "var(--primary)",
    fontWeight: "600",
    cursor: "pointer",
  },
});

export default function CodeMirrorEditor({
  value,
  readOnly,
  onChange,
  onReqClick,
  jumpTo,
}: CodeMirrorEditorProps) {
  const viewRef = useRef<EditorView | null>(null);
  const valueRef = useRef(value);
  const reqClickRef = useRef(onReqClick);
  const [ready, setReady] = useState(false);

  useLayoutEffect(() => {
    valueRef.current = value;
    reqClickRef.current = onReqClick;
  });

  const applyValue = useCallback((next: string) => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    if (current === next) return;

    if (next.startsWith(current)) {
      view.dispatch({ changes: { from: current.length, insert: next.slice(current.length) } });
    } else if (current.startsWith(next)) {
      view.dispatch({ changes: { from: next.length, to: current.length } });
    } else {
      view.dispatch({ changes: { from: 0, to: current.length, insert: next } });
    }
  }, []);

  const handleCreate = useCallback(
    (view: EditorView) => {
      viewRef.current = view;
      view.dispatch({ changes: { from: 0, insert: valueRef.current } });
      setReady(true);
    },
    [],
  );

  useEffect(() => {
    if (ready) applyValue(value);
  }, [applyValue, ready, value]);

  // Outline click while editing: put the caret on the chapter heading and
  // scroll it to the top instead of switching the user out of edit mode.
  useEffect(() => {
    const view = viewRef.current;
    if (!ready || !view || !jumpTo) return;
    const heading = `## ${jumpTo.title}`;
    const index = view.state.doc.toString().indexOf(heading);
    if (index < 0) return;
    view.dispatch({
      selection: { anchor: index },
      effects: EditorView.scrollIntoView(index, { y: "start" }),
    });
  }, [jumpTo, ready]);

  return (
    <CodeMirror
      height="100%"
      className="h-full min-h-0 overflow-hidden"
      theme="none"
      basicSetup={{
        lineNumbers: false,
        foldGutter: false,
        highlightActiveLine: false,
        highlightActiveLineGutter: false,
        autocompletion: false,
        bracketMatching: false,
        closeBrackets: false,
        searchKeymap: false,
      }}
      editable={!readOnly}
      readOnly={readOnly}
      extensions={[
        markdown(),
        EditorView.lineWrapping,
        badgeHighlighter,
        editorTheme,
        // eslint-disable-next-line react-hooks/refs -- the handler reads the ref on mousedown, not during render.
        EditorView.domEventHandlers({
          mousedown(event) {
            const target = event.target as HTMLElement | null;
            const badge = target?.closest?.("[data-req-id]") as HTMLElement | null;
            if (!badge) return false;
            const reqId = badge.getAttribute("data-req-id");
            if (!reqId) return false;
            event.preventDefault();
            reqClickRef.current?.(reqId);
            return true;
          },
        }),
      ]}
      onCreateEditor={handleCreate}
      onChange={onChange}
    />
  );
}
