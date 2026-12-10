const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const {createViews} = require('./dsh-plugin/views.cjs');

const bundles = require('./distribution.json').filter(entry => entry.source?.startsWith('features/'));

function profile() {
  const views = createViews(), dispose = new Map();
  for (const {name, source} of bundles) {
    const plugin = require('./' + source);
    plugin.apply({ciosAppViews: views, effect: effect => dispose.set(name, effect())});
  }
  return {views, dispose};
}

function renderProfile(views, domain = 'enterprise') {
  const context = vm.createContext({document: {body: {dataset: {domain}}}});
  vm.runInContext(readFileSync(path.join(__dirname, 'dsh-plugin/assets/navigation.js'), 'utf8'), context);
  for (const name of views.config(domain, 'workbench').scripts) {
    vm.runInContext(views.asset(name).toString(), context, {filename: name});
  }
  return expression => vm.runInContext(expression, context);
}

test('each business bundle withdraws its pages, report actions or family scripts', () => {
  for (const [name, expression] of [
    ['cios-spaces', 'pages.has("spaces")'], ['cios-agent-manager', 'pages.has("agents")'],
    ['cios-components', 'pages.has("tools") || viewActions.has("chooseComponent")'],
    ['cios-collaboration', 'pages.has("goals") || details.has("mission")'],
    ['cios-decisions', 'viewActions.has("decision")'], ['cios-diagnostic-cases', 'details.has("cases")']
  ]) {
    const {views, dispose} = profile();
    assert.equal(renderProfile(views)(expression), true, name);
    dispose.get(name)();
    assert.equal(renderProfile(views)(expression), false, name);
  }
  const {views, dispose} = profile();
  const {scripts} = views.config('family', 'family');
  assert.ok(scripts.length > 0);
  dispose.get('cios-family-notebook')();
  assert.deepEqual(views.config('family', 'family').scripts, []);
  assert.ok(scripts.every(file => !views.asset(file)));
});

test('individual pages load with all optional sibling features absent', () => {
  for (const {name} of bundles) {
    const {views, dispose} = profile();
    for (const [other, stop] of dispose) if (other !== name) stop();
    assert.doesNotThrow(() => renderProfile(views), name);
  }
  const {views} = profile();
  assert.equal(renderProfile(views, 'family')('details.has("cases")'), false);
});
