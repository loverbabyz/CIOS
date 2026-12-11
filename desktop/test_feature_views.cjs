const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {test, after} = require('node:test');
const vm = require('node:vm');
const {stageNativeClients} = require('./scripts/native-clients.cjs');
const distribution = require('./distribution.json');

const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'cios-plugin-clients-'));
after(() => fs.rmSync(temp, {recursive: true, force: true}));
const modules = path.join(temp, 'node_modules');
const features = distribution.filter(p => p.source?.startsWith('features/'));
for (const {source, name} of distribution.filter(p => p.source)) {
  fs.cpSync(path.join(__dirname, source), path.join(modules, name), {recursive: true});
}
// This consumer isolates the packaged feature clients from React layout during the lifecycle test.
fs.writeFileSync(path.join(modules, 'cios-accounts/client.js'),
  '(() => { /* CIOS_NATIVE_SURFACE */ })();');
stageNativeClients(temp);

function activate(names) {
  const active = new Map(), dispose = new Map();
  const ctx = {effect: callback => callback(), ciosNativeFeatures: {
    register(feature) {
      active.set(feature.id, feature);
      dispose.set(feature.id, () => active.delete(feature.id));
      return dispose.get(feature.id);
    }
  }};
  for (const name of names) {
    const file = path.join(modules, name, 'client.js');
    const loader = {load(entry) {
      assert.equal(entry.id, name);
      const plugin = entry.factory();
      assert.deepEqual([...plugin.inject], ['ciosNativeFeatures']);
      plugin.apply(ctx);
    }};
    vm.runInNewContext(fs.readFileSync(file, 'utf8'), {window: {__ModuleLoader__: loader}}, {filename: file});
  }
  return {active, dispose};
}

function contributions(active, domain = 'enterprise') {
  const sdk = {pages: new Map(), details: new Map(), viewActions: new Map(), viewHost: {data: {domain}}};
  for (const feature of active.values()) feature.workbench?.(sdk);
  return sdk;
}

test('individual DSH clients register and dispose their published pages or report actions', () => {
  for (const [name, collection, key] of [
    ['cios-spaces', 'pages', 'spaces'], ['cios-agent-manager', 'pages', 'agents'],
    ['cios-file-diagnosis', 'pages', 'file-diagnosis'], ['cios-components', 'viewActions', 'chooseComponent'], ['cios-collaboration', 'details', 'mission'],
    ['cios-decisions', 'viewActions', 'decision'], ['cios-diagnostic-cases', 'details', 'cases']
  ]) {
    const {active, dispose} = activate([name]);
    assert.ok(contributions(active)[collection].has(key), name);
    dispose.get(name)();
    assert.equal(contributions(active)[collection].has(key), false, name);
  }
});

test('notebook and diagnostic cases honor the active bundle and chosen domain', () => {
  const {active, dispose} = activate(features.map(f => f.name));
  assert.equal(typeof active.get('cios-family-notebook').family, 'function');
  dispose.get('cios-family-notebook')();
  assert.ok(![...active.values()].some(f => f.family));
  assert.ok(!contributions(active, 'family').details.has('cases'));
  assert.ok(!contributions(active, 'family').pages.has('file-diagnosis'));
  assert.deepEqual([...contributions(active).pages.keys()].sort(), ['agents', 'desk', 'file-diagnosis', 'goals', 'spaces', 'tools']);
  new vm.Script(fs.readFileSync(path.join(modules, 'cios-accounts/client.js'), 'utf8'));
});
