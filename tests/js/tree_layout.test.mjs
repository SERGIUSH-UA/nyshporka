// node --test tests/js — інваріанти розкладки дерева на вигаданих родинах (I9…, F9…).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CARD, indexData, layout, otherParentsOf, otherSiblingsOf, rootOf } from '../../src/nyshporka/site/data/assets/js/tree/layout.js';

const n = (id, birth, extra = {}) => ({ id, name: `Тест ${id}`, sex: 'M', birth, child_ids: [], ...extra });

// Дід I9001 × баба I9002 → батько I9003 (+ брат I9010, сестра I9011).
// Батько I9003 × мати I9004 → фокус I9005 (+ гіпотетичний батько I9012 у тій самій родині).
// Фокус I9005 у двох шлюбах: з I9006 (діти I9007, I9008) і з I9009 (дитина I9013).
// I9008 одружений з I9014, донькою I9010 (шлюб двоюрідних): I9010 — спільний предок.
function fixture() {
  const nodes = [
    n('I9001', '1800', { child_ids: ['I9003', 'I9010', 'I9011'] }),
    n('I9002', '1802', { sex: 'F', child_ids: ['I9003', 'I9010', 'I9011'] }),
    n('I9003', '1830', { child_ids: ['I9005'] }),
    n('I9004', '1832', { sex: 'F', child_ids: ['I9005'] }),
    n('I9005', '1860', { child_ids: ['I9007', 'I9008', 'I9013'] }),
    n('I9006', '1862', { sex: 'F', child_ids: ['I9007', 'I9008'] }),
    n('I9007', '1885'),
    n('I9008', '1887', { child_ids: [] }),
    n('I9009', '1870', { sex: 'F', child_ids: ['I9013'] }),
    n('I9010', '1828', { child_ids: ['I9014'] }),
    n('I9011', '1835', { sex: 'F' }),
    n('I9012', '1829'),
    n('I9013', '1895'),
    n('I9014', '1888', { sex: 'F' }),
  ];
  const families = [
    { id: 'F9001', husband_id: 'I9001', wife_id: 'I9002', children_ids: ['I9003', 'I9010', 'I9011'] },
    { id: 'F9002', husband_id: 'I9003', wife_id: 'I9004', hypothetical_husband_id: 'I9012',
      children_ids: ['I9005'] },
    { id: 'F9003', husband_id: 'I9005', wife_id: 'I9006', children_ids: ['I9007', 'I9008'] },
    { id: 'F9004', husband_id: 'I9005', wife_id: 'I9009', children_ids: ['I9013'] },
    { id: 'F9005', husband_id: 'I9010', children_ids: ['I9014'] },
    { id: 'F9006', husband_id: 'I9008', wife_id: 'I9014', children_ids: [] },
  ];
  return indexData({ nodes, families });
}

const overlap = (a, b) => a.y === b.y && Math.abs(a.x - b.x) < CARD.w;

test('картки не перетинаються', () => {
  for (const focus of ['I9005', 'I9003', 'I9001', 'I9008']) {
    const { cards } = layout(fixture(), focus, { up: 3, down: 3 });
    for (let i = 0; i < cards.length; i += 1) {
      for (let j = i + 1; j < cards.length; j += 1) {
        assert.ok(!overlap(cards[i], cards[j]), `${focus}: ${cards[i].key} × ${cards[j].key}`);
      }
    }
  }
});

test('подружжя в одному ряду з фокусом, обабіч', () => {
  const { cards, focus } = layout(fixture(), 'I9005', { up: 2, down: 2 });
  const spouses = cards.filter((c) => c.role === 'spouse' && c.y === 0);
  assert.deepEqual(spouses.map((c) => c.id).sort(), ['I9006', 'I9009']);
  assert.ok(spouses.some((c) => c.x < focus.x) && spouses.some((c) => c.x > focus.x));
});

