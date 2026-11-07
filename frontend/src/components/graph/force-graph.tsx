"use client";

/**
 * D3 + SVG force-directed graph for the entity-relation topology.
 *
 * d3-force computes the layout (mutating node x/y in place); React renders the
 * SVG from those positions, re-painting on each simulation tick. d3-zoom drives
 * pan/zoom; pointer handlers drag individual nodes by pinning fx/fy. Nodes are
 * colored by entity type, edges are neutral, and hovering a node highlights its
 * immediate neighborhood (color is never the only cue — labels + a title carry
 * the meaning for assistive tech).
 */

import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type Simulation,
} from "d3-force";
import { select } from "d3-selection";
import {
  zoom,
  zoomIdentity,
  type ZoomBehavior,
  type ZoomTransform,
} from "d3-zoom";
import type { GraphColorFn, GraphLink, GraphNode } from "@/components/graph/types";

const NODE_RADIUS = 13;
const MAX_ZOOM = 3.5;

/** The pan/zoom that fits `nodes` (with a margin) in a width × height viewport; null when none is placed. */
function fitTransform(nodes: GraphNode[], width: number, height: number) {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const n of nodes) {
    if (n.x == null || n.y == null) continue;
    if (n.x < minX) minX = n.x;
    if (n.x > maxX) maxX = n.x;
    if (n.y < minY) minY = n.y;
    if (n.y > maxY) maxY = n.y;
  }
  if (!Number.isFinite(minX)) return null;

  const graphW = Math.max(maxX - minX, 1);
  const graphH = Math.max(maxY - minY, 1);
  // A narrow pane must be able to show the whole graph, so the fit may zoom
  // out past the scale a pinch gesture would allow.
  // The margin shrinks with the viewport: a fixed one took half of a short pane and left the graph tiny.
  const pad = Math.min(NODE_RADIUS + 60, NODE_RADIUS + Math.min(width, height) * 0.05);
  const k = Math.max(0.05, Math.min(MAX_ZOOM, (width - pad * 2) / graphW, (height - pad * 2) / graphH));
  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  return { k, x: width / 2 - k * cx, y: height / 2 - k * cy };
}

interface ProcessedLink extends GraphLink {
  isSelfLoop: boolean;
  curvature: number;
  pairTotal: number;
}

interface ForceGraphProps {
  nodes: GraphNode[];
  links: GraphLink[];
  colorForType: GraphColorFn;
  showEdgeLabels?: boolean;
  selectedNodeId?: string | null;
  selectedLinkId?: string | null;
  /** Nodes to highlight; every other node is dimmed. An empty value clears the focus. */
  focusNodeIds?: string[] | ReadonlySet<string> | null;
  /** Bumped on every focus request so repeating the same nodes re-triggers the zoom. */
  focusNonce?: number;
  onSelectNode?: (node: GraphNode) => void;
  onSelectLink?: (link: GraphLink) => void;
  onClearSelection?: () => void;
  className?: string;
}

/** Both endpoints are node refs once d3-force has initialized the links. */
function endpoint(value: string | GraphNode): GraphNode {
  return typeof value === "string" ? ({ id: value } as GraphNode) : value;
}

/** Imperative API exposed to parents (e.g. a "fit to view" button). */
export interface ForceGraphHandle {
  /** Pan/zoom so every node and edge fits within the viewport. */
  fitView: () => void;
}

