/**
 * ❓ Гіпотези роду: що не доведено, на чому тримається і що це розв'яже.
 *
 * Гіпотези — картки канону (`H…`, open / awaiting / closed, до 5 кандидатів).
 * Досі їх було видно лише в `canon next` у терміналі. Порядок той самий, що в
 * «що вирішити» (`canon/next.rank`), закриті — у кінці.
 *
 * 🔴 Вердикт на кандидата виносить людина. Звідси кандидат іде в Розбір («На
 * звірку»), а не закривається тут: екран гіпотез нічого не вирішує сам.
 */

import { t } from '../core/strings.js';
import { callOp } from '../core/net.js';
import { esc, el, setView, busy, failure, boxError, curGen, alive, humanError, emptyMini } from '../core/view.js';
import { listView } from '../core/listview.js';
import { SCREENS, ACTIONS } from '../core/registry.js';
import { show } from '../core/nav.js';
import { openModal, modalSeq } from '../core/modal.js';
import { ST } from '../core/state.js';
import { kv, pill, named, HYP_TONE } from '../core/bits.js';

// Той самий тон стану, що на Огляді роду й у картці канону (`bits.HYP_TONE`).
const TONE = HYP_TONE;

/** Відкрита гіпотеза: хіти з прогоном, який дав `text.crop`. */
let OPEN = null;

SCREENS.hyp = async () => {
  const gen = curGen();
  busy(5);
  const env = await callOp('canon.hyps', {});
  if (!alive(gen)) return;
  if (!env.ok) return failure(env);
  const d = env.data || {};
  const refs = d.refs || {};
  const rows = d.rows || [];
  // Спільний перелік: плитки за станом із числами, пошук по твердженню й
  // документу, що розв'яже (дослідник, 23.10.2026: «канон, гіпотези — всюди»).
  setView(`<p class="muted">${t('hyp.why')}</p><div id="hyp-lv"></div>`);
  if (!rows.length) {
    el('hyp-lv').innerHTML = `<div class="dash-box">${emptyMini('lupa', t('hyp.none'))}</div>`;
  } else {
    const chipTone = { open: 'info', awaiting: 'warn', closed: 'ok' };
    listView(el('hyp-lv'), {
      id: 'hyp',
      rows,
      key: (h) => h.id,
      text: (h) => `${h.id} ${h.claim || ''} ${h.decides || ''}`,
      placeholder: t('hyp.ph'),
      chips: ['awaiting', 'open', 'closed'].map((k) => ({ id: k, label: t(`hyp.st.${k}`),
        test: (h) => h.status === k, tone: chipTone[k] })),
      head: `<th>${t('hyp.lv.claim')}</th><th>${t('hyp.lv.state')}</th><th></th>`,
      cells: (h) => `<td><b>${named(h.claim, refs)}</b><br><small class="muted"><span class="mono">${esc(h.id)}</span>${
        h.decides ? ` · ${esc(t('hyp.decides'))}: ${named(h.decides, refs)}` : ''}</small></td>
        <td>${pill(TONE[h.status] || 'neutral', t(`hyp.st.${h.status}`))}${
  h.hits ? ` ${pill(h.strong ? 'warn' : 'neutral', t('hyp.hits').replace('{n}', h.hits))}` : ''}</td>
        <td class="lv-nw"><button data-act="hyp.open" data-arg="${esc(h.id)}">${t('canon.open')}</button></td>`,
    });
  }
  const seed = ST.hyp;
  ST.hyp = null;
  if (seed && seed.id) await openHyp(seed.id);
};

