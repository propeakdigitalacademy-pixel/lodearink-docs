import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {taskFollowup} from '../js/task-followup.js';
import {routeSlug,endpointLink,matchEndpointLocation} from '../js/routes.js';
import {createOgSvg} from '../scripts/og-template.mjs';
import {inspectPng,sharingTags} from '../scripts/check-sharing.mjs';
const data=JSON.parse(readFileSync(new URL('../data/catalog.json',import.meta.url),'utf8'));
const inventory=data.endpoints;
const site=JSON.parse(readFileSync(new URL('../site.config.json',import.meta.url),'utf8'));
test('all endpoint links use unique extensionless paths',()=>{
  for(const page of ['docs','playground']){
    const links=inventory.map(e=>endpointLink(page,e.path));
    assert.equal(new Set(links).size,inventory.length);
    for(const e of inventory){
      const pathname=endpointLink(page,e.path);
      assert.ok(!pathname.includes('.html'));
      assert.equal(matchEndpointLocation(inventory,page,{pathname,search:''})?.path,e.path);
    }
  }
  assert.equal(routeSlug('/reddit/r/:subreddit'),'reddit/r/subreddit');
  assert.equal(matchEndpointLocation(inventory,'docs',{pathname:'/docs',search:'?endpoint=%2Fhealth'}).path,'/health');
});
test('task cards fill returned IDs and preserve the exact status URL',()=>{
  const value=taskFollowup({task_id:'real-job-id',status:'queued',status_url:'/aivideo/wan/status'},'https://api.lodearink.name.ng/aivideo/wan',inventory);
  assert.equal(value.id,'real-job-id');assert.equal(new URL(value.url).searchParams.get('task_id'),'real-job-id');assert.equal(value.done,false);
  const provided='https://api.lodearink.name.ng/image/z-turbo/status?task_id=id%2B123&mode=short';
  assert.equal(taskFollowup({task_id:'id+123',status_url:provided},'https://api.lodearink.name.ng/image/z-turbo/submit',inventory).url,provided);
});
test('task status can be requested repeatedly, even when its runtime URL is not in the catalog',()=>{
  const pending=taskFollowup({task_id:'job-7',status:'processing'},'https://api.lodearink.name.ng/image/z-turbo/status?task_id=job-7',inventory);
  assert.ok(pending);assert.equal(pending.done,false);
  const done=taskFollowup({task_id:'job-7',status:'success',image_url:'https://example.com/result.png'},pending.url,inventory);
  assert.equal(done.done,true);
  const failed=taskFollowup({task_id:'job-7',status:'failed'},pending.url,inventory);
  assert.equal(failed.done,true);
});
test('task cards reject foreign origins, credentials, scripts and missing identifiers',()=>{
  for(const url of ['https://evil.example/status','javascript:alert(1)','https://name:password@api.lodearink.name.ng/status']){
    assert.equal(taskFollowup({task_id:'1',status_url:url},'https://api.lodearink.name.ng/aivideo/wan',inventory),null);
  }
  assert.equal(taskFollowup({status:'queued'},'https://api.lodearink.name.ng/aivideo/wan',inventory),null);
});
test('the sharing renderer escapes markup and uses only supplied availability',()=>{
  const svg=createOgSvg({title:'<script>alert("x")</script>',path:'/health',status:'offline',checkedAt:'2026-11-27 08:00 UTC'});
  assert.ok(svg.includes('&lt;script&gt;'));assert.ok(!svg.includes('<script>'));
  assert.ok(svg.includes('offline'));assert.ok(svg.includes('2026-11-27'));
  assert.ok(svg.includes('width="1200"'));assert.ok(svg.includes('height="630"'));
  assert.doesNotMatch(svg,/<pattern|grid/i);
  assert.match(svg,/<rect width="1200" height="630" fill="#000"\/>/);
  assert.match(svg,/<text x="600" y="258" text-anchor="middle"[^>]*font-size="88"/);
  assert.match(svg,/id="blueAccent"/);
  assert.match(svg,/id="redAccent"/);
  assert.match(svg,/id="greenAccent"/);
  assert.match(svg,/filter id="shadow"/);
  assert.doesNotMatch(createOgSvg({path:'/'}),/<text[^>]*>\/<\/text>/);
  const homeSvg=createOgSvg({title:'Build more.\nIntegrate faster.',path:'/'});
  assert.ok(homeSvg.includes('Integrate faster.'));
  assert.ok(!homeSvg.includes('Integrate…'));
});
test('built endpoint HTML exposes individual social metadata without JavaScript',()=>{
  const manifest=JSON.parse(readFileSync(new URL('../dist/share-manifest.json',import.meta.url),'utf8'));
  const origin=new URL(site.url).origin;
  assert.equal(manifest.origin,origin);
  assert.equal(manifest.pages.length,inventory.length*2+8);
  assert.equal(manifest.pages.some(page=>page.path==='/monitoring-setup'),false);
  assert.equal(existsSync(new URL('../dist/monitoring-setup.html',import.meta.url)),false);
  const decoded=new Set();
  for(const page of manifest.pages){
    const filename=page.path==='/'?'index':page.path.slice(1);
    const html=readFileSync(new URL('../dist/'+filename+'.html',import.meta.url),'utf8');
    const {meta,canonical,favicon}=sharingTags(html);
    const canonicalPath=page.path.startsWith('/playground/')?page.path.replace(/^\/playground\//,'/docs/'):page.path;
    const noIndex=page.path==='/404'||page.path.startsWith('/playground/');
    const schemas=[...html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/gi)].map(match=>JSON.parse(match[1]));
    assert.equal(canonical,origin+canonicalPath);
    assert.equal(favicon,origin+'/favicon.svg');
    assert.equal(meta.get('robots'),noIndex?'noindex,follow':'index,follow,max-image-preview:large');
    assert.ok(schemas.some(schema=>schema['@type']==='WebSite'&&schema.url===origin+'/'));
    assert.ok(schemas.some(schema=>schema['@type']==='Brand'&&schema.name==='Lodearink'&&schema.alternateName==='Lodearink API'));
    assert.ok(schemas.some(schema=>schema['@type']==='WebPage'&&schema.url===origin+canonicalPath));
    assert.equal(meta.get('og:url'),canonical);
    assert.equal(meta.get('og:image'),origin+page.image);
    assert.equal(meta.get('og:image:secure_url'),origin+page.image);
    assert.equal(meta.get('twitter:image'),origin+page.image);
    assert.equal(meta.get('twitter:card'),'summary_large_image');
    assert.equal(meta.get('og:image:type'),'image/png');
    assert.equal(meta.get('og:image:width'),'1200');
    assert.equal(meta.get('og:image:height'),'630');
    assert.ok(meta.get('og:image:alt'));
    assert.doesNotMatch(html.match(/<title>(.*?)<\/title>/)?.[1]||'',/[—–]/,`${page.path}: page title`);
    for(const key of ['og:title','twitter:title','og:description','twitter:description']){
      assert.doesNotMatch(meta.get(key)||'',/[—–]/,`${page.path}: ${key}`);
    }
    for(const former of ['https://docs.lodearink.name.ng','https://lodearink-docs-o4dd.vercel.app']){
      if(former!==origin)assert.ok(!html.includes(former),`${page.path}: obsolete origin in HTML`);
    }
    const png=new URL('../dist'+page.image,import.meta.url);
    assert.ok(existsSync(png));
    const buffer=readFileSync(png);assert.equal(buffer.toString('hex',0,8),'89504e470d0a1a0a');
    assert.equal(buffer.readUInt32BE(16),1200);assert.equal(buffer.readUInt32BE(20),630);
    if(!decoded.has(page.image)){inspectPng(buffer);decoded.add(page.image);}
    if(page.endpoint){
      assert.ok(html.includes(page.endpoint));
      if(page.path.startsWith('/docs/')){
        const status=page.status.state.replaceAll('-',' ');
        assert.ok(html.includes('Recorded status: '+status)||html.includes('Catalog status: '+status));
      }
      else assert.equal(meta.get('robots'),'noindex,follow');
    }
  }
  const homeHtml=readFileSync(new URL('../dist/index.html',import.meta.url),'utf8');
  assert.match(homeHtml,/<meta name="google-site-verification" content="RPiGy8r3svoq47pjU3RvLSWPP0vpPTeb8HdwPQX0FjY">/);
  assert.match(homeHtml,/Lodearink API<\/strong> is a developer API/);
  assert.ok(homeHtml.includes(data.baseUrl));
  assert.doesNotMatch(homeHtml,/Loading (?:API catalog|endpoints|categories)/i);
  assert.equal((homeHtml.match(/class="panel category-card"/g)||[]).length,new Set(inventory.map(endpoint=>endpoint.category)).size);
  const docsHtml=readFileSync(new URL('../dist/docs.html',import.meta.url),'utf8');
  assert.doesNotMatch(docsHtml,/Loading endpoints|Choose an endpoint/i);
  assert.ok(docsHtml.includes(`${inventory.length} documented routes across ${new Set(inventory.map(endpoint=>endpoint.category)).size} categories`));
  assert.ok(docsHtml.includes(data.baseUrl));
  assert.equal((docsHtml.match(/data-path="/g)||[]).length,inventory.length);
  const docsSchemas=[...docsHtml.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/gi)].map(match=>JSON.parse(match[1]));
  assert.equal(docsSchemas.find(schema=>schema['@type']==='ItemList')?.numberOfItems,inventory.length);
  const searchPage=manifest.pages.find(page=>page.path===endpointLink('docs','/search'));
  const searchHtml=readFileSync(new URL('../dist/'+searchPage.path.slice(1)+'.html',import.meta.url),'utf8');
  assert.ok(searchHtml.includes('https://api.lodearink.name.ng'));
  assert.ok(searchHtml.includes('Ada Lovelace'));
  assert.ok(searchHtml.includes('Parameters'));
  assert.ok(existsSync(new URL('../dist/favicon.svg',import.meta.url)));
  assert.match(readFileSync(new URL('../dist/favicon.svg',import.meta.url),'utf8'),/<svg\b/);
  assert.equal(decoded.size,inventory.length+8);
  for(const filename of ['../js/status.js','../js/usage.js']){
    const source=readFileSync(new URL(filename,import.meta.url),'utf8');
    assert.doesNotMatch(source,/monitoring-setup|setup guide/i);
  }
  const sitemap=readFileSync(new URL('../dist/sitemap.xml',import.meta.url),'utf8');
  const locations=[...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map(m=>m[1]);
  assert.equal(locations.length,manifest.pages.filter(page=>page.path!=='/404'&&!page.path.startsWith('/playground/')).length);
  for(const url of locations)assert.equal(new URL(url).origin,origin);
  assert.ok(!locations.includes(origin+'/404'));
  assert.ok(!locations.some(url=>url.includes('/playground/')));
  const robots=readFileSync(new URL('../dist/robots.txt',import.meta.url),'utf8');
  assert.match(robots,/^User-agent: \*\nAllow: \/$/m);
  for(const bot of ['Googlebot','Google-Extended','Bingbot','Applebot','OAI-SearchBot','GPTBot','ChatGPT-User','PerplexityBot','ClaudeBot','Claude-SearchBot']){
    assert.ok(robots.includes(`User-agent: ${bot}\nAllow: /`),`${bot} should be allowed to crawl`);
  }
  assert.ok(robots.includes('Sitemap: '+origin+'/sitemap.xml'));
  const llms=readFileSync(new URL('../dist/llms.txt',import.meta.url),'utf8');
  assert.ok(llms.startsWith('# Lodearink API documentation'));
  assert.ok(llms.includes('Product: Lodearink API'));
  assert.ok(llms.includes('https://api.lodearink.name.ng'));
  assert.ok(llms.includes(`${inventory.length} endpoints`));
  assert.ok(llms.includes(`- [API reference](${origin}/docs)`));
  assert.ok(llms.includes(`- [XML sitemap](${origin}/sitemap.xml)`));
  assert.equal(llms.split('\n').filter(line=>line.startsWith('- [')&&line.includes(`](${origin}/docs/`)).length,inventory.length);
  // The configured domain can change without editing the build or the sharing checker.
  for(const filename of ['../scripts/build.mjs','../scripts/check-sharing.mjs']){
    const source=readFileSync(new URL(filename,import.meta.url),'utf8');
    assert.doesNotMatch(source,/https:\/\/(?:docs\.lodearink\.name\.ng|lodearink-docs-o4dd\.vercel\.app)/);
  }
});
test('sharing validation rejects truncated images and invalid compressed pixel data',()=>{
  const manifest=JSON.parse(readFileSync(new URL('../dist/share-manifest.json',import.meta.url),'utf8'));
  const png=readFileSync(new URL('../dist'+manifest.pages[0].image,import.meta.url));
  assert.throws(()=>inspectPng(png.subarray(0,50)));
  const corrupt=Buffer.from(png);
  for(let offset=8;offset+12<=corrupt.length;offset+=12+corrupt.readUInt32BE(offset)){
    if(corrupt.toString('ascii',offset+4,offset+8)==='IDAT'){corrupt[offset+8]^=255;break;}
  }
  assert.throws(()=>inspectPng(corrupt));
});
