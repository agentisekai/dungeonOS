'use strict';
(function(){
  const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text)n.textContent=text;return n;};
  const button=(text,action)=>{const b=el('button','',text);b.type='button';b.onclick=action;return b;};
  async function api(path,data){const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});const value=await r.json();if(!r.ok)throw Error(value.error||'Request failed');return value;}
  const panel=el('section','request-desk'),head=el('div','request-desk-head');panel.setAttribute('aria-label','Dungeon request');
  const heading=el('span','','Your request'),minimize=button('−',()=>{panel.classList.toggle('collapsed');minimize.textContent=panel.classList.contains('collapsed')?'+':'−';});minimize.setAttribute('aria-label','Expand or collapse request');head.append(heading,minimize);
  const body=el('div','request-desk-body'),prompt=el('textarea');prompt.id='request-prompt';prompt.placeholder='What should this dungeon do?';prompt.setAttribute('aria-label','Request for this dungeon');prompt.maxLength=4096;body.append(prompt);
  const actionLabel=el('label','request-action-label','Next action'),action=el('select');action.id='request-action';actionLabel.htmlFor=action.id;action.setAttribute('aria-label','Request action');
  for(const [value,label] of [['use','Crawl'],['find','Find dungeon'],['pathfinder','Pathfinder · Test exploration']]){const option=el('option','',label);option.value=value;action.append(option);}
  const privacyLabel=el('label','request-action-label','Run privacy'),privacy=el('select');privacy.id='request-privacy';privacyLabel.htmlFor=privacy.id;privacy.setAttribute('aria-label','Run privacy');
  for(const [value,label] of [['open','Outside AI allowed'],['local-only','Local only (privacy mode)'],['sanitized-external','Sanitized external AI']]){const option=el('option','',label);option.value=value;option.disabled=value==='sanitized-external';privacy.append(option);}privacy.value='open';
  let projectPrivacy='open';
  const choices=el('div'),actionChoice=el('div'),privacyChoice=el('div');choices.style.display='grid';choices.style.gridTemplateColumns='minmax(0,1fr) minmax(0,1fr)';choices.style.gap='8px';
  for(const select of [action,privacy]){select.style.width='100%';select.style.minWidth='0';select.style.minHeight='32px';select.style.fontSize='12px';}
  actionChoice.append(actionLabel,action);privacyChoice.append(privacyLabel,privacy);choices.append(actionChoice,privacyChoice);
  let externalPrivacyAvailable=false,privacyDetails='Privacy availability is loading. Local only is the default.';
  const actionNote=el('p','request-action-note'),privacyNote=el('p','request-action-note'),privacySummary=el('span','','Local execution · checking external AI');
  const privacyInfo=button('Details',()=>{const detail=el('div');detail.append(el('p','',privacyDetails));window.dungeonHUD.showPopup('Run privacy',detail);});privacyInfo.style.fontSize='11px';privacyInfo.style.minHeight='20px';privacyInfo.style.padding='0 5px';
  privacyNote.style.display='flex';privacyNote.style.alignItems='center';privacyNote.style.justifyContent='space-between';privacyNote.style.gap='6px';privacyNote.append(privacySummary,privacyInfo);privacySummary.id='request-privacy-note';privacy.setAttribute('aria-describedby',privacySummary.id);body.append(choices,actionNote,privacyNote);
  const files=el('input');files.type='file';files.multiple=true;files.hidden=true;files.id='request-attachments';files.setAttribute('aria-label','Attach input files');
  const attachmentList=el('div','request-files'),controls=el('div','request-controls');
  const formInputs=button('Fill form',()=>openModuleForm());formInputs.hidden=true;
  const attach=button('＋ Attach',()=>files.click()),test=button('Test',()=>start('test')),use=button('Crawl',()=>action.value==='find'?findDungeon():start(action.value));use.className='request-use';controls.append(attach,formInputs,test,use);body.append(files,attachmentList,controls);
  const status=button('Fox picks the dungeon for your message and files.',()=>showStatus());status.className='request-status';status.id='request-status';
  panel.append(head,body,status);document.body.append(panel);
  let active=null,job=null,pollTimer=null,states={},requestError=null,retainedRequestId=null,retainedFiles=[],attachmentBindings={},bindingContext=null,locked=false,inputVersion=0,preparedVersion=null,scoutResult=null,scoutProgress=null,scoutPollTimer=null,observedBoard=null,pendingRestore=null;
  const saved=localStorage.getItem('dungeon-active-request');let restoring=Boolean(saved),restoreFailure=null,restoreAttempt=0;
  const restoreRecovery=el('section','request-restore-recovery');restoreRecovery.hidden=true;body.append(restoreRecovery);
  let inputValues={};
  function openModuleForm(continueMode=null){
    const board=window.dungeonBoardEditor?.getMap(),pinned=bindingBoard();if(!board?.intake_fields?.length)return;
    window.openDungeonModuleForm({board,values:inputValues,onApply:values=>{
      if(!sameBindingBoard(pinned)){status.textContent='The dungeon changed. Open the form for its current version.';return;}
      inputValues=values;markInputsChanged();window.dungeonHUD.closeAll();
      if(!prompt.value.trim())prompt.value='Run this module using the supplied structured inputs.';
      status.textContent='Module inputs ready · choose Test or Use.';
      if(continueMode)start(continueMode);
    }});
  }
  function bindingBoard(){const map=window.dungeonBoardEditor?.getMap();return {board_id:map?.dungeon_id,board_revision_id:map?.revision_id};}
  function sameBindingBoard(value){const current=bindingBoard();return value?.board_id===current.board_id&&value?.board_revision_id===current.board_revision_id;}
  function inputChoice(file,saved){
    const row=el('label','request-file-binding');row.style.display='grid';row.style.maxWidth='100%';row.append(el('span','',`${file.name} · ${saved?'saved':Math.ceil(file.size/1024)+' KB'}`));
    const select=el('select');select.style.maxWidth='100%';select.setAttribute('aria-label',`Send ${file.name} to input`);
    const automatic=el('option','','Match by filename');automatic.value='';select.append(automatic);
    for(const path of window.dungeonBoardEditor?.getMap()?.run_readiness?.input_slots||[]){
      if(path==='in/task.txt')continue;const option=el('option','',`Send to ${path}`);option.value=path;select.append(option);
    }
    const current=bindingBoard();
    if(!current.board_id||!current.board_revision_id){
      const stored=attachmentBindings[file.name];if(stored){const pending=el('option','',`Saved input ${stored} · loading dungeon`);pending.value=stored;select.append(pending);}
      select.dataset.waitingForBoard='1';select.disabled=true;
    }
    select.disabled=locked||select.dataset.waitingForBoard==='1';
    select.value=attachmentBindings[file.name]||'';
    select.onchange=()=>{bindingContext=bindingBoard();if(select.value)attachmentBindings[file.name]=select.value;else delete attachmentBindings[file.name];markInputsChanged();};
    row.append(select);return row;
  }
  function renderFiles(){
    const current=bindingBoard();
    if(current.board_id&&current.board_revision_id){if(bindingContext&&!sameBindingBoard(bindingContext)){const hadBindings=Object.keys(attachmentBindings).length;attachmentBindings={};if(hadBindings)status.textContent='Dungeon changed · choose attachment inputs again. Your prompt and files are retained.';}bindingContext=current;}
    attachmentList.replaceChildren();const replacements=new Set([...files.files].map(f=>f.name));
    const names=new Set([...retainedFiles,...files.files].map(file=>file.name));attachmentBindings=Object.fromEntries(Object.entries(attachmentBindings).filter(([name])=>names.has(name)));
    for(const file of retainedFiles)if(!replacements.has(file.name))attachmentList.append(inputChoice(file,true));
    for(const file of files.files)attachmentList.append(inputChoice(file,false));
    if(retainedFiles.length||files.files.length){
      attachmentList.append(el('p','','Choose an input when the attachment name differs. Your prompt uses in/task.txt; examples are guidance only.'));
      const clear=button('Clear attachments',()=>{files.value='';retainedFiles=[];retainedRequestId=null;attachmentBindings={};markInputsChanged();renderFiles();});clear.disabled=locked;attachmentList.append(clear);
    }
  }
  function markInputsChanged(){inputVersion++;pendingRestore=null;scoutResult=null;scoutProgress=null;requestError=null;if(active&&!locked)status.textContent='Request inputs changed · prepare again before running. Previous receipts belong to the saved request.';}
  function hydrateRestoredRequest(){
    const pending=pendingRestore;if(!pending)return;
    if(active?.request_id!==pending.request_id||inputVersion!==pending.version||prompt.value!==pending.prompt||files.files.length){pendingRestore=null;return;}
    const current=bindingBoard();if(!current.board_id||!current.board_revision_id)return;
    pendingRestore=null;
    if(sameBindingBoard(pending)){preparedVersion=inputVersion;if(scoutResult)status.textContent='Saved Pathfinder Test · view receipt';}
    else{preparedVersion=null;status.textContent='Saved request belongs to a different dungeon version · review current inputs.';}
  }
  prompt.addEventListener('input',markInputsChanged);
  function updatePrivacyNote(){privacySummary.textContent=privacy.value==='open'?'Outside AI allowed for this project':privacy.value==='sanitized-external'?(externalPrivacyAvailable?'External mode requires sanitization':'Saved external mode · unavailable'):'Local only · data stays on your machines';}
  privacy.onchange=()=>{markInputsChanged();updatePrivacyNote();};
  const loadPrivacy=()=>api('/api/run-privacy').then(value=>{
    externalPrivacyAvailable=value.modes?.find(mode=>mode.id==='sanitized-external')?.available===true;
    privacy.querySelector('option[value="sanitized-external"]').disabled=!externalPrivacyAvailable;
    privacy.querySelector('option[value="open"]').disabled=value.private===true;
    projectPrivacy=value.default||'local-only';if(!active)privacy.value=projectPrivacy;
    privacyDetails=String(value.note||(externalPrivacyAvailable?'External mode sanitizes supported data before sending.':'Sanitized external AI is unavailable.')).slice(0,2048);updatePrivacyNote();
    return value;
  }).catch(()=>{privacyDetails='Privacy availability could not be loaded. Local only remains available; reload to retry.';updatePrivacyNote();});
  loadPrivacy();
  files.onchange=()=>{markInputsChanged();renderFiles();};
  function updateAction(){
    test.hidden=action.value!=='use';use.textContent=({use:'Crawl',find:'Find dungeon',pathfinder:'Pathfinder'})[action.value];
    actionNote.textContent=({use:'Uses the current dungeon. Current room reports and gates are required.',find:'Find candidates without running or replacing anything until you choose.',pathfinder:'Explores the current dungeon with these actual inputs. Test only; no normal-use qualification.'})[action.value];
  }
  action.onchange=updateAction;updateAction();
  const readFile=file=>new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve({name:file.name,base64:String(reader.result).split(',')[1]});reader.onerror=()=>reject(Error('Could not read '+file.name));reader.readAsDataURL(file);});
  function lock(value){
    locked=value;test.disabled=value;use.disabled=value;attach.disabled=value;prompt.disabled=value;files.disabled=value;action.disabled=value;privacy.disabled=value;
    for(const control of attachmentList.querySelectorAll('select,button'))control.disabled=value||control.dataset.waitingForBoard==='1';
  }
  function focusInputs(){window.dungeonHUD.closeAll();panel.classList.remove('collapsed');minimize.textContent='−';renderFiles();prompt.focus();}
  window.dungeonRequestDesk={
    refreshPrivacy(){return loadPrivacy();},
    focusPathfinder(goal,board){
      if(locked||restoring||restoreFailure)throw Error('Finish or restore the current request before preparing Pathfinder.');
      if(!sameBindingBoard({board_id:board.dungeon_id,board_revision_id:board.revision_id}))throw Error('The dungeon changed. Route the current goal again.');
      if(prompt.value!==goal){prompt.value=goal;markInputsChanged();}
      action.value='pathfinder';updateAction();focusInputs();
      status.textContent='Review the prompt and required files, then choose Pathfinder.';
    },
    async loadStarter(starter){
      if(locked||restoring||(active?.job_id&&(!job||['QUEUED','RUNNING','PAUSE_REQUESTED','PAUSED'].includes(job.status)))||((active?.scout_state||active?.scout_run_id)&&(!scoutProgress||scoutProgress.active)))throw Error('Wait for the current request to finish or restore before opening a starter.');
      if(!bindingBoard().board_revision_id)throw Error('Wait for your current dungeon to load.');
      const transfer=new DataTransfer();
      transfer.items.add(new File([starter.attachment.content],starter.attachment.name,{type:'application/json'}));
      markInputsChanged();lock(true);
      try{
        await window.dungeonBoardEditor.persist();
        const board=JSON.parse(JSON.stringify(starter.board));
        board.dungeon_id='starter_'+crypto.randomUUID().replaceAll('-','');
        const saved=await api('/api/dungeon-map',board);
        await window.dungeonBoardEditor.replace(saved);
        clearTimeout(pollTimer);clearTimeout(scoutPollTimer);
        active=null;job=null;states={};preparedVersion=null;retainedFiles=[];retainedRequestId=null;
        localStorage.removeItem('dungeon-active-request');
        prompt.value=starter.prompt;files.files=transfer.files;privacy.value=projectPrivacy;updatePrivacyNote();
        attachmentBindings={[starter.attachment.name]:starter.attachment.input};bindingContext=bindingBoard();
        action.value='use';updateAction();renderFiles();paintStates();focusInputs();
        status.textContent='Sample input ready · choose Test, then open the checked JSON result. Nothing has run yet.';
      }finally{lock(false);}
    },
  };
  async function findDungeon(){
    if(!prompt.value.trim()){prompt.focus();return;}
    const version=inputVersion;
    await window.dungeonRequestRoutes.find(prompt.value,async(choice,isCurrent)=>{
      if(locked)throw Error('Wait for the current request operation before opening another dungeon.');
      if(version!==inputVersion||!isCurrent())throw Error('Your request inputs changed. Find again using the current prompt and files.');
      lock(true);
      try{
        await window.dungeonBoardEditor.persist();
        if(!isCurrent())return;
        if(choice.kind==='board'){
          const board=await api('/api/dungeon-map/open',{board_id:choice.board_id});await window.dungeonBoardEditor.replace(board);
        }else if(choice.kind==='module')await window.dungeonBoardEditor.loadModule(choice.module_id);
        else throw Error('Unknown dungeon choice');
        action.value='use';updateAction();renderFiles();panel.classList.remove('collapsed');minimize.textContent='−';
        status.textContent=`Opened ${choice.label}. Prompt and files retained · review input bindings, then Test or Use.`;
      }finally{lock(false);}
    });
  }
  async function prepareRequest(mode){
    const selectedBindings={...attachmentBindings},selectedContext=bindingContext;
    await window.dungeonBoardEditor.persist();
    if(Object.keys(selectedBindings).length&&!sameBindingBoard(selectedContext)){renderFiles();throw Error('The dungeon changed. Choose the attachment inputs again; your prompt and files are retained.');}
    const pinned=bindingBoard(),version=inputVersion,text=prompt.value,privacyMode=privacy.value;
    if(!pinned.board_id||!pinned.board_revision_id)throw Error('Wait for the current dungeon and revision to load before preparing inputs.');
    if(files.files.length>12||[...files.files].some(file=>file.size>1048576))throw Error('Attach at most 12 files, up to 1 MiB each.');
    const attachments=await Promise.all([...files.files].map(readFile));
    if(version!==inputVersion||text!==prompt.value||!sameBindingBoard(pinned))throw Error('The request or dungeon changed while reading inputs. Review and prepare again.');
    const record=await api('/api/requests/prepare',{prompt:text,attachments,mode:mode==='pathfinder'?'test':mode,
      reuse_request_id:retainedFiles.length?retainedRequestId:null,attachment_bindings:selectedBindings,input_values:inputValues,privacy_mode:privacyMode,pathfinder:mode==='pathfinder',...pinned});
    if(version!==inputVersion||text!==prompt.value||record.board_id!==pinned.board_id||record.board_revision_id!==pinned.board_revision_id||!sameBindingBoard(pinned))throw Error('The dungeon changed during preparation. Your prompt and files are retained; prepare again.');
    active=record;job=null;states={};scoutResult=null;scoutProgress=null;clearTimeout(scoutPollTimer);clearTimeout(pollTimer);preparedVersion=inputVersion;
    attachmentBindings=record.attachment_bindings||{};bindingContext={board_id:record.board_id,board_revision_id:record.board_revision_id};
    retainedRequestId=record.request_id;retainedFiles=record.attachments||[];files.value='';renderFiles();
    localStorage.setItem('dungeon-active-request',record.request_id);return record;
  }
  async function runCanonical(record){
    active=await api('/api/requests/run',{request_id:record.request_id});
    if(active.job_id){panel.classList.add('collapsed');minimize.textContent='+';status.textContent='Queued · waiting for runner';await poll();}
    else{status.textContent='Needs configuration · view next steps';showStatus();}
  }
  async function runScout(record){
    status.textContent='Pathfinder Test exploration · actual prepared inputs and unchanged gates…';
    try{
      const executors=Object.values(record.room_runtime_identities||{});
      const native=executors.length>0&&executors.every(runtime=>runtime?.executor?.kind==='station');
      const research=Object.keys(record.research_inputs||{}).length;
      const maxSteps=native?Math.min(24,Math.max(12,executors.length+research+1)):12;
      scoutProgress=await api('/api/requests/scout/start',{request_id:record.request_id,max_steps:maxSteps});
      window.dungeonRequestRoutes.showScoutProgress(scoutProgress,record);
      await pollScout(record);
    }catch(error){
      try{
        const retained=await api('/api/requests/'+record.request_id+'/scout');
        if(active===record&&retained.scout_state){scoutProgress=retained;window.dungeonRequestRoutes.showScoutProgress(retained,record);await pollScout(record);return;}
      }catch{/* A failed lookup does not authorize another admission. Reload resumes the retained request. */}
      requestError=error.message;status.textContent='Pathfinder held · '+error.message;
      window.dungeonRequestRoutes.showScoutHeld(error.message,record,()=>{
        if(!sameBindingBoard(record)){status.textContent='The dungeon changed. Review inputs before preparing another Test.';focusInputs();return;}
        return start('test');
      },focusInputs);
    }
  }
  async function pollScout(request=active){
    clearTimeout(scoutPollTimer);if(!request||active!==request)return;
    try{
      const progress=await api('/api/requests/'+request.request_id+'/scout');
      if(active!==request)return;
      if(progress.request_id!==request.request_id||progress.board_id!==request.board_id||progress.board_revision_id!==request.board_revision_id)throw Error('Scout progress custody changed.');
      scoutProgress=progress;request.scout_state=progress.scout_state;request.scout_run_id=progress.run_id;
      if(progress.run){
        scoutResult=progress.run;states={};
        for(const id of progress.run.completed_rooms||[])states[id]='passed';
        for(const event of progress.run.trace||[])if(event.room_id&&event.action==='ENTER_ROOM'&&event.ok===false&&!states[event.room_id])states[event.room_id]='retry';
        if(progress.run.active_room_id)states[progress.run.active_room_id]='running';paintStates();
      }
      const viewed=window.dungeonRequestRoutes.showScoutProgress(progress,request,false);
      status.textContent=progress.active?'Pathfinder · '+String(progress.run?.progress_phase||'starting').replaceAll('_',' ')+' · view progress':progress.scout_state==='RECORDED'?'Pathfinder Test · '+String(progress.run?.status||'recorded').replaceAll('_',' ')+' · view result':'Pathfinder '+String(progress.scout_state||'held').toLowerCase()+' · view receipt';
      lock(progress.active);
      if(progress.active)scoutPollTimer=setTimeout(()=>pollScout(request),1000);
      else if(progress.scout_state==='RECORDED'&&progress.run&&viewed)await window.dungeonRequestRoutes.showScout(progress.run,request);
    }catch(error){
      if(active!==request)return;
      status.textContent='Scout progress connection interrupted · retrying';scoutPollTimer=setTimeout(()=>pollScout(request),3000);
    }
  }
  async function start(mode){
    if(locked)return;
    if(!prompt.value.trim()){prompt.focus();return;}
    lock(true);requestError=null;status.textContent='Preparing actual inputs and checking this dungeon…';
    try{
      const record=await prepareRequest(mode);
      if(record.state==='NEEDS_INPUT'){status.textContent='A few module inputs are missing';openModuleForm(mode);}
      else if(record.state==='NEEDS_CONFIGURATION'){
        status.textContent=record.missing_inputs?.length?'Missing input files · view required paths':'Needs configuration · view next steps';
        showStatus();
      }
      else if(mode==='pathfinder')await runScout(record);
      else await runCanonical(record);
    }catch(error){requestError=error.message;status.textContent=error.message;}
    finally{if(!scoutProgress?.active&&(!active?.job_id||(job&&!['QUEUED','RUNNING','PAUSE_REQUESTED'].includes(job.status))))lock(false);}
  }
  function paintStates(){
    for(const node of document.querySelectorAll('.board-node')){
      const map=window.dungeonBoardEditor.getMap(),same=active&&active.board_id===map?.dungeon_id&&active.board_revision_id===map?.revision_id;
      const state=same?states[node.dataset.roomId]:null;for(const kind of ['running','checking','passed','failed','retry'])node.classList.toggle('run-'+kind,state===kind);
      let label=node.querySelector('.board-live-state');if(!label){label=document.createElementNS('http://www.w3.org/2000/svg','text');label.setAttribute('class','board-live-state');label.setAttribute('x',node.classList.contains('board-gate')?'120':'12');label.setAttribute('y',node.classList.contains('board-gate')?'70':'44');if(node.classList.contains('board-gate'))label.setAttribute('text-anchor','middle');node.append(label);}
      label.textContent=state?({running:'Running',checking:'Checking evidence',passed:'Passed',failed:'Failed',retry:'Retrying'})[state]:'';
      for(const old of node.querySelectorAll('.board-meta'))if(old.getAttribute('y')==='44')old.classList.toggle('run-status-replaced',Boolean(state));
    }
  }
  async function poll(){
    clearTimeout(pollTimer);if(!active?.job_id)return;
    const request=active;
    try{
      const observed=await api('/api/jobs/'+request.job_id);if(active!==request)return;job=observed;states={};
      for(const event of job.events){
        const room=active.board_room_map?.[event.room_id]||event.room_id;if(!room)continue;
        const state=({room_attempt_started:'running',model_completed:'checking',station_completed:'checking',escalation_retry:'retry',blocked:'failed'})[event.event];
        if(state)states[room]=state;
        if(event.event==='gate_completed')states[room]=event.exit_code===0?'checking':'failed';
        if(event.event==='room_attempt_completed')states[room]=event.cleared?'passed':'failed';
      }
      paintStates();document.dispatchEvent(new CustomEvent('dungeon-run-updated',{detail:{request:active,job,states}}));const cleared=(job.summary?.results||[]).filter(r=>r.cleared).length,total=Object.keys(active.board_room_map||{}).length;
      status.textContent=`${job.status.replaceAll('_',' ')} · ${cleared}/${total} steps · view run`;
      const running=['QUEUED','RUNNING','PAUSE_REQUESTED'].includes(job.status);lock(running);
      if(running)pollTimer=setTimeout(poll,1500);
      else if(!request.reportsRefreshed&&window.refreshDungeonRoomReports){request.reportsRefreshed=true;window.refreshDungeonRoomReports().catch(()=>{});}
      if(job.status==='CLEARED')status.textContent=`Cleared · ${cleared} steps · open outputs`;
    }catch(error){if(active!==request)return;status.textContent='Run connection interrupted · retrying';pollTimer=setTimeout(poll,3000);}
  }
  async function outputs(body){
    const result=await api('/api/requests/'+active.request_id+'/results');
    if(!result.ready)return;
    body.append(el('h3','','Verified run outputs'));
    const supporting=el('details');supporting.append(el('summary','','Supporting artifacts'));
    for(const file of [...result.files].sort((a,b)=>Number(b.role==='terminal')-Number(a.role==='terminal'))){
      const row=el('div','request-output');row.append(el('p','',`${file.path} · ${file.bytes} bytes`));
      const bytes=Uint8Array.from(atob(file.base64),c=>c.charCodeAt(0));
      row.append(button('Save file',()=>{const url=URL.createObjectURL(new Blob([bytes]));const link=el('a');link.href=url;link.download=file.path.split('/').pop();link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}));
      const preview=el('details','request-preview');preview.append(el('summary','','Preview'));try{const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);preview.append(el('pre','',text));preview.open=file.role==='terminal';}catch{preview.append(el('p','','Save this binary file to open it.'));}row.append(preview);
      if(file.role==='intermediate')supporting.append(row);else body.append(row);
    }
    if(supporting.children.length>1)body.append(supporting);
    if(result.room_reports?.length&&window.refreshDungeonRoomReports){
      try{await window.refreshDungeonRoomReports();}
      catch{body.append(el('p','','Current smoke-test status could not be refreshed. The verified files remain available.'));}
    }
  }
  async function nextRoomActions(body){
    const request=active;let map=window.dungeonBoardEditor.getMap();
    if(request.board_id!==map?.dungeon_id||request.board_revision_id!==map?.revision_id){
      body.append(el('p','','The dungeon changed after this request was prepared. Review the current inputs and prepare it again.'));return;
    }
    body.append(el('p','','Checking the current room reports…'));
    let qualification=request.normal_use_readiness;
    try{if(window.refreshDungeonRoomReports)qualification=await window.refreshDungeonRoomReports();}catch(error){/* Saved holds remain actionable if the current status lookup is unavailable. */}
    body.replaceChildren();map=window.dungeonBoardEditor.getMap();
    if(active!==request||request.board_id!==map?.dungeon_id||request.board_revision_id!==map?.revision_id){body.append(el('p','','The request or dungeon changed. Review the current inputs before continuing.'));return;}
    const setup=new Map((map.run_readiness?.issues||[]).filter(issue=>issue.room_id).map(issue=>[issue.room_id,issue]));
    const tests=new Map((qualification?.rooms||[]).filter(room=>room.state!=='SMOKE_PASSED').map(room=>[room.room_id,room]));
    const actions=el('div','request-next-rooms'),cards=[];
    for(const room of map.rooms){
      if(!setup.has(room.id)&&!tests.has(room.id))continue;
      const row=el('article','doctor-fact');row.append(el('strong','',room.label||room.id));
      if(setup.has(room.id)){
        row.append(el('p','','Shape this room\'s job and deliverable before testing it.'),button('Walk me through this room',()=>window.openDungeonRoomWorkshop(room.id)));
      }else{
        row.append(el('p','','This version needs a passing smoke-test report before normal use.'),button('Test this room',()=>window.openDungeonRoomTester(room.id,{prompt:request.prompt,reuse_request_id:request.request_id})));
      }
      cards.push(row);
    }
    for(const issue of map.run_readiness?.issues||[])if(issue.level_id){
      const row=el('article','doctor-fact');row.append(el('strong','',issue.label),button('Open level setup',()=>window.openDungeonLevel(issue.level_id)));cards.push(row);
    }
    if(cards.length){actions.append(cards[0]);if(cards.length>1){const others=el('details');others.append(el('summary','',`Other rooms or levels needing attention · ${cards.length-1}`));for(const card of cards.slice(1))others.append(card);actions.append(others);}}
    if(actions.children.length){body.append(el('h3','','Choose the next room'),actions);}
    else body.append(el('p','',qualification?.state==='SMOKE_READY'?'The room reports are current. Review the saved inputs and prepare the request again to recheck its remaining requirements.':'Review the held input or execution requirement, then prepare the current request again.'),button('Review request inputs',()=>{window.dungeonHUD.closeAll();panel.classList.remove('collapsed');minimize.textContent='−';prompt.focus();}));
  }
  function showStatus(){
    if(restoreFailure){const detail=el('div');restoreActions(detail);window.dungeonHUD.showPopup('Restore saved request',detail);return;}
    if(scoutProgress&&active&&scoutProgress.request_id===active.request_id&&(scoutProgress.active||scoutProgress.scout_state!=='RECORDED')){window.dungeonRequestRoutes.showScoutProgress(scoutProgress,active);return;}
    if(scoutResult&&active&&preparedVersion===inputVersion){window.dungeonRequestRoutes.showScout(scoutResult,active);return;}
    const body=el('div','request-details');
    if(requestError)body.append(el('p','',requestError));
    if(pendingRestore)body.append(el('p','','Waiting for the exact saved dungeon and revision to finish loading. Your restored prompt, files and bindings are retained.'));
    if(active&&!pendingRestore&&preparedVersion!==inputVersion)body.append(el('p','','Your inputs or selected dungeon changed. Receipts below describe the previous saved request; prepare the current inputs before running.'));
    if(!active){body.append(el('p','','Enter a prompt and attach the input files this dungeon declares. Test and Use both run the same configured gates.'));}
    else{
      if(active.state==='NEEDS_INPUT')body.append(button('Fill missing module inputs',()=>openModuleForm()));
      body.append(el('p','',active.prompt.length>240?active.prompt.slice(0,237)+'…':active.prompt));
      if(active.blockers?.length){
        if(active.missing_inputs?.length)body.append(
          el('p','','Supply required input files: '+active.missing_inputs.join(', ')),
          button('Review request inputs',focusInputs));
        if(active.attachments?.length)body.append(button('Choose attachment inputs',()=>{window.dungeonHUD.closeAll();panel.classList.remove('collapsed');minimize.textContent='−';renderFiles();attachmentList.querySelector('select')?.focus();}));
        const next=el('section');body.append(next);nextRoomActions(next);
        const held=el('details');held.append(el('summary','',`Why this prepared request was held · ${active.blockers.length} findings`));for(const blocker of active.blockers)held.append(el('p','',blocker));body.append(held);
      }
      if(job){body.append(el('p','',job.status==='CLEARED'?'All configured room checks passed.':`Runner state: ${job.status}`));if(job.status==='RUNNING'||job.status==='QUEUED')body.append(button('Pause at checkpoint',async()=>{try{await api('/api/pause',{job_id:active.job_id});await poll();}catch(e){status.textContent=e.message;}}));if(job.status==='PAUSED')body.append(button('Resume',async()=>{try{await api('/api/resume',{job_id:active.job_id});await poll();}catch(e){status.textContent=e.message;}}));const trace=el('details');trace.append(el('summary','','Execution receipts'));trace.append(el('pre','',JSON.stringify(job.events,null,2)));body.append(trace);if(job.status==='CLEARED')outputs(body).catch(error=>body.append(el('p','',error.message)));}
    }
    const retained=el('details');retained.append(el('summary','','Previous request references'));
    try{
      const refs=JSON.parse(localStorage.getItem('dungeon-retained-request-refs')||'[]');
      for(const reference of Array.isArray(refs)?refs:[]){
        if(typeof reference!=='string')continue;
        const row=el('p');row.append(el('code','',reference));
        if(/^req_[a-f0-9]{12}$/.test(reference)){const link=el('a','','View saved record');link.href='/api/requests/'+reference;link.target='_blank';link.rel='noopener';row.append(document.createTextNode(' · '),link);}
        retained.append(row);
      }
    }catch{retained.append(el('p','','Saved references are unavailable in this browser.'));}
    if(retained.children.length>1)body.append(retained);
    window.dungeonHUD.showPopup(active?.blockers?.length?'Request needs configuration':'Dungeon request',body);
  }
  document.querySelector('.hud-run').onclick=()=>{panel.classList.remove('collapsed');minimize.textContent='−';prompt.focus();};
  document.addEventListener('dungeon-board-updated',()=>{
    const current=bindingBoard(),changed=observedBoard?(observedBoard.board_id!==current.board_id||observedBoard.board_revision_id!==current.board_revision_id):(active&&!sameBindingBoard(active));
    if(changed){inputValues={};markInputsChanged();}observedBoard=current;
    formInputs.hidden=!(window.dungeonBoardEditor?.getMap()?.intake_fields||[]).length;
    if(active&&active.board_id!==current.board_id)states={};hydrateRestoredRequest();renderFiles();paintStates();
  });
  function restoreActions(target){
    target.replaceChildren(el('p','','The saved request could not be reached. Retry it, or start a separate request. The saved work will not be stopped or rerun.'));
    target.append(el('code','',restoreFailure),button('Retry saved request',()=>{window.dungeonHUD.closeAll();restoreRequest(restoreFailure);}),button('Start separate request',startSeparateRequest));
  }
  function startSeparateRequest(){
    if(restoring||!restoreFailure)return;
    try{
      const refs=JSON.parse(localStorage.getItem('dungeon-retained-request-refs')||'[]');
      if(!Array.isArray(refs)||refs.some(ref=>typeof ref!=='string'))throw Error('Saved request references could not be retained. Retry restoration.');
      if(!refs.includes(restoreFailure))refs.push(restoreFailure);
      localStorage.setItem('dungeon-retained-request-refs',JSON.stringify(refs));
      localStorage.removeItem('dungeon-active-request');
    }catch(error){status.textContent=error.message;return;}
    ++restoreAttempt;restoreFailure=null;restoreRecovery.hidden=true;
    clearTimeout(pollTimer);clearTimeout(scoutPollTimer);
    active=null;job=null;states={};pendingRestore=null;scoutResult=null;scoutProgress=null;requestError=null;
    retainedRequestId=null;retainedFiles=[];attachmentBindings={};bindingContext=null;inputValues={};preparedVersion=null;
    prompt.value='';files.value='';privacy.value=projectPrivacy;action.value='use';markInputsChanged();updatePrivacyNote();updateAction();renderFiles();paintStates();lock(false);focusInputs();
    status.textContent='Separate request ready · the previous request reference is retained in this browser. Nothing new has run.';
  }
  async function restoreRequest(reference){
    const attempt=++restoreAttempt;restoring=true;restoreFailure=null;restoreRecovery.hidden=true;lock(true);
    status.textContent='Restoring the saved request…';
    try{
    if(!/^req_[a-f0-9]{12}$/.test(reference))throw Error('Invalid saved request reference');
    const record=await api('/api/requests/'+reference);
    if(attempt!==restoreAttempt)return;
    if(record.request_id!==reference||typeof record.prompt!=='string')throw Error('Saved request identity is unavailable');
    active=record;prompt.value=record.prompt;privacy.value=['open','sanitized-external'].includes(record.privacy_mode)?record.privacy_mode:'local-only';updatePrivacyNote();retainedRequestId=record.request_id;retainedFiles=record.attachments||[];preparedVersion=null;inputValues={...(record.input_parameters?.owner_values||{})};
    pendingRestore={request_id:record.request_id,version:inputVersion,prompt:record.prompt,board_id:record.board_id,board_revision_id:record.board_revision_id};
    attachmentBindings=record.attachment_bindings||{};bindingContext={board_id:record.board_id,board_revision_id:record.board_revision_id};hydrateRestoredRequest();renderFiles();
    if(record.job_id){panel.classList.add('collapsed');minimize.textContent='+';await poll();}
    else if(record.scout_state||record.scout_run_id){
      status.textContent='Restoring retained Pathfinder progress…';await pollScout(record);
    }
    else{status.textContent='Saved request · review configuration';lock(false);}
    }catch(error){
      if(attempt!==restoreAttempt)return;
      restoreFailure=reference;status.textContent='Saved request unavailable · retry or start separately';
      panel.classList.remove('collapsed');minimize.textContent='−';restoreActions(restoreRecovery);restoreRecovery.hidden=false;
    }finally{if(attempt===restoreAttempt)restoring=false;}
  }
  if(saved)restoreRequest(saved);
})();
