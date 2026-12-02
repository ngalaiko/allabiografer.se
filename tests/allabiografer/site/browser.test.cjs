const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('external link activation adds one source and preserves query and fragment', () => {
  const handlers = {};
  vm.runInNewContext(fs.readFileSync('src/allabiografer/site/static/i/links.js', 'utf8'), {
    URL, location: new URL('https://allabiografer.se/'),
    document: { addEventListener(name, handler, capture) {
      assert.equal(capture, true);
      handlers[name] = handler;
    } },
  });
  for (const event of ['click', 'auxclick', 'contextmenu']) {
    const link = { href: 'https://tickets.example/buy?id=42&utm_source=old#seat' };
    handlers[event]({ target: { closest: () => link } });
    handlers[event]({ target: { closest: () => link } });
    assert.equal(link.href, 'https://tickets.example/buy?id=42&utm_source=allabiografer.se#seat');
  }
  for (const href of ['https://allabiografer.se/film/digger/', 'mailto:hello@example.com', 'blob:https://allabiografer.se/id', 'tel:123']) {
    const link = { href };
    handlers.click({ target: { closest: () => link } });
    assert.equal(link.href, href);
  }
  handlers.click({ target: { closest: () => null } });
});