/** Гіпотеза у вікні: підстава, спірні факти, кандидати з кропами. */
async function openHyp(id) {
  openModal({ title: id, body: `<p class="muted">${t('load.open')}</p>` });
  const seq = modalSeq();
  const env = await callOp('canon.hyp', { id });
  if (seq !== modalSeq()) return;
  if (!env.ok) { boxError('dlg-body', env); return; }
  const d = env.data || {};
  const card = d.card || {};
  const refs = d.refs || {};
  OPEN = { id, seq, hits: (d.hits || []).map((h) => ({ ...h })) };
  const hits = OPEN.hits.map((h, i) => `<div class="lrow">
      <div><div id="hyp-crop-${i}" class="hyp-crop"></div>
        <span class="mono">${esc(h.reading)}</span>
        <small class="muted mono">${esc(h.case)} · ${esc(h.scan)}${h.line ? ` · ${esc(t('ev.line'))} ${esc(h.line)}` : ''}
          · ${esc(t(`hyp.str.${h.strength}`))} · ${esc(h.eye ? t('hyp.eye.yes') : t('hyp.eye.no'))}</small></div>
    </div>`).join('');
  const withLine = OPEN.hits.some((h) => h.line);
  el('dlg-body').innerHTML = `<p><b>${named(card.claim || id, refs)}</b>
      ${pill(TONE[card.status] || 'neutral', t(`hyp.st.${card.status}`))}</p>
    ${kv([[t('hyp.basis'), named(card.basis || '', refs)], [t('hyp.decides'), named(card.decides || '', refs)],
    [t('hyp.facts'), named((d.facts || []).join(', '), refs)], [t('hyp.versus'), named((d.versus || []).join(', '), refs)],
    [t('hyp.about'), named((card.about || []).join(', '), refs)]])}
    <h4>${t('hyp.cands')}</h4>
    ${hits || `<p class="muted">${t('hyp.cands.none')}</p>`}
    <div class="row dlg-acts">
      ${withLine ? `<button class="primary" id="hyp-sift" data-act="hyp.sift" disabled>${t('hyp.sift.wait')}</button>` : ''}
      <button data-act="nav" data-arg="search">${t('hyp.more')}</button>
      <button class="ghost" data-act="modal.close">${t('modal.close')}</button>
    </div>`;
  await hitCrops(seq);
  if (seq !== modalSeq()) return;
  // Кнопка — лише коли є куди вести: Розбір показує рядок прогону, а хіт без
  // прогону (кадрів чи прочитаного немає) там нічого не відкрив би.
  const btn = el('hyp-sift');
  if (!btn) return;
  const ready = siftHits(OPEN.hits).length;
  btn.disabled = !ready;
  btn.textContent = ready ? t('hyp.sift') : t('hyp.sift.none');
}

/**
 * Кропи кандидатів: `text.crop` знаходить прогін і рядок за ключем справи,
 * `page.view` віддає картинку. Двома кроками, бо хіт гіпотези знає справу,
 * а не прогін.
 */
async function hitCrops(seq) {
  for (let i = 0; i < OPEN.hits.length; i += 1) {
    const h = OPEN.hits[i];
    if (!h.line) continue;
    const crop = await callOp('text.crop', { case: h.case, page: h.scan, line: h.line });
    if (seq !== modalSeq()) return;
    const box = el(`hyp-crop-${i}`);
    if (!crop.ok) { if (box) box.innerHTML = `<small class="muted">${humanError(crop.error, crop.raw)}</small>`; continue; }
    h.run = (crop.data || {}).run;
    h.page = (crop.data || {}).page;
    const view = await callOp('page.view', { run: h.run, page: h.page, line: h.line - 1, region: 'line' });
    const b2 = el(`hyp-crop-${i}`);
    if (b2 && view.ok && (view.data || {}).image) {
      b2.innerHTML = `<img class="hit-crop" src="${esc(view.data.image)}" alt="${esc(h.reading)}">`;
    }
  }
}

/** Хіти гіпотези у форматі Розбору: прогін, сторінка, рядок з нуля. */
export function siftHits(hits) {
  return hits.filter((h) => h.line && h.run).map((h) => ({
    name: h.run, page: h.page || h.scan, line_index: h.line - 1, line: h.reading,
    matched: '', case_key: h.case, score: h.strength,
  }));
}

Object.assign(ACTIONS, {
  'hyp.open': (_ev, elm) => openHyp(elm.dataset.arg),
  'hyp.sift': () => {
    const hits = siftHits((OPEN || {}).hits || []);
    if (!hits.length) return null;
    ST.sift = { hits, all: hits, only: false, i: 0, q: (OPEN || {}).id || '', crop: null, ctx: null };
    return show('sift');
  },
});
