'use strict';
(function(){
  const roomCount=n=>n===1?'1 room':`${n} rooms`;
  const node=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n;};
  const button=(label,action)=>{const b=node('button',label);b.type='button';b.onclick=action;return b;};
  const style=document.createElement('link');style.rel='stylesheet';style.href='/request_routes.css';document.head.append(style);
  async function api(path,data){
    const response=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    const result=await response.json();if(!response.ok)throw Error(result.error||'Search failed');return result;
  }
  const stop=new Set('a an the i me my our please can could would you to for from with and of this that want need use make create'.split(' '));
  function score(module,query){
    const terms=[...new Set((query.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu)||[]).filter(term=>!stop.has(term)))];
    const search=window.dungeonLibrarySearch,name=[module.display_name,module.name].join(' ');
    const details=[module.description,...(module.room_purposes||[]),search.outputTerms(module.output_artifacts)].join(' ');
    return terms.reduce((total,term)=>total+Number(search.matches(name,term))*4+Number(search.matches(details,term)),0);
  }
  async function find(goal,onSelect){
    const root=node('section');root.className='request-route-popup';
    const form=node('form'),label=node('label','Find a dungeon or module'),query=node('input');
    query.type='search';query.value=goal;query.maxLength=4096;query.setAttribute('aria-label','Find a dungeon or module');label.append(query);
    const submit=node('button','Find matches');submit.type='submit';form.append(label,submit);
    root.append(form,node('p','Search does not run anything. Your current local board changes are saved before opening a choice. Your request and attachments stay available for input review.'));
    const message=node('p'),results=node('div');message.setAttribute('role','status');results.className='request-route-results';root.append(message,results);
    let version=0,selecting=false;
    function choice(row,title,selection,current){
      row.append(button(title,async()=>{
        if(selecting||current!==version||!root.isConnected)return;
        selecting=true;for(const control of root.querySelectorAll('button,input'))control.disabled=true;
        message.textContent='Saving local changes and opening your choice…';
        try{
          await onSelect(selection,()=>root.isConnected&&current===version);
          if(root.isConnected)window.dungeonHUD.closeAll();
        }catch(error){message.textContent=error.message;}
        finally{selecting=false;for(const control of root.querySelectorAll('button,input'))control.disabled=false;}
      }));
    }
    async function search(){
      const text=query.value.trim();if(!text||selecting)return;
      const current=++version;submit.disabled=true;message.textContent='Finding matches…';results.replaceChildren();
      try{
        const [routed,library,saved]=await Promise.all([api('/api/prompt/route',{prompt:text}),api('/api/module-library'),api('/api/dungeon-map/boards')]);
        if(!root.isConnected||current!==version)return;
        const boards=routed.planning_required===false?(routed.matched_boards||[]).filter(board=>board.score>0):[];
        const names=new Map((saved.boards||[]).map(board=>[board.board_id,board.label]));
        if(boards.length)results.append(node('h3','Saved dungeon candidates'));
        for(const board of boards){
          const row=node('article');row.append(node('h4',names.get(board.board_id)||board.board_id),node('p',`${roomCount(board.room_count)} · relevance match, not a passing test report`));
          choice(row,'Open saved dungeon',{kind:'board',board_id:board.board_id,label:names.get(board.board_id)||board.board_id},current);results.append(row);
        }
        const modules=(library.items||[]).map(module=>({module,score:score(module,text)})).filter(item=>item.score>0)
          .sort((a,b)=>b.score-a.score||window.dungeonLibrarySearch.compare(a.module.display_name||a.module.name,b.module.display_name||b.module.name)).slice(0,8);
        if(modules.length)results.append(node('h3','Module suggestions · unverified'));
        for(const {module} of modules){
          const row=node('article'),name=module.display_name||module.name;
          row.append(node('h4',name),node('p',`${roomCount(module.room_count)} · ${(module.room_purposes||[]).join(', ')||'Purpose unspecified'}`));
          if(module.description)row.append(node('p',module.description.slice(0,240)));
          for(const output of (module.output_artifacts||[]).slice(0,2))row.append(node('p',window.dungeonLibrarySearch.outputSummary(output)));
          row.append(node('p','Review the actual inputs and existing checks, then Test. Search does not qualify this module.'));
          choice(row,'Open module on board',{kind:'module',module_id:module.module_id,label:name},current);results.append(row);
        }
        message.textContent=boards.length||modules.length?'Choose a candidate to review. No request is queued by searching or opening.':'No relevant saved dungeon or module found. Refine the search or build a workflow; an unrelated default board will not be selected.';
      }catch(error){if(root.isConnected&&current===version)message.textContent=error.message;}
      finally{if(current===version)submit.disabled=false;}
    }
    form.onsubmit=event=>{event.preventDefault();search();};window.dungeonHUD.showPopup('Find a dungeon',root);await search();
  }
  function requestSummary(root,request){
    const inputs=node('details');inputs.className='request-scout-inputs';inputs.append(node('summary','Request and inputs'));
    inputs.append(node('p',request.prompt),node('p',`Request: ${request.request_id}`),
      node('p',`Source dungeon: ${request.board_id} · version ${request.board_revision_id}`),node('p','Prompt → in/task.txt'));
    for(const [path,question] of Object.entries(request.research_inputs||{}))inputs.append(node('p',path+' · Researcher: '+question));
    for(const file of request.attachments||[])inputs.append(node('p',`${file.name} → ${request.attachment_bindings?.[file.name]||file.input_path||'Filename binding'} · ${file.bytes} bytes`));
    root.append(inputs);
  }
  function deliveryHeld(root,holds){
    root.replaceChildren(node('h3','Scout outputs held'));
    for(const hold of holds)root.append(node('p',String(hold)));
    root.append(node('p','No files are offered without the matching captured and verified Scout delivery receipt.'));
  }
  function scoutOutput(file){
    if(typeof file.path!=='string'||!file.path.startsWith('out/')||file.path.includes('\\')||file.path.split('/').some(part=>!part||part==='.'||part==='..')||
       !['terminal','intermediate'].includes(file.role)||typeof file.room_id!=='string'||!Number.isInteger(file.bytes)||file.bytes<0||
       !/^[a-f0-9]{64}$/.test(file.sha256)||!/^[a-f0-9]{64}$/.test(file.artifact_id)||typeof file.base64!=='string')throw Error('Invalid Scout artifact descriptor');
    const bytes=Uint8Array.from(atob(file.base64),character=>character.charCodeAt(0));
    if(bytes.length!==file.bytes)throw Error('Scout artifact byte count does not match its receipt');
    const row=node('article');row.className='request-scout-output';row.append(node('h4',file.path.split('/').pop()));
    const save=button('Save file',()=>{
      const url=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'})),link=node('a');link.href=url;link.download=file.path.split('/').pop();link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    });save.setAttribute('aria-label',`Save ${file.path}`);row.append(save);
    const preview=node('details');preview.append(node('summary','Preview'));preview.open=file.role==='terminal';
    try{
      const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);let display=text;
      try{display=JSON.stringify(JSON.parse(text),null,2);}catch{/* Non-JSON text stays verbatim. */}
      preview.append(node('pre',display));
    }
    catch{preview.append(node('p','Binary artifact · save the file to open it.'));}
    const identity=node('details');identity.append(node('summary','Artifact receipt'),node('p',`Path: ${file.path}`),node('p',`Room: ${file.room_id} · ${file.bytes} bytes`),node('p',`SHA-256: ${file.sha256}`),node('p',`Artifact ID: ${file.artifact_id}`));
    row.append(preview,identity);return row;
  }
  async function scoutOutputs(root,run,request){
    root.append(node('p','Checking retained Scout output delivery…'));
    try{
      const result=await api('/api/requests/'+request.request_id+'/results');if(!root.isConnected)return;
      if(result.run_id!==run.run_id||result.qualification!=='SCOUT_TEST_ONLY'||result.workflow_eligible!==false||result.evidence_kind!=='scout_execution')throw Error('Scout output receipt does not match this test run');
      if(result.ready!==true||result.state!=='CLEARED'||result.delivery_holds?.length){deliveryHeld(root,result.delivery_holds?.length?result.delivery_holds:['Scout delivery is not ready for this run.']);return;}
      if(!Array.isArray(result.files)||!result.files.length)throw Error('Scout delivery has no verified files');
      const rows=result.files.map(file=>({role:file.role,row:scoutOutput(file)}));
      root.replaceChildren();root.setAttribute('aria-label','Verified Scout outputs');
      const supporting=node('details');supporting.append(node('summary','Supporting artifacts'));
      for(const item of rows)(item.role==='terminal'?root:supporting).append(item.row);
      if(supporting.children.length>1)root.append(supporting);
    }catch(error){if(root.isConnected)deliveryHeld(root,['Could not verify Scout output delivery: '+error.message]);}
  }
  function nemesisReview(run){
    const plan=run.nemesis_plan;
    if(!plan)return null;
    const detail=node('details');detail.className='request-scout-path';
    const reviews=run.nemesis_reviews||[];
    detail.open=reviews.some(review=>!review.ok);
    detail.append(node('summary','Nemesis review'),node('p',plan.goal));
    for(const review of reviews){
      const row=node('article');row.className='request-route-trace';
      const stage=({handoff:'Room work and handoff',research:'Research evidence',goal:'Goal deliverables'})[review.stage]||review.stage;
      const roomName=run.rooms?.[review.room_id]?.label;
      row.append(node('strong',roomName?stage+' · '+roomName:stage),
        node('p',(review.ok?'Verified':'Held')+' · '+review.message));
      for(const lock of review.locks||[])row.append(node('p',lock.path+' · '+lock.purpose));
      if(review.work?.length){
        const work=node('details');work.append(node('summary','Show the work'),node('pre',JSON.stringify(review.work,null,2)));
        row.append(work);
      }
      if(review.sources?.length)row.append(node('p','Reviewed sources: '+review.sources.join(', ')));
      detail.append(row);
    }
    return detail;
  }
  async function showScout(run,request){
    const root=node('section');root.className='request-route-popup';
    const provenance=run.prepared_request;
    if(provenance?.source_request_id!==request.request_id||provenance.board_revision_id!==request.board_revision_id||run.board_id!==request.board_id||run.execution_purpose!=='test'||run.qualification!=='SCOUT_TEST_ONLY'||run.workflow_eligible!==false){
      root.append(node('p','This Scout receipt does not match the prepared Test request. No result is shown as qualified.'));window.dungeonHUD.showPopup('Pathfinder receipt held',root);return;
    }
    const lead=node('div');lead.className='request-scout-heading';lead.append(node('h3',run.status==='cleared'?'Your result':`Pathfinder · ${String(run.status||'unknown').replaceAll('_',' ')}`),node('span','Test only'));root.append(lead);
    const outputs=node('section');outputs.className='request-scout-outputs';root.append(outputs);
    root.append(node('p','Normal use still requires current canonical room smoke reports.'));
    requestSummary(root,request);
    const review=nemesisReview(run);if(review)root.append(review);
    const path=node('details');path.className='request-scout-path';path.open=run.status!=='cleared'||(run.trace||[]).some(event=>event.ok===false);
    path.append(node('summary','Room path'));
    for(const event of run.trace||[]){
      const row=node('article');row.className='request-route-trace';
      const room=run.rooms?.[event.room_id],label=room?.label||room?.source_room?.label||
        (event.action==='REQUEST_INFO'?(event.role==='researcher'?'Researcher':'Librarian'):
          String(event.action||'Observed event').replaceAll('_',' ').toLowerCase());
      const observed=event.ok===true?'Passed':event.ok===false?'Held':'Observed';
      row.append(node('strong',label),node('p',observed));
      if(event.action==='REQUEST_INFO'&&event.query)row.append(node('p',event.query));
      if(event.ok===false&&(event.message||event.reason)){
        let message=String(event.message||event.reason);
        for(const [id,source] of Object.entries(run.rooms||{}).sort((a,b)=>b[0].length-a[0].length))message=message.split(id).join(source.label||source.source_room?.label||'Room');
        message=message.replace(/\b(?:in|out)\/[A-Za-z0-9._/-]+/g,value=>value.split('/').pop()).replace(/\/(?:Volumes|Users|home|tmp|var|room)\/[^\s,;]+/g,value=>value.split('/').pop()).replace(/\b[a-f0-9]{64}\b/g,'recorded digest');
        row.append(node('p',message));
      }
      path.append(row);
    }
    root.append(path);
    const receipt=node('details');receipt.append(node('summary','Technical run receipt'),node('pre',JSON.stringify(run,null,2)));root.append(receipt);
    window.dungeonHUD.showPopup('Pathfinder exploration',root);
    if(run.status==='cleared')await scoutOutputs(outputs,run,request);
    else outputs.append(node('p','The run did not clear its checks. Review the room path, correct the inputs or room setup, then prepare another Pathfinder Test.'));
  }
  let progressView=null;
  function showScoutProgress(progress,request,open=true){
    if(progress.request_id!==request.request_id||progress.board_id!==request.board_id||progress.board_revision_id!==request.board_revision_id)throw Error('Scout progress belongs to another prepared request.');
    let root=progressView?.requestId===request.request_id?progressView.root:null;
    if(!open&&(!root?.isConnected||document.querySelector('.hud-overlay')?.hidden))return false;
    if(!root||!root.isConnected){root=node('section');root.className='request-route-popup';progressView={requestId:request.request_id,root};}
    root.replaceChildren();
    const run=progress.run,phase=String(run?.progress_phase||progress.scout_state||'starting').replaceAll('_',' ');
    root.append(node('h3',progress.active?'Pathfinder is working':'Pathfinder '+phase),node('p',phase),node('p','Test-only exploration · original room and exit checks remain authoritative.'));
    if(run){
      for(const [id,room] of Object.entries(run.rooms||{})){
        const events=(run.trace||[]).filter(event=>event.room_id===id&&event.action==='ENTER_ROOM');
        const last=events.at(-1),state=progress.active&&run.active_room_id===id?'Running now':(run.completed_rooms||[]).includes(id)?'Checks passed':last?.ok===false?'Held · retry may follow':'Waiting';
        const row=node('article');row.append(node('strong',room.label||id),node('p',state));root.append(row);
      }
      const trace=node('details');trace.append(node('summary','Observed progress'),node('pre',JSON.stringify(run.trace||[],null,2)));root.append(trace);
    }
    if(progress.error)root.append(node('p','Execution held: '+progress.error));
    if(progress.scout_state==='INTERRUPTED')root.append(node('p','The prior process stopped before a terminal receipt. This attempt will not restart automatically; retain it and prepare a new request to try again.'));
    requestSummary(root,request);
    if(open)window.dungeonHUD.showPopup('Pathfinder live progress',root);
    return root.isConnected;
  }
  function showScoutHeld(message,request,onTest,onReview){
    const root=node('section');root.className='request-route-popup';
    root.append(node('h3','Pathfinder held'),node('p',message),node('p','Scout currently requires an unblocked prepared Test request without levels or scoped aliases. The canonical Test runner retains support for those boundaries.'));
    requestSummary(root,request);
    root.append(button('Review request inputs',()=>onReview?onReview():window.dungeonHUD.closeAll()),button('Prepare canonical Test instead',async()=>{window.dungeonHUD.closeAll();await onTest();}));
    window.dungeonHUD.showPopup('Pathfinder held',root);
  }
  window.dungeonRequestRoutes={find,showScout,showScoutHeld,showScoutProgress};
})();