test('гіпотетичний батько не займає місце підтвердженого', () => {
  const { cards } = layout(fixture(), 'I9005', { up: 1, down: 0 });
  const parents = cards.filter((c) => c.role === 'anc').map((c) => c.id).sort();
  assert.deepEqual(parents, ['I9003', 'I9004']);
});

test('діти під своїм рядом, на одне покоління нижче', () => {
  const { cards } = layout(fixture(), 'I9005', { up: 0, down: 1 });
  const kids = cards.filter((c) => c.role === 'desc');
  assert.deepEqual(kids.map((c) => c.id).sort(), ['I9007', 'I9008', 'I9013']);
  assert.ok(kids.every((c) => c.y > 0));
});

test('брати й сестри — у ряду фокуса, старші ліворуч', () => {
  const { cards, focus } = layout(fixture(), 'I9003', { up: 1, down: 0 });
  const sib = Object.fromEntries(cards.filter((c) => c.role === 'sib').map((c) => [c.id, c]));
  assert.ok(sib.I9010.x < focus.x && sib.I9011.x > focus.x);
  assert.ok(sib.I9010.y === 0 && sib.I9011.y === 0);
});

test('повтор особи — посилання, не копія піддерева', () => {
  // Від діда вниз: I9014 — онука через I9010 і невістка I9008-го.
  // Хто з пари I9008 × I9014 стане посиланням — залежить від порядку обходу;
  // інваріант інший: кожна особа справжньою карткою лише раз, і повтор є.
  const { cards } = layout(fixture(), 'I9001', { up: 0, down: 4 });
  const real = cards.filter((c) => !c.ref).map((c) => c.id);
  assert.equal(new Set(real).size, real.length);
  assert.ok(cards.some((c) => c.ref && ['I9008', 'I9014'].includes(c.id)));
});

test('позначки «є ще»: предки й нащадки за краєм', () => {
  const { cards } = layout(fixture(), 'I9005', { up: 1, down: 0 });
  const father = cards.find((c) => c.id === 'I9003');
  const focus = cards.find((c) => c.id === 'I9005');
  assert.equal(father.moreUp, true);
  assert.equal(focus.moreDown, 3);
});

test('корінь — по батьківській лінії', () => {
  assert.equal(rootOf(fixture(), 'I9007'), 'I9001');
});

test('рідна родина вузла — батьки в дереві, хоч родина з мачухою має менший ID (#43)', () => {
  const nodes = [
    n('I9101', '1800', { child_ids: ['I9104'] }),
    n('I9102', '1802', { sex: 'F', child_ids: ['I9104'] }),
    n('I9103', '1825', { sex: 'F', child_ids: ['I9104'] }),
    n('I9104', '1820', { parent_family_id: 'F9102', other_parent_family_ids: ['F9101'] }),
  ];
  const families = [
    { id: 'F9101', husband_id: 'I9101', wife_id: 'I9103', children_ids: ['I9104'] },
    { id: 'F9102', husband_id: 'I9101', wife_id: 'I9102', children_ids: ['I9104'] },
  ];
  const ix = indexData({ nodes, families });
  assert.equal(ix.childFam.get('I9104').fam.id, 'F9102');
});

// Батько I9201: син I9204 від I9202 (F9201), донька I9205 від I9203 (F9202); у F9202
// I9204 — пасинок. I9206 — усиновлений парою F9201.
function mixed() {
  const nodes = [
    n('I9201', '1800', { child_ids: ['I9204', 'I9205', 'I9206'] }),
    n('I9202', '1802', { sex: 'F', child_ids: ['I9204', 'I9206'] }),
    n('I9203', '1805', { sex: 'F', child_ids: ['I9204', 'I9205'] }),
    n('I9204', '1825', { parent_family_id: 'F9201', other_parent_family_ids: ['F9202'],
      sibling_rel: { I9205: 'half_father', I9206: 'other' } }),
    n('I9205', '1835', { sex: 'F', parent_family_id: 'F9202', sibling_rel: { I9204: 'half_father' } }),
    n('I9206', '1830', { parent_family_id: 'F9201', sibling_rel: { I9204: 'other' } }),
  ];
  const families = [
    { id: 'F9201', husband_id: 'I9201', wife_id: 'I9202', children_ids: ['I9204', 'I9206'] },
    { id: 'F9202', husband_id: 'I9201', wife_id: 'I9203', children_ids: ['I9204', 'I9205'] },
  ];
  const links = [
    { type: 'parent', family_id: 'F9202', source: 'I9203', target: 'I9204', relation: 'step' },
    { type: 'parent', family_id: 'F9202', source: 'I9201', target: 'I9204' },
    { type: 'parent', family_id: 'F9201', source: 'I9201', target: 'I9206', relation: 'adopted' },
    { type: 'parent', family_id: 'F9201', source: 'I9202', target: 'I9206', relation: 'adopted' },
  ];
  return indexData({ nodes, families, links });
}

