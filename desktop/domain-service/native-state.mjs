// Shared by trusted Dock menu handlers in signed CIOS plugins.
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import path from 'node:path';
import pythonEnvironment from './python-env.cjs';

export function workspace({home,resources}) {
  const python=path.join(resources,'python/bin/python3.12');
  const run=(bin,args)=>promisify(execFile)(bin,args,{env:pythonEnvironment.pythonEnv()});
  const state=async()=>{
    const {stdout}=await run(python,['-I','-B',path.join(import.meta.dirname,'workspace.py'),home,resources]);
    return JSON.parse(stdout).state;
  };
  return {python,run,state};
}
