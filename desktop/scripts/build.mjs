import nativeClients from './native-clients.cjs';
import { packager } from '@electron/packager';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import path from 'node:path';

const desktop = path.resolve(import.meta.dirname, '..'), root = path.dirname(desktop);
if (process.platform !== 'darwin' || process.arch !== 'arm64') throw Error('此构建面向 Apple Silicon Mac。');
const output = path.resolve(process.env.CIOS_DESKTOP_OUT || path.join(root,'dist'));
execFileSync('python3.12',[path.join(root,'scripts/dist_artifacts.py'),'--output-dir',output],{stdio:'inherit'});
const cache = path.join(desktop, '.build');
mkdirSync(cache, {recursive:true});
const stage = mkdtempSync(path.join(cache,'stage-'));
const meta = JSON.parse(readFileSync(path.join(desktop,'package.json'),'utf8'));
try {
  const upstream = process.env.CIOS_DSH_APP || '/Applications/DSH NEXT.app';
  const upstreamResources = path.join(upstream,'Contents/Resources');
  const upstreamAsar = path.join(upstreamResources,'app.asar');
  const expected = 'ea5ffb0b6a75326e1855bfb5322c79eaa46d7d3a7689d758b69dc94c3425f84b';
  if (!existsSync(upstreamAsar) || createHash('sha256').update(readFileSync(upstreamAsar)).digest('hex') !== expected)
    throw Error('请提供 DSH Desktop NEXT v2.0.24-next 的官方 Apple Silicon 发行版，可设置 CIOS_DSH_APP。');
  execFileSync('codesign',['--verify','--deep','--strict',upstream],{stdio:'inherit'});
  const plugins = path.join(stage,'default-plugins');
  mkdirSync(plugins);
  for (const name of ['package.json','package-lock.json'])
    cpSync(path.join(desktop,'default-plugins',name),path.join(plugins,name));
  const install = ['ci','--omit=dev','--legacy-peer-deps','--ignore-scripts','--no-bin-links',
    '--prefer-offline','--no-fund','--no-audit'];
  if (process.env.npm_execpath) install.unshift(process.env.npm_execpath);
  execFileSync(process.env.npm_execpath ? process.execPath : 'npm',install,{cwd:plugins,stdio:'inherit'});
  const nativeMenus = {};
  const distribution = JSON.parse(readFileSync(path.join(desktop,'distribution.json'),'utf8'));
  for (const {name,source} of distribution) {
    const installed = path.join(plugins,'node_modules',name);
    if (source) cpSync(path.join(desktop,source),installed,{recursive:true});
    const manifest = JSON.parse(readFileSync(path.join(installed,'package.json'),'utf8'));
    if (manifest.name !== name) throw Error('分发清单中的插件名称不匹配');
    if (source && manifest.cios?.macMenu) nativeMenus[name] = manifest.cios.macMenu;
  }
  nativeClients.stageNativeClients(plugins);
  writeFileSync(path.join(plugins,'native-menus.json'),JSON.stringify(nativeMenus));
  execFileSync('python3.12',[path.join(desktop,'scripts/stage.py'), stage, ...process.argv.slice(2)], {stdio:'inherit'});
  const shell = path.join(stage,'shell');
  mkdirSync(shell);
  for (const name of ['main.mjs','native-menus.mjs']) cpSync(path.join(desktop,name),path.join(shell,name));
  writeFileSync(path.join(shell,'package.json'),JSON.stringify({name:meta.name, productName:meta.productName,
    version:meta.version, main:meta.main, type:'module'}));
  const version = meta.devDependencies.electron;
  const iconset = path.join(stage, 'CIOS.iconset'), icon = path.join(stage, 'CIOS.icns');
  mkdirSync(iconset);
  execFileSync('swift',['-module-cache-path',path.join(cache,'swift-modules'),path.join(desktop,'scripts/icon.swift'),iconset],{stdio:'inherit'});
  execFileSync('iconutil',['-c','icns',iconset,'-o',icon],{stdio:'inherit'});
  const zipName = 'electron-v'+version+'-darwin-arm64.zip';
  const zipDir = process.env.ELECTRON_ZIP_DIR || path.join(cache,'electron'), zip = path.join(zipDir,zipName);
  if (existsSync(zip)) {
    const sums=JSON.parse(readFileSync(path.join(desktop,'node_modules/electron/checksums.json'),'utf8'));
    if (createHash('sha256').update(readFileSync(zip)).digest('hex') !== sums[zipName]) throw Error('Electron 归档摘要不符');
  }
  const [built] = await packager({dir:shell, out:output, name:'CIOS', platform:'darwin',
    arch:'arm64', electronVersion:version, ...(existsSync(zip)?{electronZipDir:zipDir}:{}),
    appBundleId:'org.cios.workbench', appVersion:meta.version, icon, asar:true, overwrite:true,
    extendInfo:{LSMinimumSystemVersion:'26.0', CFBundleDisplayName:'CIOS'},
    extraResource:[path.join(stage,'engine')]});
  const app = path.join(built,'CIOS.app');
  const resources = path.join(app,'Contents/Resources');
  const dsh = path.join(resources,'dsh');
  mkdirSync(dsh);
  for (const name of ['app.asar','app.asar.unpacked'])
    execFileSync('cp',['-cR',path.join(upstreamResources,name),path.join(dsh,name)]);
  execFileSync('cp',['-cR',path.join(upstreamResources,'runtime'),path.join(resources,'runtime')]);
  execFileSync('cp',['-cR',path.join(stage,'inference'),path.join(resources,'inference')]);
  execFileSync('cp',['-cR',plugins,path.join(resources,'default-plugins')]);
  // Keep the standalone interpreter's links relative to the bundle after moving or copying it.
  cpSync(path.join(stage,'python'),path.join(app,'Contents/Resources/python'),{recursive:true,verbatimSymlinks:true});
  execFileSync('codesign',['--force','--deep','--sign','-',app],{stdio:'inherit'});
  execFileSync('codesign',['--verify','--deep','--strict',app],{stdio:'inherit'});
  console.log(app);
} finally { rmSync(stage,{recursive:true,force:true}); }