export const ForceGraph = forwardRef<ForceGraphHandle, ForceGraphProps>(
  function ForceGraph(
    {
      nodes,
      links,
      colorForType,
      showEdgeLabels = true,
      selectedNodeId,
      selectedLinkId,
      focusNodeIds,
      focusNonce,
      onSelectNode,
      onSelectLink,
      onClearSelection,
      className,
    },
    ref,
  ) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const simRef = useRef<Simulation<GraphNode, ProcessedLink> | null>(null);
  const zoomRef = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const transformRef = useRef<ZoomTransform>(zoomIdentity);
  const fitAnimRef = useRef<number | null>(null);
  const sizeRef = useRef({ width: 0, height: 0 });
  const [, forceTick] = useState(0);
  const [transform, setTransform] = useState<ZoomTransform>(zoomIdentity);
  const [hovered, setHovered] = useState<string | null>(null);
  const dragRef = useRef<string | null>(null);
  const draggingRef = useRef(false);
  const downPosRef = useRef<{ x: number; y: number } | null>(null);

  // Compute multi-edge curvature and self-loop flags so parallel edges fan out cleanly.
  const data = useMemo(() => {
    const nodeIds = new Set(nodes.map((n) => n.id));
    // d3-force throws "node not found" for a link whose endpoint is absent from the
    // node list, so drop those links before they reach the simulation. Endpoints are
    // rewritten to ids because d3 replaces them with node objects in place, and a
    // stale object from the previous payload would pin an edge to the old layout.
    const linked = links.filter(
      (l) => nodeIds.has(endpoint(l.source).id) && nodeIds.has(endpoint(l.target).id),
    );
    const pairCount = new Map<string, number>();
    const pairIdx = new Map<string, number>();

    for (const l of linked) {
      const s = endpoint(l.source).id;
      const t = endpoint(l.target).id;
      if (s === t) continue;
      const key = s < t ? `${s}__${t}` : `${t}__${s}`;
      pairCount.set(key, (pairCount.get(key) ?? 0) + 1);
    }

    const processedLinks: ProcessedLink[] = linked.map((l) => {
      const s = endpoint(l.source).id;
      const t = endpoint(l.target).id;
      if (s === t) {
        return { ...l, source: s, target: t, isSelfLoop: true, curvature: 0, pairTotal: 1 };
      }
      const key = s < t ? `${s}__${t}` : `${t}__${s}`;
      const total = pairCount.get(key) ?? 1;
      const idx = pairIdx.get(key) ?? 0;
      pairIdx.set(key, idx + 1);

      let curvature = 0;
      if (total > 1) {
        const range = Math.min(0.5, 0.2 + total * 0.08);
        curvature = (idx / (total - 1) - 0.5) * range * 2;
        if (s > t) curvature = -curvature;
      }
      return { ...l, source: s, target: t, isSelfLoop: false, curvature, pairTotal: total };
    });

    return { nodes, links: processedLinks };
  }, [nodes, links]);

  // Track the container size (SVG scales to fill its panel). The layout does
  // not depend on it — see the simulation effect below.
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0].contentRect;
      sizeRef.current = { width: rect.width, height: rect.height };
      limitZoomOutRef.current();
    });
    observer.observe(svg);
    return () => observer.disconnect();
  }, []);

  // Run the force simulation; repaint React on every tick.
  //
  // One layout per graph payload: showing, hiding or resizing a pane must not
  // restart it. A restart re-heats the forces and the nodes drift for seconds,
  // sliding out of the frame that "fit view" just centred on them.
  useEffect(() => {
    const { width, height } = sizeRef.current;
    const sim = forceSimulation(data.nodes)
      .force(
        "link",
        forceLink<GraphNode, ProcessedLink>(data.links)
          .id((d) => d.id)
          .distance((d) => 115 + ((d.pairTotal || 1) - 1) * 35)
          .strength(0.45),
      )
      .force("charge", forceManyBody().strength(-320))
      .force("center", forceCenter(width / 2, height / 2))
      .force("collide", forceCollide(NODE_RADIUS + 22))
      // Central gravity pulls disconnected node clusters into a cohesive layout
      .force("x", forceX(width / 2).strength(0.055))
      .force("y", forceY(height / 2).strength(0.055))
      .stop();
    // Settle the layout before the first paint: animating it repainted every node on each of
    // ~300 ticks, which kept the page busy for half a minute on a few hundred nodes.
    sim.tick(Math.ceil(Math.log(sim.alphaMin()) / Math.log(1 - sim.alphaDecay())));
    sim.on("tick", () => forceTick((t) => t + 1));
    forceTick((t) => t + 1);
    simRef.current = sim;
    return () => {
      sim.stop();
      simRef.current = null;
    };
  }, [data]);

  // Wire up d3-zoom for pan/zoom on the SVG background.
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const behavior = zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.05, MAX_ZOOM])
      .filter((event) => !(event.target as Element).closest("[data-node]"))
      .on("zoom", (event) => {
        transformRef.current = event.transform;
        setTransform(event.transform);
      });
    zoomRef.current = behavior;
    select(svg).call(behavior);
    return () => {
      select(svg).on(".zoom", null);
      zoomRef.current = null;
    };
  }, []);

  // Cancel any in-flight fit animation when the component unmounts.
  useEffect(() => {
    return () => {
      if (fitAnimRef.current !== null) cancelAnimationFrame(fitAnimRef.current);
    };
  }, []);

  // Pan/zoom so the given nodes (with their edges) fit in the viewport, gliding
  // there over ~0.6s instead of snapping. The target is recomputed on every frame
  // because the layout keeps moving for a moment after a pane reveals or resizes;
  // the glide then lands on where the nodes really are.
  const fitNodes = useCallback((subset: GraphNode[]) => {
    const svg = svgRef.current;
    const behavior = zoomRef.current;
    // Measure live rather than trusting the state: a pane that was just shown or
    // resized already has its new box in the DOM before `size` catches up. A
    // hidden pane reports 0×0, and an unplaced graph has no bounds to fit.
    const rect = svg?.getBoundingClientRect();
    if (!svg || !behavior || !rect?.width || !rect.height) return;
    const width = rect.width;
    const height = rect.height;

    const targetNow = () => fitTransform(subset, width, height);

    if (!targetNow()) return;

    const start = transformRef.current;
    const duration = 600;
    const t0 = performance.now();
    const easeOutCubic = (p: number) => 1 - Math.pow(1 - p, 3);
    if (fitAnimRef.current !== null) cancelAnimationFrame(fitAnimRef.current);

    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / duration);
      const e = easeOutCubic(p);
      const target = targetNow();
      if (target) {
        const next = zoomIdentity
          .translate(
            start.x + (target.x - start.x) * e,
            start.y + (target.y - start.y) * e,
          )
          .scale(start.k + (target.k - start.k) * e);
        select(svg).call(behavior.transform, next);
      }
      fitAnimRef.current = p < 1 ? requestAnimationFrame(step) : null;
    };
    fitAnimRef.current = requestAnimationFrame(step);
  }, []);

  const fitView = useCallback(() => fitNodes(data.nodes), [fitNodes, data.nodes]);

  // Zooming out stops once the whole graph is in view: past that point there is only empty canvas.
  const limitZoomOut = useCallback(() => {
    const rect = svgRef.current?.getBoundingClientRect();
    const behavior = zoomRef.current;
    if (!behavior || !rect?.width || !rect.height) return;
    const fit = fitTransform(data.nodes, rect.width, rect.height);
    if (fit) behavior.scaleExtent([Math.min(fit.k, MAX_ZOOM), MAX_ZOOM]);
  }, [data.nodes]);
  const limitZoomOutRef = useRef(limitZoomOut);
  useEffect(() => {
    limitZoomOutRef.current = limitZoomOut;
    limitZoomOut();
  }, [limitZoomOut]);

  // Highlight the focused nodes and zoom them into view. Clearing the focus (an
  // empty id list) leaves the current viewport alone — only the dimming lifts.
  const focusSet = useMemo(() => {
    if (!focusNodeIds) return null;
    const ids = new Set(focusNodeIds);
    return ids.size > 0 ? ids : null;
  }, [focusNodeIds]);

  useEffect(() => {
    if (!focusSet) return;
    const subset = data.nodes.filter((n) => focusSet.has(n.id));
    if (subset.length === 0) return;
    const frame = requestAnimationFrame(() => fitNodes(subset));
    return () => cancelAnimationFrame(frame);
  }, [focusNonce, focusSet, data.nodes, fitNodes]);

  useImperativeHandle(ref, () => ({ fitView }), [fitView]);

  // Convert a pointer event into graph-space coordinates (undo zoom + pan).
  function toGraphPoint(clientX: number, clientY: number) {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return { x: 0, y: 0 };
    return {
      x: (clientX - rect.left - transform.x) / transform.k,
      y: (clientY - rect.top - transform.y) / transform.k,
    };
  }

  function handlePointerDown(e: React.PointerEvent, node: GraphNode) {
    e.stopPropagation();
    (e.target as Element).setPointerCapture(e.pointerId);
    dragRef.current = node.id;
    draggingRef.current = false;
    downPosRef.current = { x: e.clientX, y: e.clientY };
  }

  function handlePointerMove(e: React.PointerEvent, node: GraphNode) {
    if (dragRef.current !== node.id) return;
    if (!draggingRef.current) {
      const down = downPosRef.current;
      if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) <= 3) return;
      // Only a real drag wakes the layout; a click leaves the graph still.
      draggingRef.current = true;
      simRef.current?.alphaTarget(0.3).restart();
    }
    const p = toGraphPoint(e.clientX, e.clientY);
    node.fx = p.x;
    node.fy = p.y;
  }

  function handlePointerUp(e: React.PointerEvent, node: GraphNode) {
    if (dragRef.current !== node.id) return;
    dragRef.current = null;
    downPosRef.current = null;
    if (!draggingRef.current) {
      onSelectNode?.(node);
      return;
    }
    draggingRef.current = false;
    simRef.current?.alphaTarget(0);
    node.fx = null;
    node.fy = null;
  }

  // Neighbor set for hover highlighting.
  const neighbors = useMemo(() => {
    if (!hovered) return null;
    const set = new Set<string>([hovered]);
    for (const l of data.links) {
      const s = endpoint(l.source).id;
      const t = endpoint(l.target).id;
      if (s === hovered) set.add(t);
      if (t === hovered) set.add(s);
    }
    return set;
  }, [hovered, data.links]);

  const isDimmed = (id: string) =>
    focusSet !== null
      ? !focusSet.has(id)
      : neighbors !== null && !neighbors.has(id);

  const summary = `Entity-relation graph with ${data.nodes.length} nodes and ${data.links.length} edges.`;

  return (
    <svg
      ref={svgRef}
      className={className}
      role="img"
      aria-label={summary}
      style={{ touchAction: "none", cursor: "grab" }}
      onClick={() => onClearSelection?.()}
    >
      <desc>{summary}</desc>
      {/* Background click catcher: transparent rect covering the entire SVG area */}
      <rect
        width="100%"
        height="100%"
        fill="transparent"
        style={{ pointerEvents: "all" }}
        onClick={() => onClearSelection?.()}
      />
      <g transform={`translate(${transform.x},${transform.y}) scale(${transform.k})`}>
        <g>
          {data.links.map((l) => {
            const s = endpoint(l.source);
            const t = endpoint(l.target);
            if (s.x == null || s.y == null || t.x == null || t.y == null) {
              return null;
            }
            const sx = s.x;
            const sy = s.y;
            const tx = t.x;
            const ty = t.y;
            const isSelected = selectedLinkId === l.id;
            const dim =
              focusSet !== null
                ? !(focusSet.has(s.id) && focusSet.has(t.id))
                : neighbors !== null && !(neighbors.has(s.id) && neighbors.has(t.id));

            let pathD: string;
            let midX: number;
            let midY: number;

            if (l.isSelfLoop) {
              const loopRadius = 24;
              const x1 = sx + 7;
              const y1 = sy - 4;
              const x2 = sx + 7;
              const y2 = sy + 4;
              pathD = `M${x1},${y1} A${loopRadius},${loopRadius} 0 1,1 ${x2},${y2}`;
              midX = sx + 56;
              midY = sy;
            } else if (l.curvature === 0) {
              pathD = `M${sx},${sy} L${tx},${ty}`;
              midX = (sx + tx) / 2;
              midY = (sy + ty) / 2;
            } else {
              const dx = tx - sx;
              const dy = ty - sy;
              const dist = Math.sqrt(dx * dx + dy * dy) || 1;
              const offsetRatio = 0.25 + l.pairTotal * 0.05;
              const baseOffset = Math.max(30, dist * offsetRatio);
              const offsetX = (-dy / dist) * l.curvature * baseOffset;
              const offsetY = (dx / dist) * l.curvature * baseOffset;
              const cx = (sx + tx) / 2 + offsetX;
              const cy = (sy + ty) / 2 + offsetY;
              pathD = `M${sx},${sy} Q${cx},${cy} ${tx},${ty}`;
              midX = 0.25 * sx + 0.5 * cx + 0.25 * tx;
              midY = 0.25 * sy + 0.5 * cy + 0.25 * ty;
            }

            return (
              <g
                key={l.id}
                opacity={dim ? 0.12 : 1}
                style={{ cursor: "pointer" }}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectLink?.(l);
                }}
              >
                {/* Invisible wider hit area for easier edge clicking */}
                <path d={pathD} fill="none" stroke="transparent" strokeWidth={10} />
                <path
                  d={pathD}
                  fill="none"
                  stroke={isSelected ? "var(--primary)" : "var(--muted-foreground)"}
                  strokeOpacity={isSelected ? 0.95 : 0.55}
                  strokeWidth={isSelected ? 2.5 : 1.35}
                />
                {showEdgeLabels && (
                  <text
                    x={midX}
                    y={midY}
                    textAnchor="middle"
                    dominantBaseline="central"
                    className={
                      isSelected
                        ? "fill-primary font-mono font-semibold"
                        : "fill-muted-foreground font-mono"
                    }
                    style={{ fontSize: 8, letterSpacing: "0.04em" }}
                  >
                    {l.type}
                  </text>
                )}
              </g>
            );
          })}
        </g>

        <g>
          {data.nodes.map((n) => {
            if (n.x == null || n.y == null) return null;
            const color = colorForType(n.type);
            const dim = isDimmed(n.id);
            const focused = focusSet?.has(n.id) ?? false;
            const isSelected = selectedNodeId === n.id;
            const active = hovered === n.id || isSelected || focused;
            return (
              <g
                key={n.id}
                data-node
                transform={`translate(${n.x},${n.y})`}
                opacity={dim ? 0.3 : 1}
                style={{ cursor: "pointer" }}
                onClick={(e) => e.stopPropagation()}
                onPointerDown={(e) => handlePointerDown(e, n)}
                onPointerMove={(e) => handlePointerMove(e, n)}
                onPointerUp={(e) => handlePointerUp(e, n)}
                onPointerEnter={() => setHovered(n.id)}
                onPointerLeave={() => setHovered((h) => (h === n.id ? null : h))}
              >
                <title>{`${n.label} — ${n.type}`}</title>
                {(isSelected || focused) && (
                  <circle
                    r={NODE_RADIUS + 5}
                    fill="none"
                    stroke="var(--primary)"
                    strokeWidth={2}
                    strokeOpacity={isSelected ? 0.6 : 0.45}
                  />
                )}
                <circle
                  r={active ? NODE_RADIUS + 2 : NODE_RADIUS}
                  fill={color}
                  stroke="var(--card)"
                  strokeWidth={2}
                />
                <text
                  y={NODE_RADIUS + 11}
                  textAnchor="middle"
                  className={
                    isSelected
                      ? "fill-primary font-mono font-semibold"
                      : "fill-foreground font-mono"
                  }
                  style={{ fontSize: 9, fontWeight: active ? 600 : 400 }}
                >
                  {n.label}
                </text>
              </g>
            );
          })}
        </g>
      </g>
    </svg>
  );
  },
);
