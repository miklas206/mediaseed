import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
const context=vm.createContext({});
vm.runInContext(readFileSync(new URL('../mediaseed/static/history-chart.js',import.meta.url),'utf8'),context);
const model=context.MediaSeedHistoryChart.model;
const sample=(at,value,extra={})=>({at,stats:{ratio:value,uploaded:value,downloaded:value},...extra});
test('history preserves real zero, negative buffer, unknown values and single points',()=>{
 const data=model([sample(900,0),sample(1800,null),sample(2700,2)],'ratio');
 assert.equal(data.known,2);assert.equal(data.points[1].value,null);assert.equal((data.path.match(/M/g)||[]).length,1);
 assert.equal(model([sample(900,0)],'ratio').points[0].x,300);
 assert.equal(model([{at:900,stats:{buffer:-100}}],'buffer').low,-100);
 assert.equal(model([sample(900,NaN),sample(1800,Infinity),sample(2700,'3')],'ratio').known,0);
 assert.equal(model([],'ratio').path,'');
});
test('history distinguishes straight joins from the measured slopes across gaps and resets',()=>{
 for(const rows of [[sample(900,1),sample(3600,2)],[sample(900,1),sample(1800,2,{gapBefore:true})],[sample(900,1),sample(1800,2,{gapMetrics:['ratio']})]]){
  assert.equal(model(rows,'ratio').connections,1);
 }
 const reset=[sample(900,100),sample(1800,1)];
 for(const key of ['uploaded','downloaded'])assert.equal(model(reset,key).connections,1);
 assert.equal(model(reset,'ratio').connections,0);
 assert.equal(model([sample(900,1),sample(4500,2)],'ratio',3600).connections,0);
});

test('area shading connects every measured segment including isolated observations',()=>{
 const rows=[sample(900,1),sample(1800,2),sample(5400,3),sample(6300,4),sample(9000,5)];
 const data=model(rows,'ratio');
 assert.equal((data.path.match(/M/g)||[]).length,1);
 assert.equal((data.area.match(/M/g)||[]).length,1);
 assert.equal((data.path.match(/L/g)||[]).length,2);
 assert.equal(data.points.at(-1).breakBefore,true);
 assert.equal((data.area.match(/Z/g)||[]).length,1);
});


test('smooth curves preserve observations, extrema and a readable right axis',()=>{
 const rows=[sample(900,1),sample(1800,1.01),sample(2700,4),sample(3600,2),sample(4500,2)];
 const data=model(rows,'ratio',900,360,{left:8,right:100});
 assert.equal(data.points[0].x,8);assert.equal(data.points.at(-1).x,260);
 const segments=[...data.path.matchAll(/C([\d.-]+),([\d.-]+) ([\d.-]+),([\d.-]+) ([\d.-]+),([\d.-]+)/g)];
 assert.equal(segments.length,4);
 for(const [i,segment] of segments.entries()){
  const a=data.points[i],b=data.points[i+1],lower=Math.min(a.y,b.y)-.01,upper=Math.max(a.y,b.y)+.01;
  for(let step=0;step<=20;step++){
   const t=step/20,y=(1-t)**3*a.y+3*(1-t)**2*t*Number(segment[2])+3*(1-t)*t*t*Number(segment[4])+t**3*b.y;
   assert(y>=lower&&y<=upper,'Smoothing must not invent an overshoot');
  }
  assert(Math.abs(Number(segment[5])-b.x)<.01);assert(Math.abs(Number(segment[6])-b.y)<.01);
 }
});

test('changes keep the last reading and mark interruptions independently of smoothing',()=>{
 const rows=[1,1,1,2,2,3,3].map((value,i)=>sample(900+i*900,value));
 const data=model(rows,'ratio',900,600,{left:8,right:100},{changes:true});
 assert.deepEqual(Array.from(data.points,p=>p.at),[900,3600,5400,6300]);
 assert.equal((data.path.match(/M/g)||[]).length,1);
 assert.equal((data.path.match(/C/g)||[]).length,3);
 const gap=model([sample(900,1),sample(1800,1),sample(5400,2)],'ratio',900,600,{left:8,right:100},{changes:true});
 assert.equal(gap.connections,1);
 for(const key of ['real_uploaded','real_downloaded']){
  const physical=[100,101,1,2].map((value,i)=>({at:600+i*60,stats:{[key]:value}}));
  const reset=model(physical,key,60,600,{left:8,right:100},{changes:true});
  assert.equal(reset.connections,1);
 }
 const long=model(Array.from({length:100},(_,i)=>sample(900+i*900,i)),'ratio',900,600,{left:8,right:100},{changes:true});
 assert.equal(long.points.length,60);assert.equal(long.points[0].value,40);
});

