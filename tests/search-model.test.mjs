import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';

const context = vm.createContext({});
vm.runInContext(readFileSync(new URL('../mediaseed/static/search-model.js', import.meta.url), 'utf8'), context);
const results = context.MediaSeedResults;
const now = Date.parse('2026-03-04T12:00:00Z');
const checkedAt = now / 1000;
const row = {name:'Synthetic.Release', account:'site', checkedAt, seeders:2, freeleech:50, size:8000};
const account = {id:'site', checkedAt, status:'ok', stats:{uploaded:16000,downloaded:4000}, globalEvents:[]};
const event = {type:'global_freeleech',endsAt:new Date(now + 60000).toISOString()};
const globalAccount = {...account, globalEvents:[event]};

test('a current account promotion overrides the release price until its exact expiry', () => {
  const local = results.discount(row,account,now);
  assert.equal(local.cost,4000);
  assert.equal(local.projected,2);
  const global = results.discount(row,globalAccount,now);
  assert.equal(global.endsAt,event.endsAt);
  assert.equal(global.free,100);
  assert.equal(global.local,50);
  assert.equal(global.cost,0);
  assert.equal(global.projected,4);
  assert.equal(results.discount(row,globalAccount,now+60000).cost,4000);
  for (const invalid of [{id:'another'}, {status:'error'}, {checkedAt:checkedAt-91}, {checkedAt:checkedAt+6}]) {
    const rate = results.discount(row,{...globalAccount,...invalid},now);
    assert.equal(rate.free,50);
    assert.equal(rate.projected,null);
    assert.equal(rate.globalKnown,false);
  }
  assert.equal(results.discount({...row,account:null},globalAccount,now).free,undefined);
});

test('unknown, stale, and invalid discounts cannot masquerade as zero or free', () => {
  assert.equal(results.discount({...row,freeleech:0},account,now).cost,row.size);
  for (const changes of [{freeleech:null}, {freeleech:'100'}, {freeleech:110}, {checkedAt:checkedAt-270}]) {
    const rate = results.discount({...row,...changes},account,now);
    assert.equal(rate.cost,null);
    assert.equal(rate.projected,null);
    assert.equal(rate.free,null);
  }
  const filters = {...results.defaults(),free:'unknown'};
  const matches = results.trackers([row,{...row,freeleech:null},{...row,freeleech:0}],filters,'all',new Map(),now);
  assert.equal(matches.length,1);
  assert.equal(matches[0].freeleech,null);
  assert.equal(results.includesPublic(filters,'all'),false);
});

test('min seeders, zero-only and source restrictions match on client and server', () => {
  const filters = results.defaults();
  const rows = [0,1,3,null].map(seeders => ({...row,seeders}));
  const match = changes => Array.from(results.trackers(rows,{...filters,...changes},'all',new Map(),now),r => r.seeders);
  assert.equal(results.includesPublic(filters,'all'),true);
  assert.equal(results.includesTracker(filters,'all','site'),true);
  assert.equal(results.includesPublic({...filters,provider:'tracker:site'},'all'),false);
  assert.equal(results.includesTracker({...filters,provider:'plugin:test'},'all','site'),false);
  assert.deepEqual(match({}),[1,3]);
  assert.deepEqual(match({minSeeders:2}),[3]);
  assert.deepEqual(match({availability:'dead',minSeeders:3}),[0]);
  assert.deepEqual(match({availability:'alive',minSeeders:0}),[1,3]);
  assert.equal(results.nativeParams({...filters,availability:'dead'}).zeroOnly,true);
  assert.equal(results.nativeParams({...filters,availability:'dead'}).minSeeders,0);
  assert.equal(results.nativeParams({...filters,availability:'alive',minSeeders:0}).minSeeders,1);
});

test('mixed results sort missing values last in both directions and retain their original ordering', () => {
  const rows = [{size:null},{size:10},{size:3},{size:10}];
  for (const direction of ['asc','desc']) {
    const sorted = results.order(rows,{sort:'size',direction});
    assert.deepEqual(Array.from(sorted,r=>r.size),direction==='asc'?[3,10,10,null]:[10,10,3,null]);
    assert.ok(sorted.indexOf(rows[1]) < sorted.indexOf(rows[3]));
  }
  assert.equal(rows[0].size,null);
});

test('compare needs a second source and exact size in addition to the normalized name', () => {
  const other = {name:'synthetic RELEASE',size:8000,source:'public'};
  const wrong = [{...row,account:'two',size:8001},{...other,name:'another'}, {...other,size:null}];
  assert.equal(results.comparable([row,{...row},...wrong]).size,0);
  const groups = results.comparable([row,other,...wrong]);
  assert.equal(groups.size,2);
  assert.deepEqual(Array.from(groups.get(row)),[row,other]);
  assert.equal(groups.get(row),groups.get(other));
});