test('нерідні батьки підписані й на пунктирі, рідні — ні (#43)', () => {
  const adopted = layout(mixed(), 'I9206', { up: 1, down: 0 });
  const label = Object.fromEntries(adopted.cards.filter((c) => c.role === 'anc').map((c) => [c.id, c.rel]));
  assert.deepEqual(label, { I9201: 'rel.adopted.M', I9202: 'rel.adopted.F' });
  assert.equal(adopted.links.filter((l) => l.kind === 'child' && l.nb).length, 1, 'пунктир — лише до фокуса');
  const son = layout(mixed(), 'I9204', { up: 1, down: 0 });
  assert.ok(son.cards.filter((c) => c.role === 'anc').every((c) => !c.rel));
  assert.equal(son.cards.find((c) => c.id === 'I9206').rel, 'rel.other');
});

test('пасинок підписаний під мачухою, а під батьком — ні (#43)', () => {
  const kid = (focus) => layout(mixed(), focus, { up: 0, down: 1 }).cards
    .filter((c) => c.role === 'desc' && c.id === 'I9204');
  assert.deepEqual(kid('I9203').map((c) => c.rel), ['kid.step.M']);
  assert.ok(kid('I9201').every((c) => !c.rel));
});

test('панель: мачуха серед батьків, діти від іншого шлюбу серед братів і сестер (#43)', () => {
  const ix = mixed();
  assert.deepEqual(otherParentsOf(ix, 'I9204').map((p) => [p.id, p.rel]), [['I9203', 'rel.step.F']]);
  assert.deepEqual(otherSiblingsOf(ix, 'I9204').map((s) => [s.id, s.rel]), [['I9205', 'sib.half_father.F']]);
  assert.deepEqual(otherParentsOf(ix, 'I9205'), []);
});

test('дитина двох родин — карткою в рідній, у родині з мачухою посиланням (#43)', () => {
  // F9200 з мачухою йде першою: картка однаково стоїть під рідною F9201.
  const ix = indexData({
    nodes: [n('I9201', '1800'), n('I9202', '1802', { sex: 'F' }), n('I9203', '1805', { sex: 'F' }),
      n('I9204', '1825', { parent_family_id: 'F9201', other_parent_family_ids: ['F9200'] })],
    families: [
      { id: 'F9200', husband_id: 'I9201', wife_id: 'I9203', children_ids: ['I9204'] },
      { id: 'F9201', husband_id: 'I9201', wife_id: 'I9202', children_ids: ['I9204'] },
    ],
    links: [{ type: 'parent', family_id: 'F9200', source: 'I9203', target: 'I9204', relation: 'step' }],
  });
  const { cards, links } = layout(ix, 'I9201', { up: 0, down: 1 });
  const kid = cards.filter((c) => c.id === 'I9204');
  assert.equal(kid.filter((c) => !c.ref).length, 1);
  const dashed = links.filter((l) => l.kind === 'child' && l.nb).map((l) => l.pts[1][0]);
  assert.deepEqual(dashed, [kid.find((c) => c.ref).x], 'пунктир — до посилання під мачухою');
});
