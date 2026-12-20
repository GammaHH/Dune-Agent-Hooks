'use strict';
module.exports = async function* events(source) {
  const rows = [];
  for await (const { type, data } of source) {
    if (!['test:pass', 'test:fail'].includes(type)) continue;
    const err = data.details?.error;
    rows.push({ name: data.name, pass: type === 'test:pass', skip: data.skip, todo: data.todo,
      code: err?.cause?.code, kind: err?.failureType, message: err?.cause?.message || err?.message });
  }
  yield JSON.stringify(rows);
};
