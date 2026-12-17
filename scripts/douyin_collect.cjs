'use strict';
// Node owns Chrome. Python owns inventory validation and exports. No session data in IPC.
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const {run}=require('./douyin_guest.cjs');
const [python,...args]=process.argv.slice(2);
const proc=spawn(python,[...args,'--browser-stdio'],{stdio:['pipe','pipe','inherit'],windowsHide:true});
proc.on('error',()=>{console.error('python_launch_failed');process.exitCode=1;});
proc.on('close',code=>{process.exitCode=code??1;});
proc.stdin.on('error',()=>{process.exitCode=1;});
let started=false;
const emit=data=>{if(proc.stdin.writable)proc.stdin.write(JSON.stringify(data)+'\n');};
createInterface({input:proc.stdout,crlfDelay:Infinity}).on('line',line=>{
  if(!started && line.startsWith('{"browser_job":')) {
    started=true;
    const job=JSON.parse(line).browser_job;
    run(job,emit).catch(e=>emit({sessionIssue:
      e.message==='unsafe_session_dir'?'unsafe_session_dir':
      e.code==='MODULE_NOT_FOUND'?'playwright_core_missing':'browser_session_failed'
    })).finally(()=>proc.stdin.end());
  } else console.log(line);
});
