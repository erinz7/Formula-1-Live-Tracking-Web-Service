(function () {
    'use strict';

    var root = document.getElementById('replay');
    if (!root) { return; }

    var SVG_NS = 'http://www.w3.org/2000/svg';
    var SPEEDS = [1, 5, 10, 30, 60];
    var TYRES = {
        SOFT: ['S', 'tyre-soft'], MEDIUM: ['M', 'tyre-medium'], HARD: ['H', 'tyre-hard'],
        INTERMEDIATE: ['I', 'tyre-inter'], WET: ['W', 'tyre-wet']
    };
    var STATUS_LABELS = {
        green: 'Green flag', yellow: 'Yellow flag', red: 'Red flag',
        sc: 'Safety car', vsc: 'Virtual safety car', chequered: 'Chequered flag'
    };
    var FEED_LENGTH = 40;

    var statusEl = root.querySelector('[data-status]');
    var playerEl = root.querySelector('[data-player]');
    var playBtn = root.querySelector('[data-play]');
    var restartBtn = root.querySelector('[data-restart]');
    var speedBox = root.querySelector('[data-speeds]');
    var scrub = root.querySelector('[data-scrub]');
    var clockEl = root.querySelector('[data-clock]');
    var lapEl = root.querySelector('[data-lap]');
    var body = root.querySelector('[data-rows]');
    var mapSvg = root.querySelector('[data-map]');
    var mapNote = root.querySelector('[data-map-note]');
    var feedEl = root.querySelector('[data-feed]');
    var trackStatusEl = root.querySelector('[data-track-status]');

    var data, duration, t, speed = 10, playing = false;
    var lastFrame = 0, lastRender = 0, dragging = false;
    var rows = {};          // driver number -> {tr, cells, shown}
    var lastOrder = '';
    var currentPos = {};    // driver number -> current race position
    var selected = null;    // driver number picked in the tower
    var jumping = false;    // true while seeking, so rows snap instead of sliding
    var reduceMotion = window.matchMedia &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // track map state
    var paths = {};         // driver number -> {t, x, y}
    var dots = {};          // driver number -> <g>
    var mapReady = false;
    var geo = null;         // {minX, maxY}
    var lastFeedIndex = -2;

    function pad(n) { return n < 10 ? '0' + n : '' + n; }

    function fmtClock(sec) {
        sec = Math.max(0, Math.floor(sec));
        return Math.floor(sec / 3600) + ':' + pad(Math.floor(sec / 60) % 60) + ':' + pad(sec % 60);
    }

    function fmtLap(sec) {
        if (sec === null || sec === undefined) { return '\u2014'; }
        var m = Math.floor(sec / 60);
        var s = (sec - m * 60).toFixed(3);
        return m + ':' + (s < 10 ? '0' : '') + s;
    }

    function fmtGap(v) {
        if (v === null || v === undefined) { return '\u2014'; }
        return typeof v === 'string' ? v : '+' + v.toFixed(3);
    }

    // index of the last entry whose time column is <= time, or -1
    function lastIndex(list, time, col) {
        var lo = 0, hi = list.length - 1, found = -1;
        while (lo <= hi) {
            var mid = (lo + hi) >> 1;
            if (list[mid][col] <= time) { found = mid; lo = mid + 1; } else { hi = mid - 1; }
        }
        return found;
    }

    // same, for a flat array of numbers
    function lastFlat(list, time) {
        var lo = 0, hi = list.length - 1, found = -1;
        while (lo <= hi) {
            var mid = (lo + hi) >> 1;
            if (list[mid] <= time) { found = mid; lo = mid + 1; } else { hi = mid - 1; }
        }
        return found;
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) { node.className = className; }
        if (text !== undefined) { node.textContent = text; }
        return node;
    }

    function svg(tag, attrs) {
        var node = document.createElementNS(SVG_NS, tag);
        Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
        return node;
    }

    // ------------------------------------------------------------ timing tower

    function stateAt(number, time) {
        var out = {pos: null, gap: null, interval: null, lap: null, lastLap: null, tyre: null};

        var p = data.pos[number];
        if (p && p.length) {
            var i = lastIndex(p, time, 0);
            out.pos = (i >= 0 ? p[i] : p[0])[1];
        }
        var g = data.gaps[number];
        if (g) {
            var j = lastIndex(g, time, 0);
            if (j >= 0) { out.gap = g[j][1]; out.interval = g[j][2]; }
        }
        var l = data.laps[number];
        if (l) {
            var k = lastIndex(l, time, 1);
            if (k >= 0) {
                out.lap = l[k][0];
                if (k >= 1) { out.lastLap = l[k - 1][2]; }
            }
        }
        var s = data.stints[number];
        if (s && s.length) {
            var current = out.lap || 1;
            out.tyre = s[0][2];
            for (var n = 0; n < s.length; n++) {
                if (s[n][0] !== null && s[n][0] <= current) { out.tyre = s[n][2]; }
            }
        }
        return out;
    }

    function buildRows() {
        data.drivers.forEach(function (d) {
            var tr = document.createElement('tr');
            tr.style.setProperty('--team', '#' + d.color);
            tr.tabIndex = 0;
            tr.title = 'Highlight ' + d.name + ' on the map';

            var driverCell = el('td', 'c-driver');
            driverCell.appendChild(el('strong', '', d.code));
            driverCell.appendChild(el('span', '', d.name));

            var cells = {
                pos: el('td', 'c-pos'), tyre: el('td', 'c-tyre'),
                gap: el('td', 'c-gap hide-gap'), interval: el('td', 'c-int hide-gap'), last: el('td', 'c-last')
            };
            [cells.pos, driverCell, cells.tyre, cells.gap, cells.interval, cells.last].forEach(function (c) {
                tr.appendChild(c);
            });

            tr.addEventListener('click', function () { select(d.n); });
            tr.addEventListener('keydown', function (e) {
                if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(d.n); }
            });

            rows[d.n] = {tr: tr, cells: cells, shown: {}};
            body.appendChild(tr);
        });
    }

    function setText(row, key, value) {
        if (row.shown[key] !== value) {
            row.cells[key].textContent = value;
            row.shown[key] = value;
        }
    }

    // briefly tint a row green (gained a place) or red (lost one)
    function flash(tr, cls) {
        tr.classList.remove('gained', 'lost');
        void tr.offsetWidth;    // restart the animation if it is already running
        tr.classList.add(cls);
        clearTimeout(tr.flashTimer);
        tr.flashTimer = setTimeout(function () { tr.classList.remove(cls); }, 1200);
    }

    // FLIP animation: measure where each row is on screen, reorder the rows,
    // then slide every row from its old spot to its new one
    function reorderRows(states, animate) {
        animate = animate && !reduceMotion;
        var before = {};
        if (animate) {
            states.forEach(function (x) {
                var tr = rows[x.d.n].tr;
                before[x.d.n] = tr.getBoundingClientRect().top;  // includes any slide in progress
                tr.style.transition = 'none';
                tr.style.transform = '';
            });
        }

        states.forEach(function (x, index) {
            var row = rows[x.d.n];
            body.appendChild(row.tr);
            row.prevIndex = row.index;
            row.index = index;
        });
        if (!animate) { return; }

        var moved = [];
        states.forEach(function (x) {
            var row = rows[x.d.n];
            var delta = before[x.d.n] - row.tr.getBoundingClientRect().top;
            if (Math.abs(delta) < 1) { return; }
            // put the row back where it was on screen, with no transition...
            row.tr.style.transform = 'translateY(' + delta + 'px)';
            moved.push(row);
        });

        void body.offsetHeight;  // make the browser apply those positions first
        // ...then let the CSS transition slide each row into place
        moved.forEach(function (row) {
            row.tr.style.transition = '';
            row.tr.style.transform = '';
            if (row.index !== row.prevIndex) {
                flash(row.tr, row.index < row.prevIndex ? 'gained' : 'lost');
            }
        });
        states.forEach(function (x) { rows[x.d.n].tr.style.transition = ''; });
    }

    function renderTower() {
        var states = data.drivers.map(function (d) {
            return {d: d, s: stateAt(d.n, t)};
        });
        states.sort(function (a, b) {
            var pa = a.s.pos === null ? 99 : a.s.pos, pb = b.s.pos === null ? 99 : b.s.pos;
            return pa - pb || (a.d.n - b.d.n);
        });

        var leaderLap = null;
        states.forEach(function (item) {
            var row = rows[item.d.n], s = item.s;
            var isLeader = s.pos === 1;
            currentPos[item.d.n] = s.pos;
            if (isLeader) { leaderLap = s.lap; }
            setText(row, 'pos', s.pos === null ? '' : s.pos);
            var tyre = s.tyre && TYRES[s.tyre];
            if (row.shown.tyreKey !== s.tyre) {
                row.cells.tyre.textContent = '';
                if (tyre) {
                    var badge = el('b', 'tyre ' + tyre[1], tyre[0]);
                    badge.title = s.tyre;
                    row.cells.tyre.appendChild(badge);
                }
                row.shown.tyreKey = s.tyre;
            }
            setText(row, 'gap', isLeader ? 'Leader' : fmtGap(s.gap));
            setText(row, 'interval', isLeader ? '' : fmtGap(s.interval));
            setText(row, 'last', fmtLap(s.lastLap));
        });

        var order = states.map(function (x) { return x.d.n; }).join(',');
        if (order !== lastOrder) {
            // animate only during normal playback, not on first draw or when seeking
            reorderRows(states, playing && !jumping && lastOrder !== '');
            lastOrder = order;
        }

        if (data.is_race && data.total_laps) {
            lapEl.textContent = 'Lap ' + (leaderLap || 0) + ' / ' + data.total_laps;
        }
    }

    function select(number) {
        selected = selected === number ? null : number;
        Object.keys(rows).forEach(function (n) {
            rows[n].tr.classList.toggle('is-selected', n === selected);
        });
        if (mapSvg) {
            mapSvg.classList.toggle('has-selection', selected !== null);
            Object.keys(dots).forEach(function (n) { dots[n].classList.toggle('is-selected', n === selected); });
            if (selected && dots[selected]) { mapSvg.appendChild(dots[selected]); }
        }
        renderMap();
    }

    // ------------------------------------------------------------ track map

    function mapUrl(number) {
        return (root.dataset.mapUrl || '').replace(/\/0\/$/, '/' + number + '/');
    }

    function bestLap(number) {
        var laps = data.laps[number], best = null;
        if (!laps) { return null; }
        laps.forEach(function (lap) {
            if (lap[2] !== null && (best === null || lap[2] < best[2])) { best = lap; }
        });
        return best ? {start: best[1], end: best[1] + best[2], duration: best[2]} : null;
    }

    // smooth closed curve through the points (Catmull-Rom converted to Beziers)
    function smoothPath(pts) {
        var n = pts.length, d = 'M' + pts[0][0].toFixed(1) + ' ' + pts[0][1].toFixed(1);
        for (var i = 0; i < n; i++) {
            var p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
            var c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
            var c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
            d += ' C' + c1x.toFixed(1) + ' ' + c1y.toFixed(1) + ' ' + c2x.toFixed(1) + ' ' +
                c2y.toFixed(1) + ' ' + p2[0].toFixed(1) + ' ' + p2[1].toFixed(1);
        }
        return d + ' Z';
    }

    // draw the circuit from one driver's fastest lap
    function tryOutline(number) {
        if (mapReady) { return; }
        var lap = bestLap(number), path = paths[number];
        if (!lap || !path) { return; }

        var pts = [];
        for (var i = 0; i < path.t.length; i++) {
            if (path.t[i] >= lap.start && path.t[i] <= lap.end) { pts.push([path.x[i], path.y[i]]); }
        }
        if (pts.length < 12) { return; }

        var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        pts.forEach(function (p) {
            minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
            minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
        });
        var size = Math.max(maxX - minX, maxY - minY) || 1;
        var margin = size * 0.1;
        geo = {minX: minX, maxY: maxY, r: size * 0.017};

        // flip y so north is up
        var flipped = pts.map(function (p) { return [p[0] - minX, maxY - p[1]]; });
        mapSvg.setAttribute('viewBox', [-margin, -margin, (maxX - minX) + 2 * margin, (maxY - minY) + 2 * margin].join(' '));
        mapSvg.textContent = '';

        var d = smoothPath(flipped);
        mapSvg.appendChild(svg('path', {d: d, 'class': 'track-surface', 'stroke-width': geo.r * 2.2}));
        mapSvg.appendChild(svg('path', {d: d, 'class': 'track-line', 'stroke-width': geo.r * 0.25}));

        data.drivers.forEach(function (driver) {
            var g = svg('g', {'class': 'car', visibility: 'hidden'});
            g.style.setProperty('--team', '#' + driver.color);
            g.appendChild(svg('circle', {r: geo.r, 'class': 'car-dot'}));
            var label = svg('text', {x: geo.r * 1.4, y: -geo.r * 1.1, 'font-size': geo.r * 1.6, 'class': 'car-label'});
            label.textContent = driver.code;
            g.appendChild(label);
            g.addEventListener('click', function () { select(driver.n); });
            dots[driver.n] = g;
            mapSvg.appendChild(g);
        });
        mapReady = true;
        if (selected) { select(selected); select(selected); }
    }

    function positionAt(number, time) {
        var p = paths[number];
        if (!p) { return null; }
        var i = lastFlat(p.t, time);
        if (i < 0) { return null; }
        var x = p.x[i], y = p.y[i];
        if (i < p.t.length - 1) {
            var gap = p.t[i + 1] - p.t[i];
            if (gap > 0 && gap <= 8) {   // longer gaps mean the signal dropped, so hold still
                var f = (time - p.t[i]) / gap;
                x += (p.x[i + 1] - x) * f;
                y += (p.y[i + 1] - y) * f;
            }
        }
        return [x, y];
    }

    function renderMap() {
        if (!mapReady) { return; }
        data.drivers.forEach(function (d) {
            var g = dots[d.n], pos = positionAt(d.n, t);
            if (!pos) { g.setAttribute('visibility', 'hidden'); return; }
            g.setAttribute('visibility', 'visible');
            g.setAttribute('transform', 'translate(' + (pos[0] - geo.minX).toFixed(1) + ' ' + (geo.maxY - pos[1]).toFixed(1) + ')');
            g.classList.toggle('is-leader', currentPos[d.n] === 1);
        });
    }

    function loadPaths() {
        var order = data.drivers.map(function (d) { return d.n; });
        // fastest-lap drivers first: any of them gives a clean lap to draw the circuit from
        order.sort(function (a, b) {
            var la = bestLap(a), lb = bestLap(b);
            return (la ? la.duration : 1e9) - (lb ? lb.duration : 1e9);
        });

        var next = 0, active = 0, done = 0, loaded = 0;

        function update() {
            if (done < order.length) {
                mapNote.textContent = 'Loading cars ' + done + ' / ' + order.length;
            } else if (!mapReady) {
                mapNote.textContent = 'Track map unavailable for this session.';
            } else {
                mapNote.textContent = loaded + ' cars';
            }
        }

        function pump() {
            while (active < 2 && next < order.length) {
                (function (n) {
                    active++;
                    fetch(mapUrl(n))
                        .then(function (r) { return r.ok ? r.json() : null; })
                        .then(function (j) {
                            if (j && j.t && j.t.length) {
                                paths[n] = j;
                                loaded++;
                                tryOutline(n);
                            }
                        })
                        .catch(function () {})
                        .then(function () {
                            active--; done++;
                            update();
                            renderMap();
                            pump();
                        });
                })(order[next++]);
            }
        }

        update();
        pump();
    }

    // ------------------------------------------------------------ race control

    function flagClass(item) {
        var flag = (item[2] || '').toLowerCase();
        if (item[1] === 'SafetyCar') { return 'flag-sc'; }
        if (flag === 'clear') { return 'flag-green'; }
        if (flag === 'double yellow') { return 'flag-yellow'; }
        if (flag) { return 'flag-' + flag.replace(/[^a-z]/g, ''); }
        return 'flag-info';
    }

    function renderFeed() {
        var control = data.control || [];
        var idx = lastIndex(control, t, 0);

        // track status pill
        var status = data.status || [];
        var si = lastIndex(status, t, 0);
        var code = si >= 0 ? status[si][1] : '';
        trackStatusEl.textContent = code ? STATUS_LABELS[code] : '\u2014';
        trackStatusEl.className = 'track-status' + (code ? ' status-' + code : '');

        if (idx === lastFeedIndex) { return; }
        lastFeedIndex = idx;
        feedEl.textContent = '';
        if (idx < 0) {
            feedEl.appendChild(el('li', 'feed-empty', control.length ? 'No messages yet.' : 'No race control messages for this session.'));
            return;
        }
        for (var i = idx; i >= Math.max(0, idx - FEED_LENGTH + 1); i--) {
            var item = control[i];
            var li = el('li');
            li.appendChild(el('span', 'flag ' + flagClass(item)));
            var text = el('div');
            text.appendChild(el('p', '', item[3]));
            var meta = fmtClock(item[0]) + (item[4] ? ' \u00b7 Lap ' + item[4] : '');
            text.appendChild(el('small', '', meta));
            li.appendChild(text);
            feedEl.appendChild(li);
        }
    }

    // ------------------------------------------------------------ playback

    function render() {
        renderTower();
        renderMap();
        renderFeed();
        clockEl.textContent = fmtClock(t);
        if (!dragging) { scrub.value = t; }
    }

    function setPlaying(on) {
        playing = on;
        playBtn.textContent = on ? 'Pause' : (t >= duration ? 'Replay' : 'Play');
        playBtn.setAttribute('aria-label', on ? 'Pause replay' : 'Play replay');
        if (on) {
            lastFrame = performance.now();
            requestAnimationFrame(frame);
        }
    }

    function frame(now) {
        if (!playing) { return; }
        var dt = Math.min((now - lastFrame) / 1000, 1);
        lastFrame = now;
        t = Math.min(duration, t + dt * speed);
        if (now - lastRender > 100 || t >= duration) {
            render();
            lastRender = now;
        }
        if (t >= duration) { setPlaying(false); return; }
        requestAnimationFrame(frame);
    }

    function seek(value) {
        t = Math.max(0, Math.min(duration, value));
        jumping = true;
        render();
        jumping = false;
        if (!playing) { playBtn.textContent = t >= duration ? 'Replay' : 'Play'; }
    }

    function start() {
        duration = data.duration;
        t = Math.min(data.start_at || 0, duration);
        scrub.max = duration;
        if (!data.has_gaps) { playerEl.classList.add('no-gaps'); }
        if (!(data.is_race && data.total_laps)) { lapEl.hidden = true; }

        SPEEDS.forEach(function (value) {
            var b = document.createElement('button');
            b.type = 'button';
            b.textContent = value + '\u00d7';
            b.dataset.speed = value;
            b.setAttribute('aria-pressed', value === speed ? 'true' : 'false');
            b.addEventListener('click', function () {
                speed = value;
                speedBox.querySelectorAll('button').forEach(function (x) {
                    x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
                });
            });
            speedBox.appendChild(b);
        });

        playBtn.addEventListener('click', function () {
            if (!playing && t >= duration) { t = data.start_at || 0; }
            setPlaying(!playing);
        });
        restartBtn.addEventListener('click', function () {
            seek(data.start_at || 0);
        });
        scrub.addEventListener('input', function () { dragging = true; seek(parseFloat(scrub.value)); });
        scrub.addEventListener('change', function () { dragging = false; });

        buildRows();
        render();
        statusEl.hidden = true;
        playerEl.hidden = false;
        setPlaying(false);

        if (mapSvg && root.dataset.mapUrl) { loadPaths(); }
    }

    function fail(message) {
        statusEl.textContent = message;
        statusEl.classList.add('is-error');
    }

    fetch(root.dataset.url, {headers: {'Accept': 'application/json'}})
        .then(function (resp) {
            return resp.json().then(function (json) { return {ok: resp.ok, json: json}; });
        })
        .then(function (result) {
            if (!result.ok) { fail(result.json.error || 'Couldn\u2019t load timing data right now.'); return; }
            data = result.json;
            if (!data.drivers || !data.drivers.length) {
                fail(data.message || 'No timing data for this session yet.');
                return;
            }
            start();
        })
        .catch(function () { fail('Couldn\u2019t load timing data right now.'); });
})();