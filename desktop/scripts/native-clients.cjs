const fs = require('node:fs');
const path = require('node:path');
const distribution = require('../distribution.json');

// These bindings are the SDK available inside one authenticated, mounted surface.
const controls = ['$', 'dialog', 'username', 'space', 'startSession', 'api', 'viewHost', 'element', 'announce',
  'guarded', 'button', 'field', 'select', 'form', 'modal', 'row', 'section', 'empty', 'groups', 'groupPath', 'resources', 'noteTitle'];
const navigation = ['pages', 'details', 'viewActions', 'isId', 'own', 'revision', 'route', 'localDate', 'input',
  'actions', 'proofText', 'navigate', 'finish', 'privateInputForm', 'savedInputs', 'pageLinks', 'draw'];
const read = (dir, name) => fs.readFileSync(path.join(dir, name), 'utf8');

function featureEntry(dir, descriptor) {
  const methods = [];
  for (const mode of ['workbench', 'family']) {
    if (!descriptor[mode].length) continue;
    const files = descriptor[mode].map(name => {
      if (!/^assets\/[a-z0-9-]+\.js$/.test(name)) throw Error('Invalid feature source: ' + name);
      return read(dir, name);
    });
    const bindings = mode === 'workbench' ? controls.concat(navigation) : controls;
    methods.push(`${mode}(sdk) {
      const {${bindings.join(', ')}} = sdk;
      ${files.join('\n')}
    }`);
  }
  const id = JSON.stringify(descriptor.id);
  return `// Staged DSH client. The source views and their order are listed in descriptor.json.
window.__ModuleLoader__.load({id: ${id}, factory: () => ({
  inject: ['ciosNativeFeatures'],
  apply(ctx) {
    const feature = {id: ${id}, order: ${descriptor.order}, ${methods.join(',\n')}};
    ctx.effect(() => ctx.ciosNativeFeatures.register(feature), 'CIOS member views');
  }
})});
`;
}

function stageNativeClients(pluginsDir) {
  const packages = path.join(pluginsDir, 'node_modules');
  for (const {name, source} of distribution.filter(p => p.source?.startsWith('features/'))) {
    const dir = path.join(packages, name);
    const descriptor = JSON.parse(read(dir, 'descriptor.json'));
    if (descriptor.id !== name || !Number.isSafeInteger(descriptor.order)) throw Error('Invalid descriptor: ' + source);
    fs.writeFileSync(path.join(dir, 'client.js'), featureEntry(dir, descriptor));
  }
  const accounts = path.join(packages, 'cios-accounts'), workbench = path.join(packages, 'cios-workbench');
  const marker = '/* CIOS_NATIVE_SURFACE */', client = read(accounts, 'client.js');
  if (client.split(marker).length !== 2) throw Error('Expected one account surface build marker');
  const surface = [
    'const nativeSurfaceStyles = ' + JSON.stringify(read(workbench, 'assets/workbench.css')) + ';',
    read(accounts, 'assets/view-controls.js'),
    'function createNativeNavigation(sdk) {',
    '  const {' + controls.join(', ') + '} = sdk;',
    read(workbench, 'assets/navigation.js'),
    '  return {' + navigation.join(', ') + ', startWorkbench};',
    '}',
    read(workbench, 'surface.js')
  ].join('\n');
  fs.writeFileSync(path.join(accounts, 'client.js'), client.replace(marker, () => surface));
}

module.exports = {stageNativeClients};
