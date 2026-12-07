const os=require('node:os'),fs=require('node:fs'),{execFileSync}=require('node:child_process');
function telemetry(){
 const d=fs.statfsSync('/'); const total=d.blocks*d.bsize,available=d.bavail*d.bsize;
 const interfaces=Object.entries(os.networkInterfaces()).filter(([n])=>n!=='lo').map(([name,items])=>({name,active:items.some(x=>!x.internal)}));
 return {hostname:os.hostname(),cpus:os.cpus().length,freeGiB:(os.freemem()/2**30).toFixed(1),totalGiB:(os.totalmem()/2**30).toFixed(1),uptimeMinutes:Math.floor(os.uptime()/60),load:os.loadavg().map(x=>Number(x.toFixed(2))),disk:{totalGiB:Math.round(total/2**30),availableGiB:Math.round(available/2**30)},interfaces,observedAt:new Date().toISOString()};
}
function processes(){return execFileSync('/usr/bin/ps',['-eo','pid,pcpu,pmem,comm','--sort=-pcpu'],{encoding:'utf8',timeout:2000,maxBuffer:1048576}).trim().split('\n').slice(1,31).map(l=>{const [pid,cpu,memory,...name]=l.trim().split(/\s+/);return {pid:Number(pid),cpu:Number(cpu),memory:Number(memory),name:name.join(' ')};});}
module.exports={telemetry,processes};
