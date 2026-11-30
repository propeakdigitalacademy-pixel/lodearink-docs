import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
const catalog=JSON.parse(readFileSync(new URL('../data/catalog.json',import.meta.url),'utf8'));
const contracts=JSON.parse(readFileSync(new URL('../data/contracts.json',import.meta.url),'utf8'));
const root=new URL('../',import.meta.url);
const groups=JSON.parse(execFileSync('python',['-c',`
import json,sys
sys.path.insert(0,"scripts")
from update_catalog import group
paths=json.load(sys.stdin)
print(json.dumps({path:group(path) for path in paths}))
`],{cwd:root,input:JSON.stringify([...catalog.endpoints.map(e=>e.path),'/unrecognized/download','/playstore-extra/download']),encoding:'utf8'}));

test('source contracts and catalog use the same explicit service taxonomy',()=>{
  assert.equal(contracts.endpoints.length,375);
  assert.equal(catalog.endpoints.length,375);
  assert.deepEqual(new Set(contracts.endpoints.map(e=>e.path)),new Set(catalog.endpoints.map(e=>e.path)));
  for(const document of [contracts,catalog]){
    for(const entry of document.endpoints){
      assert.equal(entry.category,groups[entry.path],entry.path);
      assert.notEqual(entry.category,'Other Tools',`${entry.path}: inventory route must be classified`);
    }
  }
});
test('only social-media providers belong to Social Downloaders',()=>{
  const allowed=new Set(['tiktok','fb','twitter','ig','pinterest','reddit','ytdl']);
  const social=catalog.endpoints.filter(e=>e.category==='Social Downloaders');
  assert.ok(social.length);
  for(const entry of social)assert.ok(allowed.has(entry.path.split('/')[1]),entry.path);
  const expected={'/playstore/app':'App Stores','/uptodown/download':'App Stores','/mediafire/download':'File Downloads','/hn/top':'Developer News','/spdl/info':'Audio & Music','/spotsearch/song':'Audio & Music','/aio':'Media Downloaders','/aiov2':'Media Downloaders'};
  Object.assign(expected,{
    '/chatbot-ai/gpt4':'Text AI','/chatbot-ai/image-generation':'Image AI',
    '/summarizer/summarize':'Text AI','/transcribe/summary':'Text AI',
    '/transcribe/transcribe':'Audio & Music','/ai/:slug/chat':'Text AI',
    '/ai/:slug/vision':'Vision AI','/aiartgen/video':'Video AI',
    '/photoflux/video/status':'Video AI','/photoflux/image/status':'Image AI',
    '/soundcloud/download':'Audio & Music','/joox/stream':'Audio & Music',
    '/webtoon/image':'Entertainment','/placeholder/posts':'Developer Tools',
    '/weather/current':'Utilities','/nmail/inbox':'Utilities',
    '/removebgv3/remove':'Media Tools',
    '/cloudstorage/upload':'Uploads','/web2apk/build':'Developer Tools'
  });
  Object.assign(expected,{
    '/aiartgen/upload':'Uploads','/aiartgen/status':'Media Tools',
    '/aiartgen/result':'Media Tools','/aiart/character-sessions':'Text AI',
    '/aiart/character-tags':'Text AI'
  });
  for(const [path,category] of Object.entries(expected))assert.equal(groups[path],category,path);
  for(const path of ['/unrecognized/download','/playstore-extra/download'])assert.equal(groups[path],'Other Tools');
  assert.ok(catalog.endpoints.filter(e=>e.category==='Text AI').length>4);
});
test('source-reviewed routes require an explicit live-probe opt-in',()=>{
  const result=execFileSync('python',['-c',`
import sys
sys.path.insert(0,"scripts")
from update_catalog import should_probe_route
source={"path":"/aiartgen/video","sourceOnly":True}
live={"path":"/health"}
assert not should_probe_route(source)
assert should_probe_route(source,True)
assert should_probe_route(live)
`],{cwd:root,encoding:'utf8'});
  assert.equal(result,'');
});
test('dynamic AI paths use model examples and successful binary responses stay online',()=>{
  const result=execFileSync('python',['-c',`
import sys
sys.path.insert(0,"scripts")
from update_catalog import classify,path_parameter_value,redact,redact_url
assert path_parameter_value("slug","/ai/:slug/chat")=="nvidia-nemotron-3-5-lightning-free"
assert path_parameter_value("slug","/ai/:slug/vision")=="nvidia-nemotron-3-nano-omni-30b-a3b-free"
assert classify({"httpStatus":200,"contentType":"image/png","error":"curl: (63) Maximum file size exceeded","_parsed":None})[0]=="online"
assert classify({"httpStatus":404,"response":"Unknown endpoint","_parsed":{"error":"Unknown endpoint"}})[0]=="offline"
clean=redact({"email":"demo@example.invalid","emailCount":3,"message":"Contact demo@example.invalid","apiKey":"private"})
assert clean=={"email":"[redacted]","emailCount":3,"message":"Contact [redacted email]","apiKey":"[redacted]"}
assert "demo%40example.invalid" not in redact_url("https://api.example/test?email=demo%40example.invalid")
`],{cwd:root,encoding:'utf8'});
  assert.equal(result,'');
});
test('saved evidence reclassification prunes removed routes without API calls',()=>{
  const result=execFileSync('python',['-c',`
import contextlib,io,json,pathlib,sys,tempfile
from unittest.mock import patch
sys.path.insert(0,"scripts")
import update_catalog as module
with tempfile.TemporaryDirectory() as directory:
 root=pathlib.Path(directory);(root/"data").mkdir()
 contract={"version":2,"endpoints":[{"path":"/bg/remove","service":"Background Removal","category":"Media Tools","requests":{"GET":{"query":{"url":""}}}}]}
 catalog={"version":2,"discoveredAt":"kept","endpoints":[
  {"path":"/bg/remove","service":"Old","category":"Other Tools","methods":[],"providedMethods":[],"sample":{"method":"GET"},"methodSamples":{"GET":{"method":"GET"}},"status":{"state":"unknown"},"verified":False,"safeCheck":False,"evidence":[{"method":"GET","httpStatus":200,"contentType":"image/png","error":"curl: (63) Maximum file size exceeded","response":"","checkedAt":"checked"}]},
  {"path":"/removed","service":"Old","category":"Other Tools","evidence":[]}
 ]}
 (root/"data/contracts.json").write_text(json.dumps(contract))
 (root/"data/catalog.json").write_text(json.dumps(catalog))
 with patch.object(module,"ROOT",root),patch.object(sys,"argv",["update_catalog.py","--reclassify-existing"]),patch.object(module,"probe",side_effect=AssertionError("must not probe")),patch.object(module.subprocess,"run",side_effect=AssertionError("must not download")),contextlib.redirect_stdout(io.StringIO()):
  module.main()
 updated=json.loads((root/"data/catalog.json").read_text())
 assert updated["discoveredAt"]=="kept" and len(updated["endpoints"])==1
 entry=updated["endpoints"][0]
 assert entry["path"]=="/bg/remove" and entry["service"]=="Background Removal"
 assert entry["category"]=="Media Tools" and entry["methods"]==["GET"]
 assert entry["status"]["state"]=="online"
`],{cwd:root,encoding:'utf8'});
  assert.equal(result,'');
});
test('selected route refresh preserves every unselected catalog record',()=>{
  const result=execFileSync('python',['-c',`
import contextlib,io,json,pathlib,sys,tempfile
from unittest.mock import patch
sys.path.insert(0,"scripts")
import update_catalog as module
with tempfile.TemporaryDirectory() as directory:
 root=pathlib.Path(directory);(root/"data").mkdir()
 entries=[
  {"path":"/ai/:slug/chat","service":"AI Models","category":"Text AI","requests":{"GET":{"query":{"q":"hello"}}}},
  {"path":"/llama/chat","service":"Llama","category":"Text AI","requests":{"GET":{"query":{"q":"hello"}}}}
 ]
 catalog={"version":2,"discoveredAt":"old","endpoints":[
  {"path":entry["path"],"service":entry["service"],"category":entry["category"],"status":{"state":"unknown"}}
  for entry in entries
 ]}
 (root/"data/contracts.json").write_text(json.dumps({"version":2,"endpoints":entries}))
 (root/"data/catalog.json").write_text(json.dumps(catalog))
 def fake_update(entry,old,fixture):
  return {**old,"status":{"state":"online"},"checked":True}
 with patch.object(module,"ROOT",root),patch.object(sys,"argv",["update_catalog.py","--refresh-path","/ai/:slug/chat"]),patch.object(module,"update",side_effect=fake_update),patch.object(module.subprocess,"run",side_effect=AssertionError("must not download")),contextlib.redirect_stdout(io.StringIO()):
  module.main()
 updated=json.loads((root/"data/catalog.json").read_text())
 by_path={entry["path"]:entry for entry in updated["endpoints"]}
 assert by_path["/ai/:slug/chat"]["checked"] is True
 assert by_path["/llama/chat"]["status"]["state"]=="unknown"
`],{cwd:root,encoding:'utf8'});
  assert.equal(result,'');
});
test('offline example refresh preserves historical evidence while changing samples',()=>{
  const result=execFileSync('python',['-c',`
import contextlib,io,json,pathlib,sys,tempfile
sys.path.insert(0,"scripts")
import update_catalog as module
with tempfile.TemporaryDirectory() as directory:
 root=pathlib.Path(directory);(root/"data").mkdir()
 original={"url":"https://api.lodearink.name.ng/search?q=Replit","response":"saved evidence"}
 catalog={"endpoints":[{"path":"/search","sample":{"method":"GET","url":original["url"]},"methodSamples":{},"parameters":[{"name":"q","example":"Replit"}],"evidence":[original]}]}
 (root/"data/catalog.json").write_text(json.dumps(catalog))
 with contextlib.redirect_stdout(io.StringIO()):
  module.refresh_catalog_examples(root)
 updated=json.loads((root/"data/catalog.json").read_text())["endpoints"][0]
 assert "Replit" not in updated["sample"]["url"]
 assert updated["parameters"][0]["example"]!="Replit"
 assert updated["evidence"]==[original]
`],{cwd:root,encoding:'utf8'});
  assert.equal(result,'');
});
test('offline regrouping preserves evidence and rejects mismatched inventories before writing',()=>{
  execFileSync('python',['-c',`
import copy,json,pathlib,sys,tempfile
from unittest.mock import patch
sys.path.insert(0,"scripts")
import update_catalog as module
with tempfile.TemporaryDirectory() as directory:
 root=pathlib.Path(directory)
 (root/"data").mkdir()
 fixture={"version":2,"discoveredAt":"2026-11-27T08:00:00Z","endpoints":[
  {"path":"/playstore/app","category":"Social Downloaders","service":"Play Store","status":{"state":"online","checkedAt":"unchanged"},"evidence":[{"response":"actual response"}],"requests":{"GET":{"query":{"id":"org.example"}}}},
  {"path":"/spdl/info","category":"Social Downloaders","service":"Spotify","status":{"state":"degraded"},"evidence":[{"httpStatus":503}]}
 ]}
 for name in ["contracts","catalog"]:(root/"data"/(name+".json")).write_text(json.dumps(fixture))
 with patch.object(module,"ROOT",root),patch.object(sys,"argv",["update_catalog.py","--regroup-only"]),patch.object(module,"probe",side_effect=AssertionError("must not probe")),patch.object(module.subprocess,"run",side_effect=AssertionError("must not download")):
  module.main()
 for name in ["contracts","catalog"]:
  updated=json.loads((root/"data"/(name+".json")).read_text())
  assert updated["discoveredAt"]==fixture["discoveredAt"]
  for entry in updated["endpoints"]:
   original=copy.deepcopy(next(x for x in fixture["endpoints"] if x["path"]==entry["path"]))
   original["category"]=module.group(original["path"])
   assert entry==original
 path=root/"data/contracts.json"
 mismatch=copy.deepcopy(fixture);mismatch["endpoints"].pop()
 path.write_text(json.dumps(mismatch))
 before={name:(root/"data"/(name+".json")).read_text() for name in ["contracts","catalog"]}
 try:module.regroup_inventory(root)
 except ValueError:pass
 else:raise AssertionError("mismatched inventory accepted")
 assert all((root/"data"/(name+".json")).read_text()==value for name,value in before.items())
`],{cwd:root,encoding:'utf8'});
});