test('the chart reports net movement only across a continuous observation window',()=>{
 const {movement}=context.MediaSeedHistoryChart;
 assert.equal(movement(model([sample(900,1),sample(1800,0)],'ratio')),-1);
 assert.equal(movement(model([sample(900,1),sample(1800,1)],'uploaded')),0);
 for(const rows of [[],[sample(900,1)],[sample(900,null),sample(1800,1)],
  [sample(900,5),sample(1800,2)],[sample(900,1),sample(3600,3)]]){
  assert.equal(movement(model(rows,'uploaded')),null);
 }
 const series=model([sample(900,1),sample(1800,2),sample(3600,3),sample(4500,4)],'uploaded');
 assert.equal((series.area.match(/Z/g)||[]).length,1);
 assert.equal(series.connections,1);
});

test('multi-series readouts retain exact observations at a common time, never interpolations',()=>{
 const rows=[sample(900,1),sample(1800,1),sample(2700,2),sample(3600,null)];
 const both=model(rows,'ratio',900,860,{left:12,right:12},{changes:true,times:new Set([900,1800,2100,2700,3600]),height:216});
 assert.deepEqual(Array.from(both.points,p=>[p.at,p.value]),[[900,1],[1800,1],[2700,2],[3600,null]]);
 assert.equal(both.height,216);
 assert.ok(both.area.endsWith(',190 Z'));
 assert.equal(context.MediaSeedHistoryChart.movement(both),null);
});

test('guides span the known endpoints exactly, including several missing readings in a row',()=>{
 const rows=[sample(900,null),sample(1800,0),sample(2700,null),sample(3600,null),sample(4500,4),sample(5400,null)];
 const data=model(rows,'ratio',900,500,{left:0,right:0});
 assert.equal(data.known,2);
 assert.equal(data.path,'M100.00,139.45 L400.00,32.55');
 assert.equal(data.area,'M100.00,139.45 L400.00,32.55 L400.00,148 L100.00,148 Z');
 assert.equal(context.MediaSeedHistoryChart.movement(data),null);
 assert.deepEqual(Array.from(data.points,p=>p.value),[null,0,null,null,4,null]);
 for(const rows of [[],[sample(900,null)],[sample(900,null),sample(1800,1),sample(2700,null)]]){
   const sparse=model(rows,'ratio');
   assert.equal(sparse.connections,0);
   assert.equal(sparse.area,'');
 }
});

test('one continuous drawing joins a time gap, a null, a metric flag and a reset',()=>{
 const rows=[sample(900,1),sample(1800,2),sample(4500,3),sample(5400,null),
   sample(6300,4),sample(7200,5,{gapMetrics:['uploaded']}),sample(8100,1),sample(9000,2)];
 for(const changes of [true,false]){
   const data=model(rows,'uploaded',900,800,{left:10,right:10},{changes});
   assert.equal((data.path.match(/L/g)||[]).length,4);
   assert.equal((data.path.match(/C/g)||[]).length,2);
   assert.equal((data.area.match(/M/g)||[]).length,1);
   assert.equal(context.MediaSeedHistoryChart.movement(data),null);
   assert(!/NaN|undefined|Infinity/.test(data.area+data.path));
   assert.equal((model(rows,'ratio',900,800,{left:10,right:10},{changes}).path.match(/L/g)||[]).length,2);
 }
});

test('a series with constant readings stays visible over its full duration, even at zero',()=>{
 for(const level of [0,5,-2]){
   const rows=Array.from({length:90},(_,i)=>sample(900+i*900,level));
   const flat=model(rows,'ratio',900,400,{left:8,right:12},{changes:true});
   assert.deepEqual(Array.from(flat.points,p=>p.at),[900,81000]);
   assert.equal(flat.points[0].y,flat.points[1].y);
   assert.ok(flat.path.includes('C'));
   assert.equal(flat.connections,0);
   assert.equal(context.MediaSeedHistoryChart.movement(flat),0);
   rows[40].gapBefore=true;
   const paused=model(rows,'ratio',900,400,{left:8,right:12},{changes:true});
   assert.deepEqual(Array.from(paused.points,p=>p.at),[900,36000,36900,81000]);
   assert.equal(paused.connections,1);
   assert.equal(context.MediaSeedHistoryChart.movement(paused),null);
 }
});

test('short speed graph uses the same endpoints as the detail view',()=>{
 const data=context.MediaSeedHistoryChart.trace([{x:2,y:13},{x:12,y:8,breakBefore:true},{x:34,y:4}]);
 assert.ok(data.path.startsWith('M2.00,13.00 L12.00,8.00 C'));
 assert.equal(data.area,'');
 assert.ok(data.path.includes('C'));
});

test('every measured point belongs to one continuous stroke with the same outline as the fill',()=>{
 for (const width of [320,390,768,1440]) for (const changes of [true,false]){
   const rows=Array.from({length:160},(_,i)=>sample(900+i*900,i%9===1?null:i%13,{gapBefore:i%7===0}));
   for (const key of ['ratio','uploaded']){
     const data=model(rows,key,900,width,{left:8,right:12},{changes});
     assert.equal((data.path.match(/M/g)||[]).length,1);
     assert.equal((data.path.match(/[LC]/g)||[]).length,data.known-1);
     assert.equal((data.path.match(/L/g)||[]).length,data.connections);
     assert.ok(data.area.startsWith(data.path+' L'));
     assert(!/NaN|undefined|Infinity/.test(data.area));
   }
 }
});
