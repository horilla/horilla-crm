/* Bot Rule builder: "go to node" links and the diagram layout / arrows. */

(function () {
    function initFlowGotoNode() {
        document.querySelectorAll(".flow-goto-node").forEach(function (btn) {
            if (btn.dataset.gotoBound) {
                return;
            }
            btn.dataset.gotoBound = "1";
            btn.addEventListener("click", function () {
                var target = document.getElementById(btn.dataset.gotoNode);
                if (!target) {
                    return;
                }
                target.scrollIntoView({ behavior: "smooth", block: "center" });
                target.classList.add("bg-primary-100");
                setTimeout(function () {
                    target.classList.remove("bg-primary-100");
                }, 1200);
            });
        });
    }

    initFlowGotoNode();
    if (window.__flowGotoHandler) {
        document.body.removeEventListener("htmx:afterSwap", window.__flowGotoHandler);
    }
    window.__flowGotoHandler = initFlowGotoNode;
    document.body.addEventListener("htmx:afterSwap", initFlowGotoNode);
})();

(function () {
    var COLUMN_WIDTH = 320;
    var ROW_HEIGHT = 150;
    var CANVAS_PADDING = 40;
    // A target further than this from its source (one column gap is 130px)
    // is a column-skipping edge and gets drawn from the source's bottom.
    var SKIP_EDGE_MIN_GAP = 200;

    function getDiagramData() {
        var el = document.getElementById("flow-diagram-data");
        if (!el) {
            return null;
        }
        try {
            return JSON.parse(el.textContent);
        } catch (err) {
            return null;
        }
    }

    // Rank nodes into columns from the start node(s) using
    // longest-path layering (not BFS shortest-path): a node's
    // column must be strictly greater than EVERY parent's
    // column, not just its earliest-arriving one. A node with
    // incoming edges from very different depths (e.g. a shared
    // "end" node reached both directly and via several extra
    // steps) would otherwise land in the same column as one of
    // its own parents, making that connecting edge collapse to
    // near-zero width and effectively disappear behind the node
    // boxes. Relaxation runs until stable (capped so a cycle -
    // e.g. a retry loop back to an earlier node - can't spin
    // forever); nodes unreachable from any start node are
    // appended as their own trailing rank rather than hidden.
    function computeRanks(data) {
        var edges = data.edges;
        var rank = {};
        data.nodes.forEach(function (n) {
            rank[n.pk] = n.isStart ? 0 : -1;
        });

        var maxPasses = data.nodes.length + 1;
        for (var pass = 0; pass < maxPasses; pass++) {
            var changed = false;
            edges.forEach(function (e) {
                if (rank[e.source] === undefined || rank[e.source] < 0) {
                    return;
                }
                var candidate = rank[e.source] + 1;
                if (candidate > rank[e.target]) {
                    rank[e.target] = candidate;
                    changed = true;
                }
            });
            if (!changed) {
                break;
            }
        }

        var maxRank = 0;
        Object.keys(rank).forEach(function (pk) {
            maxRank = Math.max(maxRank, rank[pk]);
        });
        data.nodes.forEach(function (n) {
            if (rank[n.pk] < 0) {
                rank[n.pk] = maxRank + 1;
            }
        });

        return rank;
    }

    // Assign a row per node, column by column (left to right), so
    // a child is placed as close as possible to the average row
    // of its already-placed parent(s) - this is what keeps a
    // straight single-parent chain visually flat and only fans
    // branches out vertically where the graph actually branches,
    // instead of every node just stacking in arrival order
    // (which is what produced criss-crossing edges before).
    function computeRows(data, rank) {
        var incoming = {};
        data.edges.forEach(function (e) {
            if (!incoming[e.target]) {
                incoming[e.target] = [];
            }
            incoming[e.target].push(e.source);
        });

        var byColumn = {};
        data.nodes.forEach(function (n) {
            var col = rank[n.pk];
            if (!byColumn[col]) {
                byColumn[col] = [];
            }
            byColumn[col].push(n.pk);
        });

        var row = {};
        var maxCol = 0;
        Object.keys(byColumn).forEach(function (col) {
            maxCol = Math.max(maxCol, parseInt(col, 10));
        });

        for (var col = 0; col <= maxCol; col++) {
            var pksInColumn = byColumn[col] || [];

            var desired = pksInColumn.map(function (pk) {
                var parents = (incoming[pk] || []).filter(function (parentPk) {
                    return row[parentPk] !== undefined;
                });
                var target;
                if (parents.length) {
                    var sum = parents.reduce(function (acc, parentPk) {
                        return acc + row[parentPk];
                    }, 0);
                    target = sum / parents.length;
                    // An edge that jumps over one or more columns (e.g. a
                    // "found" branch straight to the shared end node) would
                    // run in a straight line behind every node in between,
                    // hidden under the boxes and under the other edges on
                    // that row. Drop the node onto its own row so that edge
                    // curves down into view instead.
                    var hasSkipEdge = parents.some(function (parentPk) {
                        return rank[parentPk] < col - 1;
                    });
                    if (hasSkipEdge) {
                        target += 1;
                    }
                } else {
                    target = pksInColumn.indexOf(pk);
                }
                return { pk: pk, target: target };
            });

            desired.sort(function (a, b) {
                return a.target - b.target;
            });

            var nextFreeRow = 0;
            desired.forEach(function (entry) {
                var placed = Math.max(entry.target, nextFreeRow);
                row[entry.pk] = placed;
                nextFreeRow = placed + 1;
            });
        }

        return row;
    }

    function layoutDiagram() {
        var data = getDiagramData();
        var canvas = document.getElementById("flow-diagram-canvas");
        if (!data || !canvas) {
            return;
        }

        var rank = computeRanks(data);
        var row = computeRows(data, rank);

        var maxRight = 0;
        var maxBottom = 0;
        data.nodes.forEach(function (n) {
            var el = canvas.querySelector('[data-node-pk="' + n.pk + '"]');
            if (!el) {
                return;
            }
            var col = rank[n.pk];
            var r = row[n.pk] || 0;
            var left = CANVAS_PADDING + col * COLUMN_WIDTH;
            var top = CANVAS_PADDING + r * ROW_HEIGHT;
            el.style.left = left + "px";
            el.style.top = top + "px";
            // Measure the box's ACTUAL rendered size (offsetWidth/
            // Height) rather than assuming a fixed 190px - a long
            // node_key/label can wrap or grow the box, and sizing
            // the canvas from an assumed width silently clips
            // whichever node ends up wider than expected (this is
            // what cut the trailing "end" node off the right edge
            // even after scrolling all the way).
            maxRight = Math.max(maxRight, left + el.offsetWidth);
            maxBottom = Math.max(maxBottom, top + el.offsetHeight);
        });

        // min-width/min-height (not width/height) so an
        // already-wider parent container isn't shrunk, while
        // still guaranteeing enough room for every node box.
        canvas.style.minWidth = maxRight + CANVAS_PADDING + "px";
        canvas.style.minHeight = maxBottom + CANVAS_PADDING + "px";
        canvas.style.width = maxRight + CANVAS_PADDING + "px";
        canvas.style.height = maxBottom + CANVAS_PADDING + "px";
    }

    function drawDiagramArrows() {
        var data = getDiagramData();
        var canvas = document.getElementById("flow-diagram-canvas");
        var svg = document.getElementById("flow-diagram-arrows");
        if (!data || !canvas || !svg) {
            return;
        }

        while (svg.children.length > 1) {
            svg.removeChild(svg.lastChild);
        }

        var canvasRect = canvas.getBoundingClientRect();

        function anchor(pk, isSource) {
            var el = canvas.querySelector('[data-node-pk="' + pk + '"]');
            if (!el) {
                return null;
            }
            var r = el.getBoundingClientRect();
            return {
                x: (isSource ? r.right : r.left) - canvasRect.left,
                y: r.top - canvasRect.top + r.height / 2,
            };
        }

        // Group edges by exact (source, target) pair - a node can
        // have several branches landing on the very same target
        // (e.g. 3 list options all continuing to one node), which
        // would otherwise all draw the identical curve on top of
        // each other, stacking their labels illegibly right at
        // the shared midpoint. Each duplicate gets a parallel
        // vertical offset so the lines and labels visually
        // separate into distinct lanes.
        var edgesByPair = {};
        data.edges.forEach(function (edge) {
            var key = edge.source + ">" + edge.target;
            if (!edgesByPair[key]) {
                edgesByPair[key] = [];
            }
            edgesByPair[key].push(edge);
        });

        Object.keys(edgesByPair).forEach(function (pairKey) {
            var edges = edgesByPair[pairKey];
            var a = anchor(edges[0].source, true);
            var b = anchor(edges[0].target, false);
            if (!a || !b) {
                return;
            }

            // An edge that jumps over columns (e.g. "found" going straight to
            // a shared end node) leaves from the BOTTOM of its source and
            // enters the target from the left, so it has its own start point
            // and doesn't run behind the boxes in between or on top of the
            // side-to-side "not_found" edge.
            var isSkip = b.x - a.x > SKIP_EDGE_MIN_GAP;
            if (isSkip) {
                var sourceEl = canvas.querySelector('[data-node-pk="' + edges[0].source + '"]');
                var sourceRect = sourceEl.getBoundingClientRect();
                a = {
                    x: sourceRect.left - canvasRect.left + sourceRect.width / 2,
                    y: sourceRect.bottom - canvasRect.top,
                };
            }

            edges.forEach(function (edge, index) {
                // Center the set of lanes on the natural midline
                // (offset 0 for a single edge; symmetric spread
                // above/below it for multiple). Offsetting BOTH
                // control points (not just one shared midpoint)
                // keeps each lane running parallel along its
                // whole length, instead of bowing out and then
                // pinching back together near the endpoints -
                // which is what made adjacent lanes visually
                // cross/touch right before reaching the target.
                var laneOffset = (index - (edges.length - 1) / 2) * 32;
                var c1x = a.x + (b.x - a.x) * 0.35;
                var c1y = a.y + laneOffset;
                var c2x = a.x + (b.x - a.x) * 0.65;
                var c2y = b.y + laneOffset;
                if (isSkip) {
                    // Drop straight down from the node's bottom, then sweep
                    // across and into the target's left side.
                    c1x = a.x + laneOffset;
                    c1y = a.y + Math.max(40, (b.y - a.y) * 0.8);
                    c2x = b.x - Math.max(60, (b.x - a.x) * 0.3);
                    c2y = b.y;
                }
                var d =
                    "M" + a.x + "," + a.y +
                    " C" + c1x + "," + c1y + " " + c2x + "," + c2y + " " + b.x + "," + b.y;

                // Point AT t=0.5 on the actual rendered cubic
                // bezier (not the straight-line midpoint between
                // anchors) so the label sits on its own curve -
                // using the straight-line approximation put every
                // lane's label near the same spot whenever lanes
                // fan out early and reconverge late, making it
                // impossible to tell which line a label belonged
                // to.
                function bezierPoint(t) {
                    var mt = 1 - t;
                    return {
                        x: mt * mt * mt * a.x + 3 * mt * mt * t * c1x + 3 * mt * t * t * c2x + t * t * t * b.x,
                        y: mt * mt * mt * a.y + 3 * mt * mt * t * c1y + 3 * mt * t * t * c2y + t * t * t * b.y,
                    };
                }
                // Column-skipping curves bunch together near the target, so label them
                // just below their own node, where each curve is clearly apart.
                var labelPoint = bezierPoint(isSkip ? 0.25 : 0.5);
                var midX = labelPoint.x;
                var midY = labelPoint.y;

                var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
                path.setAttribute("d", d);
                path.setAttribute("class", "flow-diagram-edge");
                path.setAttribute("marker-end", "url(#flow-diagram-arrowhead)");
                // Inline fallback in case the <style> block hasn't
                // applied yet right after an htmx swap (e.g. the
                // fragment was inserted via innerHTML before the
                // stylesheet rules took effect) - without this, an
                // un-styled SVG <path> defaults to a solid black
                // fill, which reads as a huge black wedge instead
                // of a thin connector line.
                path.setAttribute("fill", "none");
                path.setAttribute("stroke", "#A8A8A8");
                path.setAttribute("stroke-width", "1.5");
                svg.appendChild(path);

                if (edge.handle) {
                    var labelX = midX;
                    var labelY = midY;
                    var halfWidth = edge.handle.length * 3.2 + 4;

                    var LABEL_HEIGHT = 16;
                    // Text glyphs sit visually above the SVG
                    // baseline, not centered on it - nudging the
                    // baseline down by roughly a third of the
                    // font size (rather than relying on
                    // dominant-baseline, which some renderers
                    // apply inconsistently) centers the glyph
                    // itself inside the label pill instead of
                    // leaving extra empty space above the text.
                    var labelBaselineY = labelY + 3;

                    var bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
                    bg.setAttribute("class", "flow-diagram-edge-label-bg");
                    bg.setAttribute("x", labelX - halfWidth);
                    bg.setAttribute("y", labelY - LABEL_HEIGHT / 2);
                    bg.setAttribute("width", halfWidth * 2);
                    bg.setAttribute("height", LABEL_HEIGHT);
                    bg.setAttribute("rx", 3);
                    bg.setAttribute("fill", "#FFF5F1");
                    bg.setAttribute("stroke", "#FBD8CF");
                    svg.appendChild(bg);

                    var label = document.createElementNS("http://www.w3.org/2000/svg", "text");
                    label.setAttribute("x", labelX);
                    label.setAttribute("y", labelBaselineY);
                    label.setAttribute("class", "flow-diagram-edge-label");
                    label.setAttribute("text-anchor", "middle");
                    label.setAttribute("font-size", "10");
                    label.setAttribute("fill", "#E54F38");
                    label.textContent = edge.handle;
                    svg.appendChild(label);
                }
            });
        });
    }

    function renderDiagram() {
        layoutDiagram();
        requestAnimationFrame(drawDiagramArrows);
    }

    // The Diagram/List toggle is a real navigation link
    // (?view=diagram / ?view=list, hx-push-url), so the
    // server always renders the correct panel visible from the
    // start - a refresh, a back/forward navigation, or the
    // #reloadButton swap (which now carries the current
    // querystring) all land on the right view with
    // no client-side state to restore. This just needs to render
    // the diagram's layout/arrows whenever that's the panel the
    // server chose to show.
    function initFlowDiagramView() {
        if (!document.getElementById("flow-diagram-canvas")) {
            return;
        }
        // The container this just-swapped-in fragment lives in
        // may not have finished layout yet (freshly unhidden via
        // a server-rendered class, or htmx settling in phases -
        // scrollbars, select2 widgets, etc.) - getBoundingClientRect()
        // calls made too early return zero-sized boxes, which
        // silently draws zero-length (invisible) connector lines.
        // Repaint a few times on a short delay, same approach
        // cadences' own arrow-overlay script uses, so the result
        // stays correct once layout has actually settled.
        renderDiagram();
        [80, 180, 320].forEach(function (ms) {
            setTimeout(renderDiagram, ms);
        });
    }

    var redrawTimer = null;
    function scheduleRedraw() {
        if (!document.getElementById("flow-diagram-canvas")) {
            return;
        }
        if (redrawTimer) {
            clearTimeout(redrawTimer);
        }
        redrawTimer = setTimeout(function () {
            requestAnimationFrame(drawDiagramArrows);
        }, 60);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initFlowDiagramView);
    } else {
        initFlowDiagramView();
    }
    // This file runs again on every swap of the builder: drop the listeners of
    // the previous run so they do not pile up.
    var previous = window.__flowDiagramHandlers;
    if (previous) {
        document.body.removeEventListener("htmx:afterSwap", previous.init);
        document.body.removeEventListener("htmx:afterSettle", previous.init);
        window.removeEventListener("resize", previous.redraw);
    }
    window.__flowDiagramHandlers = { init: initFlowDiagramView, redraw: scheduleRedraw };
    document.body.addEventListener("htmx:afterSwap", initFlowDiagramView);
    document.body.addEventListener("htmx:afterSettle", initFlowDiagramView);
    window.addEventListener("resize", scheduleRedraw);
})();
