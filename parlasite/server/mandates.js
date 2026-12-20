function findMandate(terms, id) {
  if (typeof id !== 'string' && typeof id !== 'number') return undefined;
  return terms.find((term) => String(term.id) === String(id));
}

function withMandate(path, mandate, currentMandateId) {
  if (!mandate || String(mandate.id) === String(currentMandateId)) return path;
  const url = new URL(path, 'http://parlasite.invalid');
  url.searchParams.set('mandat', mandate.id);
  return `${url.pathname}${url.search}${url.hash}`;
}

module.exports = { findMandate, withMandate };
