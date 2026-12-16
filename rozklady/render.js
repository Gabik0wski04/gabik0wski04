// Rozkłady przystankowe do druku (A5, po dwa na A4) – składane w przeglądarce z danych MPK (rozklady/db/<data>/l/<linia>.json).
// Wygląd: CSS, piktogramy i skrypt dopasowania przeniesione 1:1 z rozkładów zrobionych wcześniej (window.RZA z assets.js).
(function () {
  'use strict';
  const A = window.RZA;
  const MM = 96 / 25.4, PT = 96 / 72;                        // px per mm / per pt
  const FONT = '"RZ Narrow","Arial Narrow","Liberation Sans Narrow",Arial,sans-serif';
  const cv = document.createElement('canvas').getContext('2d');
  const tw = (text, pt, bold) => { cv.font = `${bold ? 700 : 400} ${pt * PT}px ${FONT}`; return cv.measureText(text).width / MM; };   // width in mm
  const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const f2 = x => x.toFixed(2), f3 = x => x.toFixed(3);

  // ---------- page geometry (mm, from the original stylesheet) ----------
  const K = { W: 194, H: 280, NUMH: 35.3, LEFT: 57, LEFT2: 71.3, HCOL: 8.5, TH: 10.9, ROW: 9.32, MINROW: 6.6,
    TRASA_FS: 16.4, TRASA_LH: 5.87, MIN_FS: 23, HOUR_FS: 24.4, HEAD_FS: 20, NOTE_FS: 16.3, NOTE_LH: 6.44, MAXSTOPS: 20 };

  // the platform number and NŻ stay on the line of the last word
  const glue = h => h.replace(/ (\d\d)( NŻ)?$/, (m, a, b) => '&nbsp;' + a + (b ? '&nbsp;NŻ' : '')).replace(/ NŻ$/, '&nbsp;NŻ');
  const stripQuotes = n => n.replace(/["„”]/g, '');
  const carrierShort = c => { const n = (c && (c.namePl || c.nameEn)) || ''; return /mobilis/i.test(n) ? 'Mobilis sp. z o.o.' : 'MPK S.A. w Krakowie'; };
  const carrierInfo = c => { const d = (c && c.descriptionPl) || ''; if (!/mobilis/i.test((c && c.namePl) || '')) return ''; const m = d.match(/(\+?48)?\s*([\d ]{9,})/); return m ? 'Infolinia - ' + m[2].trim() : ''; };
  const dmy = iso => { if (!iso) return ''; const [y, m, d] = iso.slice(0, 10).split('-'); return `${d}.${m}.${y}`; };

  // ---------- data helpers ----------
  function variantStops(L, vid) {
    const g = L.vg[vid]; if (!g) return [];
    const out = [];
    g.el.forEach(e => {
      if (e[0] === 'Stop' && e[4] && vid in e[4] && e[4][vid] != null) out.push({ kind: 'stop', id: e[1], name: e[2], nz: e[3], t: e[4][vid] });
      else if (e[0] === 'FareLimit' && e[4] && vid in e[4]) out.push({ kind: 'fare' });
    });
    // fare limits only between two stops of this variant
    while (out.length && out[0].kind === 'fare') out.shift();
    while (out.length && out[out.length - 1].kind === 'fare') out.pop();
    return out;
  }
  function lineKind(L, groupName) {
    const id = L.h.id, g = (groupName || '').toLowerCase();
    return {
      label: /aglomeracyjn/.test(g) ? ['LINIA AGLOMERACYJNA', 'rgb(19,133,19)'] : /czasow|specjaln/.test(g) ? ['LINIA ' + (g.includes('czasow') ? 'CZASOWA' : 'SPECJALNA'), '#000'] : null,
      cemetery: /^8\d\d?$/.test(id),
      tram: L.h.vehicle === 'Tram'
    };
  }

  // which stops are listed on the left (max 20 stops, "..." for the hidden ones)
  function stopWindow(stops, cur) {
    const S = stops.map((s, i) => ({ s, i })).filter(x => x.s.kind === 'stop');
    const ci = S.findIndex(x => x.i === cur), n = S.length;
    let front = [];
    if (ci <= 2) front = S.slice(0, ci + 1);
    else front = [S[0], 'ell', S[ci - 1], S[ci]];
    const used = front.filter(x => x !== 'ell').length;
    let back = S.slice(ci + 1);
    if (used + back.length > K.MAXSTOPS) back = [...back.slice(0, K.MAXSTOPS - used - 1), 'ell', back[back.length - 1]];
    const list = [...front, ...back];
    // put the fare limits back between consecutive shown stops
    const out = [];
    list.forEach((x, k) => {
      if (k > 0 && x !== 'ell' && list[k - 1] !== 'ell') for (let j = list[k - 1].i + 1; j < x.i; j++) if (stops[j].kind === 'fare') out.push({ fare: true });
      out.push(x);
    });
    return out;
  }

  const xkey = o => `${o.L.h.id}|${o.vid}|${o.stops[o.cur].id}|${o.leftW}|${o.days.map(d => d.name).join('/')}`;
  // ---------- one page ----------
  function page(o) {
    const { L, kind, vid, cur, stops, days, picto } = o;
    const curStop = stops[cur];
    const LW = o.leftW;
    const RW = K.W - LW;
    // header: stop name, code, route
    const v = L.variants.find(x => x.header.id === vid).header;
    const ends = v.name.split(' - ');
    const first = ends[0], last = ends[ends.length - 1];
    const trasaTxt = `TRASA: ${first.toUpperCase()} - ${v.streets ? v.streets + ' - ' : ''}${last.toUpperCase()}`;
    const trasaW = RW - 3.9 - 3;
    const trasaLines = Math.max(1, wrapCount(trasaTxt, K.TRASA_FS, trasaW));
    const top = Math.max(35.3, 12.2 + K.TRASA_LH * trasaLines);
    const KR = (window.RZ_KODY && window.RZ_KODY.r) || {}, KA = (window.RZ_KODY && window.RZ_KODY.a) || {};
    const code = KR[String(curStop.name).replace(/\u00a0/g, ' ')] || KR[String(curStop.id)] || (A.codes && A.codes[String(curStop.id)]) || KA[String(curStop.id)] || '';
    const head = `<div class="head"><span class="x stopname">${esc(curStop.name)}${curStop.nz ? ' NŻ' : ''}</span><span class="x code">${esc(code)}</span><div class="trasa"><b>TRASA:</b> ${esc(first.toUpperCase()).replace(/ /g, '&nbsp;')} - ${v.streets ? esc(v.streets) + ' - ' : ''}${esc(last.toUpperCase()).replace(/ /g, '&nbsp;')}</div></div>`;
    // left: stops
    const win = stopWindow(stops, cur), t0 = curStop.t;
    let rows = '';
    const shown = win.filter(x => x !== 'ell' && !x.fare);
    win.forEach((x, k) => {
      const prev = win[k - 1], next = win[k + 1];
      if (x === 'ell') { rows += `<div class="st ell" style="min-height:5.750mm"><span class="t"></span><span class="dl dt"></span><div class="n">...</div></div>`; return; }
      if (x.fare) { rows += `<div class="st fare" style="min-height:5.175mm;--c:2.587mm"><span class="t"></span><span class="du"></span><span class="dl"></span><div class="n">GRANICA TARYF.</div></div>`; return; }
      const s = x.s, isFirst = x === shown[0], isLast = x === shown[shown.length - 1];
      const cls = ['st', x.i === cur ? 'cur' : '', isFirst ? 'first' : '', isLast ? 'last' : '', s.nz ? 'nz' : ''].filter(Boolean).join(' ');
      const t = x.i > cur ? String(s.t - t0) : '';
      const du = prev === 'ell' ? 'du dt' : 'du', dl = next === 'ell' ? 'dl dt' : 'dl';
      rows += `<div class="${cls}" style="min-height:5.750mm;--c:2.875mm"><span class="t">${t}</span><span class="${du}"></span><span class="${dl}"></span><span class="o"></span><div class="n"><span>${glue(esc(stripQuotes(isLast && x.i === stops.length - 1 ? s.name.replace(/ \d\d$/, '') : s.name) + (s.nz ? ' NŻ' : '')))}</span></div></div>`;
    });
    const num = kind.label
      ? `<div class="num lab"><span class="x">${esc(L.h.id)}</span><span class="lbl" style="color:${kind.label[1]}">${kind.label[0]}</span></div>`
      : `<div class="num"><span class="x">${esc(L.h.id)}</span></div>`;
    const left = `<div class="left"><span class="x czas">Czas<sup>*</sup></span><div class="stops">${rows}</div>
<div class="leg" style="margin-top:3.48mm"><span class="x a">(NŻ) - na żądanie</span><span class="x b">* - maksymalny, rozkładowy</span><span class="x c">czas przejazdu</span></div>
<span class="x mpk">${esc(carrierShort(o.carrier))}</span></div>`;
    // right: timetable
    const right = table(o, days, RW, top);
    const picSvg = picto ? A.picto[picto] : '';
    return `<section class="page" data-key="${esc(L.h.id)}|${esc(vid)}|${curStop.id}" data-carrier="${esc(carrierShort(o.carrier))}" data-valid="${dmy(o.validFrom)}" data-x="${esc(xkey(o))}" style="--top:${f2(top)}mm;--L:${LW}mm">${picSvg}
${num}
${head}
${left}
<div class="right">${right}</div>
</section>`;
  }
  function wrapCount(text, pt, width) {
    const words = text.split(' '); let lines = 1, cur = '';
    for (const w of words) { const t = cur ? cur + ' ' + w : w; if (tw(t, pt) > width && cur) { lines++; cur = w; } else cur = t; }
    return lines;
  }
  // minutes text width for one hour row ("05 20A 35")
  const minW = (ms, fs) => ms.reduce((a, m) => a + tw(m.v, fs) + (m.s ? tw(m.s, fs * 0.55) : 0), 0) + Math.max(0, ms.length - 1) * tw(' ', fs);
  function dayLayout(days, RW, kf = 1) {
    // every day: header text width and the widest hour row (kf: minutes font scale)
    const need = days.map(d => {
      const hw = tw(d.name, K.HEAD_FS, true) + 4;
      const mw = Math.max(0, ...d.rows.map(r => minW(r.m, K.MIN_FS * kf))) + 2.95 + 1.2;
      return { hw, mw, min: Math.max(hw - K.HCOL, 12) };
    });
    const avail = RW - K.HCOL * days.length;
    const want = need.map(n => Math.max(n.min, n.mw));
    const sum = want.reduce((a, b) => a + b, 0);
    let w;
    if (sum <= avail) { const eq = avail / days.length; w = want.every(x => x <= eq) ? want.map(() => eq) : want.map(x => x + (avail - sum) / days.length); }
    else {                                   // not enough room: header minimum, the rest shared by need
      const base = need.map(n => n.min), rest = avail - base.reduce((a, b) => a + b, 0);
      const over = want.map((x, i) => Math.max(0, x - base[i])), os = over.reduce((a, b) => a + b, 0) || 1;
      w = base.map((b, i) => b + Math.max(0, rest) * over[i] / os);
    }
    return { w, ok: sum <= avail };
  }
  function table(o, days, RW, top) {
    const { w } = dayLayout(days, RW, 0.955);
    const hours = []; let h0 = 99, h1 = -1;
    days.forEach(d => d.rows.forEach(r => { if (r.m.length) { h0 = Math.min(h0, r.h); h1 = Math.max(h1, r.h); } }));
    if (h1 < 0) { h0 = 5; h1 = 5; }
    for (let h = h0; h <= h1; h++) hours.push(h);
    const byH = days.map(d => { const m = {}; d.rows.forEach(r => m[r.h] = r.m); return m; });
    // lines needed per hour (minutes wrapping in a narrow column)
    const lines = hours.map(h => Math.max(1, ...days.map((d, i) => { const ms = byH[i][h] || []; return ms.length ? Math.ceil(1.02 * minW(ms, K.MIN_FS) / Math.max(5, w[i] - 2.95)) : 1; })));
    const notes = noteLines(o);
    const reserve = 18.8 + 5.2 * notes.length;
    const avail = K.H - top - K.TH - reserve - ((o.extra && o.extra[xkey(o)]) || 0);
    const units = lines.reduce((a, b) => a + (b === 1 ? 1 : 0.72 * b + 0.28), 0);
    let rh = Math.min(K.ROW, avail / units), k = rh / K.ROW;
    if (lines.some(n => n > 1)) {                       // would it fit in one line with the slightly smaller font of plain rows?
      let kn = 1; hours.forEach(h => days.forEach((d, i) => { const ms = byH[i][h] || []; if (ms.length) kn = Math.min(kn, (w[i] - 2.95) / (1.02 * minW(ms, K.MIN_FS))); }));
      if (kn >= 0.95) { const k0 = Math.min(kn, avail / hours.length / K.ROW); lines.fill(1); rh = K.ROW * k0; k = k0; }
    }
    if (lines.some(n => n > 1)) {                       // wrapped hours: same font, lower rows if possible
      const LH = K.MIN_FS * 1.02 * 0.3528, one = LH + 0.7;
      const wrapped = lines.reduce((a, n) => a + (n > 1 ? n * LH + 0.7 : 0), 0), singles = lines.filter(n => n === 1).length;
      const r1 = singles ? (avail - wrapped) / singles : K.ROW;
      if (r1 >= one) { rh = Math.min(K.ROW, r1); k = 1; }
    }
    const fs = k < 0.999 ? [K.HOUR_FS * k, K.MIN_FS * k] : null;
    const st = fs ? (i => `font-size:${f2(fs[i])}pt;`) : (() => '');
    let html = `<table class="tt"><colgroup>${days.map((d, i) => `<col style="width:${K.HCOL}mm"><col style="width:${f2(w[i])}mm">`).join('')}</colgroup><tr>${days.map(d => `<th colspan="2"><span class="x">${esc(d.name)}</span></th>`).join('')}</tr>`;
    hours.forEach(h => {
      html += `<tr style="height:${f3(rh)}mm">` + days.map((d, i) => {
        const ms = byH[i][h] || [];
        return `<td class="h${i ? ' sep' : ''}" style="${st(0)}"><span class="x">${h % 24}</span></td><td class="m" style="${st(1)}"><span class="mm">${ms.map(m => esc(m.v) + (m.s ? `<sup>${esc(m.s)}</sup>` : '')).join(' ')}</span></td>`;
      }).join('') + '</tr>';
    });
    html += `</table>\n<div class="note">${notes.map(n => `<span class="x">${esc(n)}</span>`).join('')}</div>\n<span class="x foot">Rozkład jazdy ważny od ${dmy(o.validFrom)}</span>`;
    o._fit = rh >= K.MINROW; o._wrap = lines.some(n => n > 1);
    return html;
  }
  function noteLines(o) {
    const n = ['Zakłócenia w ruchu powodują zmiany czasów odjazdów.'];
    (o.legend || []).forEach(x => n.push(x));
    if (o.desc) n.push(o.desc);
    const info = carrierInfo(o.carrier); if (info) n.push(info);
    return n;
  }
  // API legend entries -> "A - Kurs do: X"
  function legendText(l) {
    if (typeof l === 'string') return l;
    const sym = l.symbol || l.letter || l.key || l.mark || '';
    const txt = l.descriptionPl || l.description || l.textPl || l.text || l.namePl || '';
    return sym ? `${sym} - ${txt}` : String(txt || JSON.stringify(l));
  }
  function parseDays(tt) {
    const legend = [];
    const days = tt.d.map(([name, eff, rows, leg]) => {
      (leg || []).forEach(l => { const t = legendText(l); if (!legend.includes(t)) legend.push(t); });
      return { name, rows: rows.map(([h, ms]) => ({ h, m: ms.map(x => { const mm = String(x).match(/^(\d+)(.*)$/); return mm ? { v: mm[1], s: mm[2] } : { v: String(x), s: '' }; }) })) };
    }).filter(d => d.rows.some(r => r.m.length) || true);
    return { days, legend };
  }

  // ---------- all pages of a line ----------
  function linePages(L, groupName, extra) {
    const kind = lineKind(L, groupName), out = [];
    for (const v of L.variants) {
      if (v.parentId != null) continue;
      const vid = v.header.id, stops = variantStops(L, vid);
      const lastName = v.header.name.split(' - ').pop();
      const picto = kind.cemetery ? 'cmentarna' : /Kraków Airport/i.test(lastName) ? 'samolot' : (kind.tram && L.h.suitableForDisabled !== false) ? 'wozek' : '';
      stops.forEach((s, i) => {
        if (s.kind !== 'stop') return;
        const tt = L.tt[`${vid}|${s.id}`]; if (!tt) return;
        const { days, legend } = parseDays(tt);
        if (!days.length) return;
        const base = { extra, L, kind, vid, cur: i, stops, picto, carrier: tt.cd || L.carrier, validFrom: tt.vf || L.h.validFrom, legend, desc: tt.desc };
        // rules (as in the reference set): all days on one page only if every hour fits in ONE line;
        // otherwise split the days (weekdays alone, the rest together, then each alone);
        // only a single-day page may wrap minutes into a second line (font stays, rows get lower)
        const tryPage = (ds, wrap) => {
          for (const lw of (ds.length <= 2 ? [K.LEFT2, K.LEFT] : [K.LEFT])) {
            if (!wrap && !dayLayout(ds, K.W - lw, 0.955).ok) continue;
            const o = { ...base, leftW: lw, days: ds }, html = page(o);
            if (o._fit !== false && (wrap || !o._wrap)) return html;
          }
          return null;
        };
        const put = (g) => {
          let h = tryPage(g, false);
          if (h) return out.push(h);
          if (g.length === 1) return out.push(tryPage(g, true) || page({ ...base, leftW: K.LEFT, days: g }));
          if (g.length > 2) { const r = tryPage(g.slice(1), false); if (r) { put([g[0]]); return out.push(r); } }
          g.forEach(d => put([d]));
        };
        (days.length > 3 ? [days.slice(0, 3), days.slice(3)] : [days]).forEach(put);
      });
    }
    return out;
  }
  function sheets(pages) {
    let h = '';
    for (let i = 0; i < pages.length; i += 2) {
      h += '<div class="a4">' + [pages[i], pages[i + 1]].map(p => p ? `<div class="a5"><div class="sc"><div class="card">${p}</div></div></div>` : '<div class="a5"></div>').join('') + '</div>';
    }
    return h;
  }
  function doc(title, pages) {
    return `<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>${esc(title)}</title><style>${window.RZF || ''}${A.css}</style></head><body>${sheets(pages)}<script>${A.fit}<\/script></body></html>`;
  }
  // render in a hidden frame, measure, and rebuild the pages whose table runs into the footer
  async function buildChecked(L, groupName, frame) {
    let extra = {}, pages = linePages(L, groupName, extra);
    for (let round = 0; round < 8; round++) {
      frame.srcdoc = doc('x', pages);
      await new Promise(r => frame.onload = r);
      await (frame.contentDocument.fonts ? frame.contentDocument.fonts.ready : Promise.resolve());
      await new Promise(r => setTimeout(r, 150));
      let bad = 0;
      frame.contentDocument.querySelectorAll('.page').forEach(pg => {
        const R = pg.querySelector('.right'), nt = R.querySelector('.note').getBoundingClientRect(), ft = R.querySelector('.foot').getBoundingClientRect();
        const pxmm = pg.getBoundingClientRect().height / K.H, over = (nt.bottom - (ft.top - 1.5 * pxmm)) / pxmm;
        if (over > 0) { const k = pg.dataset.x; extra[k] = (extra[k] || 0) + over * (1.3 + 0.3 * round) + 0.5; bad++; }
      });
      if (!bad) break;
      pages = linePages(L, groupName, extra);
    }
    return pages;
  }
  window.RZ = { linePages, doc, sheets, variantStops, buildChecked };
})();
